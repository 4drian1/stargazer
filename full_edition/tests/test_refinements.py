"""Regress the reported source mismatch, strong-only overlays and research modes."""
import unittest
from unittest.mock import patch,Mock
from pathlib import Path

from full.structure_runtime import bound_bands
from full.structure_facts import strong_positions
from full import mining


class Refinements(unittest.TestCase):
    def test_review_uses_whole_original_population_not_tomorrows_selection(self):
        from full.trial_review import population
        from full.strong_pool import content_hash
        from rules_lab.paths import TMP,atomic_write_json
        from uuid import uuid4
        store=TMP/'review_population'/uuid4().hex
        row=dict(code='603703',name='fixture',reference_close=10,zones=[dict(lower=9,upper=9.1)])
        original=dict(p_day=20261127,day=20261130,rule_ref='fixture@v1',rows=[row],created_at='a')
        newer=dict(original,p_day=20261130,day=20261201,rows=[])
        for draft in (original,dict(original,created_at='b'),newer):
            atomic_write_json(store/(content_hash(draft)+'.json'),draft)
        result=population(20261130,store)
        self.assertEqual(result['data_date'],20261127)
        self.assertEqual(len(result['rows']),1)
        self.assertEqual(len(result['selection_receipts']),2)
        self.assertIsNone(population(20261126,store))
        changed=dict(original,rows=[])
        atomic_write_json(store/(content_hash(changed)+'.json'),changed)
        with self.assertRaisesRegex(ValueError,'多版不同'):
            population(20261130,store)

    def test_review_rejects_tampered_selection_archive(self):
        from full.trial_review import population
        from rules_lab.paths import TMP,atomic_write_json
        from uuid import uuid4
        store=TMP/'review_population'/uuid4().hex
        atomic_write_json(store/('a'*64+'.json'),dict(day=20261130,rows=[]))
        with self.assertRaisesRegex(ValueError,'指纹不符'):
            population(20261130,store)

    def test_desktop_private_mirror_does_not_override_saved_tdx_source(self):
        from full.vipdoc_reader import vipdoc_root
        with patch.dict('os.environ',{'STARGAZER_TRIAL_EXE':'trial.exe','STARGAZER_MARKET_DATA':'D:/private_mirror'}), \
             patch.object(Path,'read_bytes',return_value=b'{"tdx_path":"D:/configured/vipdoc"}'):
            self.assertEqual(vipdoc_root(),Path('D:/configured/vipdoc'))

    def test_live_daily_bar_does_not_enter_structure_or_ma250_and_close_uses_next_map(self):
        from full import structure_runtime as runtime
        from datetime import datetime,timezone,timedelta
        zone=timezone(timedelta(hours=8))
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return datetime(2026,11,30,10,tzinfo=zone)
        daily=[dict(date=d,open=10,high=12,low=9,close=c,volume=1,amount=10) for d,c in [(20261127,10),(20261130,11)]]
        mapping=dict(asof=20261127,bands=[],center=None,active_center=False)
        with patch.object(runtime,'read_market',return_value=(daily,[],dict(source='tdx',one_minute='MISSING',reason='fixture'))), \
             patch('full.vipdoc_reader.calendar_days',return_value=[20261127,20261130,20261201]), \
             patch.object(runtime,'freeze',return_value=mapping) as frozen,patch.object(runtime,'datetime',Clock):
            live=runtime.snapshot('SSE',20261130100000)
            self.assertEqual(len(live['daily_bars']),1)
            self.assertEqual(live['ma250']['count'],1)
            self.assertFalse(live['forming_daily'][0]['complete'])
            self.assertEqual(live['price'],11)
            self.assertEqual(frozen.call_args.args[3],20261130100000)
            runtime.snapshot('SSE',20261130160000)
            self.assertEqual(frozen.call_args.args[3],20261201092500)

    def test_latest_backtest_skips_selection_only_run(self):
        from full.webapp import _backtest_directory
        from rules_lab.paths import TMP
        from uuid import uuid4
        import os
        root=TMP/'backtest_lookup'/uuid4().hex
        for name in ('a'*16,'b'*16):
            (root/name).mkdir(parents=True)
            (root/name/'run_manifest.json').write_text('{}')
        valid=root/('a'*16)
        (valid/'events').mkdir();(valid/'freeze').mkdir()
        (valid/'events/20261130.json').write_text('{}')
        (valid/'freeze/20261130.json').write_text('{}')
        os.utime(valid/'run_manifest.json',(1,1))
        self.assertEqual(_backtest_directory(root),valid)

    def test_bound_zone_preserves_price_and_independent_evidence(self):
        raw=[dict(lower=9,upper=9.01,sources=[dict(wave=[1,2]),dict(wave=[3,4])])]
        zones=bound_bands([dict(node=9,lower=8.9,upper=9.1)],raw)
        self.assertEqual(zones[0]['lower'],8.9)
        self.assertEqual(len(strong_positions(zones,10)['bands']),1)
        self.assertEqual(strong_positions(bound_bands([dict(lower=8,upper=9)],raw),10)['bands'],[])

    def test_single_day_is_exploration_and_does_not_train(self):
        panel={20261130:{str(i):{'mom_5d':float(i)} for i in range(10)}}
        labels={20261130:{str(i):None for i in range(10)}}
        with patch.object(mining,'build_panel',return_value=(panel,labels)),patch.object(mining,'learn_directions') as learn:
            result=mining.mine('fixture',['mom_5d'],[20261130])
        self.assertTrue(result['ok'])
        self.assertEqual(result['mode'],'SINGLE_DAY_EXPLORATION')
        self.assertIsNone(result['factors'][0]['rank_ic'])
        self.assertEqual(result['candidates'],[])
        learn.assert_not_called()

    def test_review_reads_configured_root_and_exact_observation_day(self):
        from full.trial_review import local_day
        from types import SimpleNamespace
        from unittest.mock import Mock
        read=Mock(return_value=[dict(date=20261130,close=10)])
        with patch('full.market_data.get_provider',return_value=SimpleNamespace(name='fixture',daily_rows=read)):
            values,proof=local_day({},['603703'],20261130)
        self.assertEqual(values['603703']['date'],20261130)
        read.assert_called_once_with('sh603703',1,20261130)
        self.assertEqual(proof['missing'],[])

    def test_backtest_empty_state_has_actionable_prerequisite(self):
        from full.webapp import create_app
        with patch('full.webapp._backtest_directory',return_value=None),patch('full.webapp._bootstrap_rules'):
            response=create_app().test_client().post('/api/backtest/run',json={})
        self.assertEqual(response.status_code,409)
        self.assertTrue(response.json['needs_replay'])
        self.assertIn('历史回放',response.json['note'])


if __name__=='__main__':
    unittest.main()
