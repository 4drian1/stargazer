import json
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch,Mock
import unittest
from full import chart_minutes as minutes,structure_runtime as runtime
from full.structure_facts import aggregate


class ChartMinutes(unittest.TestCase):
    def test_stock_native_five_minute_data_has_verified_activity(self):
        values=[dict(day=d,open=10,high=11,low=9,close=10,volume=100,amount=1000) for d in
                ('2026-11-30 15:00:00','2026-12-01 09:35:00','2026-12-01 09:40:00','2026-12-01 09:45:00')]
        with patch('public_index_feed_v1.fetch',return_value=(json.dumps(values),'fixture',20261201094100)):
            bars=minutes.index_prefix('000026',20261201094000,20261130,10)
            self.assertTrue(bars[-1]['activity_verified'])
            self.assertEqual(bars[-1]['volume'],100)
            self.assertEqual(bars[-1]['amount'],1000)
        values[1]['amount']=1
        with patch('public_index_feed_v1.fetch',return_value=(json.dumps(values),'fixture',20261201094100)):
            with self.assertRaisesRegex(ValueError,'VOLUME_BASIS'):
                minutes.index_prefix('000026',20261201094000,20261130,10)

    def test_index_current_prefix_excludes_future_tail_and_preserves_unknown_volume(self):
        values=[dict(day=d,open='10',high='11',low='9',close='10') for d in
                ('2026-11-30 15:00:00','2026-12-01 09:35:00','2026-12-01 09:40:00','2026-12-01 09:45:00')]
        with patch('public_index_feed_v1.fetch',return_value=(json.dumps(values),'fixture',20261201094100)):
            bars=minutes.index_prefix('SSE',20261201094000,20261130,10)
            self.assertEqual([b['ts'] for b in bars],[20261201093500,20261201094000])
            self.assertIsNone(bars[-1]['volume'])
            with self.assertRaisesRegex(ValueError,'BASIS_MISMATCH'):
                minutes.index_prefix('SSE',20261201094000,20261130,20)
        with patch('public_index_feed_v1.fetch',return_value=(json.dumps(values[:-1]),'fixture',20261201094100)):
            with self.assertRaisesRegex(ValueError,'WAIT_NEXT_INTERVAL'):
                minutes.index_prefix('SSE',20261201094000,20261130,10)

    def test_missing_prefix_and_duplicates_are_not_filled(self):
        for stamps in (('09:40','09:45'),('09:35','09:35','09:45')):
            rows=[dict(day='2026-11-30 15:00:00',open=10,high=11,low=9,close=10)]
            rows.extend(dict(day='2026-12-01 '+stamp+':00',open=10,high=11,low=9,close=10) for stamp in stamps)
            with patch('public_index_feed_v1.fetch',return_value=(json.dumps(rows),'fixture',20261201094100)):
                with self.assertRaisesRegex(ValueError,'PREFIX_MISSING|WAIT_NEXT_INTERVAL'):
                    minutes.index_prefix('SSE',20261201094000,20261130,10)

    def test_snapshot_rereads_after_refresh_without_moving_intraday_map(self):
        daily=[dict(date=20261130,open=10,high=11,low=9,close=10,volume=1,amount=10)]
        bar=dict(ts=20261201093500,open=10,high=11,low=9,close=10.5,volume=None,amount=None)
        src=dict(source='tdx',one_minute='MISSING',reason='fixture')
        mapping=dict(asof=20261130,bands=[],center=None)
        with patch.object(runtime,'read_market',side_effect=[(daily,[],dict(src)),(daily,[bar],dict(src))]) as reader, \
             patch('full.chart_minutes.refresh',return_value=dict(status='UPDATED')), \
             patch('full.vipdoc_reader.calendar_days',return_value=[20261130,20261201]),patch.object(runtime,'freeze',return_value=mapping) as frozen:
            value=runtime.snapshot('SSE',20261201094000,refresh=True)
        self.assertEqual(reader.call_count,2)
        self.assertEqual(value['minute_through'],20261201093500)
        self.assertEqual(value['map']['asof'],20261130)
        self.assertEqual(frozen.call_args.args[3],20261201094000)

    def test_historical_and_complete_local_data_do_not_request_network(self):
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return datetime(2026,12,1,10,tzinfo=tz)
        with patch.object(minutes,'datetime',Clock),patch.object(runtime,'source_config',return_value=dict(source='tdx')),patch.object(minutes,'index_prefix') as fetch:
            self.assertEqual(minutes.refresh('SSE',20261130150000,[],[])['status'],'LOCAL_HISTORY')
            self.assertEqual(minutes.refresh('SSE',20261201093000,[],[])['status'],'BEFORE_FIRST_CLOSE')
            local=[dict(ts=t) for t in minutes.grid(20261201) if t<=20261201100000]
            self.assertEqual(minutes.refresh('SSE',20261201100000,[],local)['status'],'CURRENT')
            fetch.assert_not_called()

    def test_source_failure_is_explicit_and_retries_are_bounded(self):
        from full.strong_pool import ZONE
        now=datetime.now(ZONE)
        cutoff=int(now.replace(hour=10,minute=0,second=0).strftime('%Y%m%d%H%M%S'))
        prior=[dict(date=20261130,close=10)]
        with patch.object(runtime,'source_config',return_value=dict(source='tdx')),patch.object(minutes,'ATTEMPTS',{}), \
             patch.object(minutes,'index_prefix',side_effect=OSError) as fetch:
            result=minutes.refresh('SSE',cutoff,prior,[])
            self.assertEqual(result['status'],'MISSING')
            minutes.refresh('SSE',cutoff,prior,[])
            self.assertEqual(fetch.call_count,1)

    def test_route_requests_refresh_and_rejects_future_cutoff_clearly(self):
        from flask import Flask
        app=Flask(__name__)
        runtime.install_routes(app)
        with patch.object(runtime,'snapshot',return_value=dict(cutoff=20261130100000)) as snapshot:
            client=app.test_client()
            response=client.get('/api/structure/snapshot?code=SSE&cutoff=20261130100000&refresh=1')
            self.assertEqual(response.status_code,200)
            self.assertTrue(snapshot.call_args.kwargs['refresh'])
            tomorrow=int((datetime.now()+timedelta(days=1)).strftime('%Y%m%d%H%M%S'))
            response=client.get('/api/structure/snapshot?cutoff='+str(tomorrow))
            self.assertEqual(response.status_code,400)
            self.assertIn('当前北京时间',response.json['reason'])

    def test_unknown_index_activity_is_not_fabricated_by_aggregation(self):
        bars=[dict(ts=t,open=10,high=11,low=9,close=10,volume=None,amount=None) for t in minutes.grid(20261201)[:3]]
        value=aggregate(bars,15,20261201094500)
        self.assertEqual(len(value),1)
        self.assertIsNone(value[0]['volume'])
