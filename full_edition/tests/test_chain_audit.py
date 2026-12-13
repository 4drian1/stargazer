from copy import deepcopy
from datetime import datetime
import os
from pathlib import Path
import unittest
from unittest.mock import patch,Mock
from uuid import uuid4

from flask import Flask
from full import chart_views,board_monitor,strong_pool,unified_live,structure_runtime
from rules_lab.paths import ROOT,read_json


class ChainAudit(unittest.TestCase):
    def setUp(self):
        self.folder=ROOT/'_tmp/chain_tests'/uuid4().hex
        self.now=datetime(2026,12,2,10,0,tzinfo=strong_pool.ZONE)

    def test_chart_preferences_persist_on_reinstall_and_are_isolated(self):
        value=dict(period='1d',count=100,offset=0,cutoff='',toggles=[])
        with patch.object(chart_views,'STATE',self.folder):
            app=Flask('first');chart_views.install(app)
            self.assertEqual(app.test_client().post('/api/trial/chart-views',json=dict(key='总览行情:SSE',value=value)).status_code,200)
            second=Flask('restart');chart_views.install(second)
            self.assertEqual(second.test_client().get('/api/trial/chart-views').json['views'],[['总览行情:SSE',value]])
            chart_views.save('持仓:详细结构:002275',dict(value,toggles=['center']))
            chart_views.save('总览:详细结构:SSE',dict(value,toggles=['golden']))
            rows=dict(second.test_client().get('/api/trial/chart-views').json['views'])
            self.assertEqual(rows['总览行情:SSE']['toggles'],[])
            self.assertEqual(rows['持仓:详细结构:002275']['toggles'],['center'])
            chart_views.save('总览行情:SSE',dict(value,toggles=['ma250']))
            self.assertEqual(len(second.test_client().get('/api/trial/chart-views').json['views']),3)

    def test_chart_preferences_reject_invalid_values_without_changes(self):
        with patch.object(chart_views,'STATE',self.folder):
            for key,value in [('bad',{}),('总览:SSE',dict(period='1d',count=1,offset=0,cutoff='',toggles=[])),('总览:SSE',dict(period='1d',count=100,offset=0,cutoff='',toggles=['unknown']))]:
                with self.assertRaises(ValueError):chart_views.save(key,value)
            self.assertFalse((self.folder/'chart_views').exists())

    def test_one_bad_stock_does_not_block_other_monitor_events(self):
        targets={code:dict(code=code,rule_binding=dict(structure_version='current',zones=[dict(lower=9,upper=10)],boards=[]),alert_source='交易计划') for code in ('000001','000002')}
        quote=dict(time='20261202100000',price=9.5,prev=10)
        event=dict(id='valid',at=20261202100000,kind='OBSERVATION',delivery='QUEUED')
        def facts(row,*args):
            if row['code']=='000001':raise ValueError('LOCAL_AND_LIVE_MINUTE_PRICE_CONFLICT')
            return dict(minute_bars=[dict(ts=20261202100000)]),(dict(state=dict(status='WAIT_REBOUND'),events={'valid':event}),[event])
        with patch.object(strong_pool,'STORE',self.folder),patch('full.vipdoc_reader.calendar_days',return_value=[20261202]),patch.object(unified_live,'live_targets',return_value=targets),patch.object(structure_runtime,'signal_facts',side_effect=facts),patch.object(board_monitor,'_mirror_structure_event'):
            board_monitor.unified_tick(self.now,lambda codes:{code:quote for code in codes})
            stored=read_json(board_monitor._file(self.now))
            self.assertEqual(stored['alerts']['valid']['delivery'],'PENDING')
            self.assertEqual(stored['checks']['FACTS_UNAVAILABLE'],1)
            self.assertIn('000001',stored['code_errors'])
            self.assertEqual(stored['checks']['WAIT_REBOUND'],1)

    def test_new_map_only_binds_independent_strong_bands_without_atr_expansion(self):
        from full import chart_price_map
        daily=[dict(date=20261202,close=10)]
        bands=[dict(lower=9,upper=9.01,sources=[dict(wave=[1,2]),dict(wave=[3,4])]),
               dict(lower=8,upper=8.01,sources=[dict(wave=[1,2]),dict(wave=[1,3])]),
               dict(lower=11,upper=11.01,sources=[dict(wave=[1,2]),dict(wave=[3,4])])]
        with patch.object(structure_runtime,'read_market',return_value=(daily,[],{})),patch.object(chart_price_map,'freeze',return_value=dict(bands=bands,sha256='frozen',version=chart_price_map.VERSION)):
            zones=chart_price_map.execution_zones('002275',20261202)
        self.assertEqual([(z['lower'],z['upper']) for z in zones],[(9,9.01)])
        self.assertEqual(zones[0]['reference_map_sha'],'frozen')

    def test_new_rule_keeps_v2_bindings_user_drafts_and_is_idempotent(self):
        from rules_lab import rules
        from rules_lab.paths import atomic_write_json
        from full import webapp
        base=rules.prepare(rules.get('lvp_golden'),version='v2',status='PUBLISHED')
        base.update(rule_id=unified_live.RULE_ID);base['events']['structure_version']='STRUCTURE_20261130_V1'
        base['sha256']=rules.content_sha(base)
        folder=self.folder/'rules'
        with patch.dict(os.environ,{'RULES_LAB_RULE_ROOT':str(folder)}),patch.object(webapp,'_ACTIVE_RULE',folder/'active.json'):
            published=rules._published()/(unified_live.RULE_ID+'@v2.json');atomic_write_json(published,base)
            draft=rules._write_draft(rules.prepare(base))
            rules._write_index(dict(latest={unified_live.RULE_ID:'v2'},drafts={unified_live.RULE_ID:str(draft.relative_to(ROOT))}))
            atomic_write_json(webapp._ACTIVE_RULE,dict(ref=unified_live.RULE_ID+'@v2'))
            before=published.read_bytes(),draft.read_bytes()
            unified_live.install_gold_map_revision();unified_live.install_gold_map_revision()
            self.assertEqual(published.read_bytes(),before[0]);self.assertEqual(draft.read_bytes(),before[1])
            self.assertEqual(webapp._active_rule_ref(),unified_live.RULE_ID+'@v3')
            self.assertEqual(rules.get(unified_live.RULE_ID+'@v3')['events']['golden_map_version'],'CONFIRMED_HISTORY_CHART_V3')


if __name__=='__main__':unittest.main()
