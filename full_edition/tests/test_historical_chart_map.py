from pathlib import Path
from unittest.mock import patch
import unittest
from uuid import uuid4

from full.chart_price_map import build_bands,freeze
from full.structure_facts import strong_positions
from rules_lab.paths import TMP


class HistoricalChartMap(unittest.TestCase):
    def test_missing_index_data_keeps_position_fields_readable(self):
        from full import structure_runtime as runtime
        with patch.object(runtime,'read_market',return_value=([],[],dict(one_minute='MISSING',reason='DAILY_MISSING'))),patch('full.vipdoc_reader.calendar_days',return_value=[]):
            view=runtime.snapshot('STAR50',20261201220000)
        self.assertEqual(view['positions'],dict(support=None,pressure=None,inside=[],bands=[]))
        self.assertEqual(view['structure']['status'],'MISSING')

    def test_earlier_confirmed_waves_are_searched_outside_latest_sixty_peaks(self):
        rows=[dict(date=i,open=25,high=30,low=24,close=29) for i in range(1,184)]
        older=dict(self.wave(10,30),known_at=32)
        other=dict(self.wave(40,50),known_at=52)
        def reader(frame):
            return [older,other] if len(frame)==62 else []
        with patch('full.vendor.golden_ladder_v3.prior_confirmed_waves',side_effect=reader):
            bands=build_bands(rows,183)
        self.assertTrue(strong_positions(bands,15)['pressure'])
        self.assertTrue(all(s['known_at']<=183 for b in bands for s in b['sources']))

    def test_index_keeps_independent_lows_and_confirmed_highs(self):
        from full.chart_price_map import index_waves
        bounds=[(9,11),(8,10),(7,9),(8,10),(9,11),(8,10),(9,12),(10,13),(11,14),(10,13),(9,12)]
        rows=[dict(date=i+1,low=lo,high=hi,open=lo,close=hi) for i,(lo,hi) in enumerate(bounds)]
        waves=index_waves(rows)
        self.assertEqual({(w['low_day'],w['high_day']) for w in waves},{(3,9),(6,9)})
        self.assertEqual({w['known_at'] for w in waves},{11})
        self.assertEqual(index_waves(rows[:10]),[])

    def wave(self,low_day,high_day,**extra):
        return dict(low=10.,high=20.,low_day=low_day,high_day=high_day,
                    low_confirmed=True,high_confirmed=True,known_at=20261120,**extra)

    def test_old_confirmed_peaks_survive_a_new_high_and_future_anchors_do_not_enter(self):
        rows=[dict(date=20261130,open=25,high=30,low=24,close=29)]
        a=self.wave(20261001,20261015);b=self.wave(20261020,20261110)
        future=dict(self.wave(20261101,20261129),known_at=20261202)
        with patch('full.vendor.golden_ladder_v3.prior_confirmed_waves',return_value=[a,b,future]):
            bands=build_bands(rows,20261130)
        strong=strong_positions(bands,29)['bands']
        self.assertTrue(strong)
        self.assertTrue(all(band['independent_groups']==2 for band in strong))
        self.assertTrue(all(s['known_at']<=20261130 for band in bands for s in band['sources']))
        self.assertTrue(all(s['kind']=='RETRACEMENT' for band in bands for s in band['sources']))
        self.assertTrue(all(s['high_day']!=20261129 for band in bands for s in band['sources']))

    def test_shared_endpoints_remain_one_group_and_weak_bands_are_not_promoted(self):
        rows=[dict(date=20261130,open=25,high=30,low=24,close=29)]
        with patch('full.vendor.golden_ladder_v3.prior_confirmed_waves',return_value=[self.wave(20261001,20261110),self.wave(20261020,20261110)]):
            bands=build_bands(rows,20261130)
        self.assertTrue(bands)
        self.assertEqual(strong_positions(bands,29)['bands'],[])

    def test_freeze_is_stable_and_does_not_write_the_execution_map(self):
        store=TMP/'historical_chart_tests'/uuid4().hex
        execution=store/'execution.json';execution.parent.mkdir(parents=True)
        execution.write_text('{"fixture":"historical execution binding"}',encoding='utf-8')
        before=execution.read_bytes()
        rows=[dict(date=20261130,open=25,high=30,low=24,close=29)]
        with patch('golden_ladder_v3.prior_confirmed_waves',return_value=[self.wave(20261001,20261015),self.wave(20261020,20261110)]):
            first=freeze('002708',rows,20261130,store/'chart')
        changed=[dict(rows[0],close=99),dict(date=20261201,close=100)]
        with patch('golden_ladder_v3.prior_confirmed_waves',side_effect=AssertionError('must use the frozen map')):
            self.assertEqual(freeze('002708',changed,20261130,store/'chart'),first)
        self.assertEqual(execution.read_bytes(),before)
