"""Isolated reproduction of the 800-bar error, and per-session publication."""
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
import sys
import os

PROJECT = Path(__file__).resolve().parents[1]
sys.path.extend((str(PROJECT/'stargazer_desktop'),str(PROJECT/'stargazer_desktop/vendor')))
import tdx_daily_source_v2
import tdx_supply_v1 as supply


class MinuteSupplyTest(TestCase):
    dates = tdx_daily_source_v2.calendar_days()
    end = dates.index(20261119) + 1
    sessions = dates[end-40:end]

    def bars(self, day):
        return [(minute,10,11,9,10,1000,500) for minute in supply.GRID_MINUTES]

    def provider(self, sessions, duplicate=False):
        rows = [dict(time=datetime.fromisoformat(
            f'{d//10000:04d}-{d//100%100:02d}-{d%100:02d}T{m//60:02d}:{m%60:02d}').isoformat(),
            open=10,high=11,low=9,close=10,amount=1000,volume_wire_value=500)
            for d in sessions for m in supply.GRID_MINUTES]
        calls = []
        def get(code, *, period, start, count, adjust):
            self.assertEqual((code,period,adjust),('sz399001','5m','none'))
            self.assertTrue(0 < count <= 800)
            calls.append((start,count))
            pos=len(rows) - (0 if duplicate else start)
            return dict(exchange='sz',code='399001',bars=rows[max(0,pos-count):pos] if pos>0 else [])
        return SimpleNamespace(bars=SimpleNamespace(get=get)),calls

    def test_fetch_40_sessions_in_provider_pages_including_day_split(self):
        client,calls=self.provider(self.sessions)
        bars=supply.fetch_bars_for(client,'sz399001',set(self.sessions))
        self.assertEqual(set(bars),set(self.sessions))
        self.assertTrue(all(supply.validate_day_bars(d,r) is None for d,r in bars.items()))
        self.assertEqual([start for start,_ in calls],[0,800,1600])

    def test_recent_day_needs_only_one_page(self):
        client,calls=self.provider(self.sessions)
        day=self.sessions[-1]
        self.assertEqual(set(supply.fetch_bars_for(client,'sz399001',{day})),{day})
        self.assertEqual([start for start,_ in calls],[0])

    def test_duplicate_page_is_rejected(self):
        client,_=self.provider(self.sessions,duplicate=True)
        with self.assertRaisesRegex(ValueError,'TDX_5M_PAGE_ORDER'):
            supply.fetch_bars_for(client,'sz399001',set(self.sessions))

    def test_missing_old_day_does_not_block_target_or_publish_incomplete_day(self):
        old,previous,day=self.sessions[0],self.sessions[-2],self.sessions[-1]
        with (patch.object(supply,'codes_needing_minutes',return_value={'sz399001':[old,previous,day]}),
              patch.object(supply,'_client',return_value=nullcontext(object())),
              patch.object(supply,'fetch_bars_for',return_value={previous:self.bars(previous)[:-1],day:self.bars(day)}),
              patch.object(supply,'publish_minutes') as publish,
              patch.object(supply,'_state',return_value={}),patch.object(supply,'_save_state')):
            result=supply.update_minutes(day)
        publish.assert_called_once_with('sz399001',day,self.bars(day))
        self.assertEqual(result['updated'],1)
        self.assertEqual(set(result['missing_sessions']['sz399001']),{old,previous})
        self.assertIn('GRID_MISMATCH',result['missing_sessions']['sz399001'][previous])

    def test_history_timeout_retries_target_alone(self):
        old,day=self.sessions[0],self.sessions[-1]
        with (patch.object(supply,'codes_needing_minutes',return_value={'sz399001':[old,day]}),
              patch.object(supply,'_client',return_value=nullcontext(object())),
              patch.object(supply,'fetch_bars_for',side_effect=[TimeoutError('page 3'),{day:self.bars(day)}]) as fetch,
              patch.object(supply,'publish_minutes') as publish,
              patch.object(supply,'_state',return_value={}),patch.object(supply,'_save_state')):
            result=supply.update_minutes(day)
        self.assertEqual(fetch.call_args.args[-1],{day})
        publish.assert_called_once_with('sz399001',day,self.bars(day))
        self.assertEqual(set(result['missing_sessions']['sz399001']),{old})

    def test_other_sources_continue_when_one_index_daily_or_board_is_missing(self):
        import postclose_data_update_v1 as update
        day = self.sessions[-1]
        with (patch.object(update,'save_state'),patch.object(supply,'update_daily',return_value={'status':'OK'}),
              patch.object(supply,'daily_index_sessions',return_value={'sz399001':{'has_target':False}}),
              patch.object(supply,'update_minutes',return_value={'status':'OK'}) as minutes,
              patch.object(supply,'update_metadata',return_value={'status':'OK'}),
              patch.object(supply,'latest_aligned_index_session',return_value=day-1),
              patch.object(update.ths,'board_items',return_value=[
                  {'name':'A','index_code':'886001'},{'name':'B','index_code':'886002'}]),
              patch.object(update.ths,'update_code',side_effect=[ValueError('corrupt'),{'ok':True}])):
            result=update._run_locked(day,'start',False,['A','B'],False)
        minutes.assert_called_once_with(day)
        self.assertEqual(result['steps']['tdx_minutes']['missing_daily_indices'],['sz399001'])
        self.assertEqual(result['steps']['ths_boards']['ok'],'1/2')
        self.assertEqual(result['status'],'WAITING_SOURCE')

    def test_stale_metadata_is_not_downloaded_or_mistaken_for_target(self):
        with (TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp),
              patch.object(tdx_daily_source_v2,'security_names_snapshot',return_value={'sz399001':'深证成指'}),
              patch.object(supply.urllib.request,'urlopen') as fetch):
            fetch.return_value.__enter__.return_value.headers = {
                'Last-Modified':'Wed, 18 Nov 2026 10:13:53 GMT'}
            result = supply.update_metadata(20261119)
        self.assertEqual(result['status'],'WAITING_SOURCE')
        self.assertEqual(result['missing'],['base.dbf','gbbq'])
        self.assertEqual([call.args[0].method for call in fetch.call_args_list],['HEAD','HEAD'])

    def test_metadata_timeout_does_not_skip_other_file(self):
        with (TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp),
              patch.object(tdx_daily_source_v2,'security_names_snapshot',return_value={'sz399001':'深证成指'}),
              patch.object(supply,'_metadata_zip',side_effect=[TimeoutError('slow base'),None]) as fetch):
            result = supply.update_metadata(20261119)
        self.assertEqual(result['status'],'PARTIAL')
        self.assertEqual(result['missing'],['base.dbf','gbbq'])
        self.assertEqual(set(result['errors']),{'base.dbf'})
        self.assertIn('/gbbq.zip?',fetch.call_args.args[0])


if __name__ == '__main__':
    main()
