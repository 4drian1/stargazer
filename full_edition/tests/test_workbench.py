from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, 'D:/stargazer/stargazer_desktop')
from full import chart_annotations as annotations, agent_workbench as work
from rules_lab import rules
from rules_lab.paths import ROOT, atomic_write_json


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.folder=ROOT/'_tmp/workbench_tests'/uuid4().hex
        self.folder.mkdir(parents=True)
        self.key=dict(workspace='观察名单:详细结构',code='002275',period='5m')
        self.drawing=dict(id='one',kind='line',color='#e7a16a',visible=True,
                          points=[dict(ts=20261201100000,price=12),dict(ts=20261201100500,price=13)])

    def test_annotation_survives_restart_and_has_separate_page_symbol_period(self):
        with patch.object(annotations,'STATE',self.folder):
            saved=annotations.save(self.key,[self.drawing],0)
            self.assertEqual(annotations.read(self.key),saved)
            for changes in (dict(workspace='持仓:详细结构'),dict(code='001330'),dict(period='1d')):
                self.assertEqual(annotations.read(dict(self.key,**changes))['drawings'],[])
            self.assertEqual(saved['revision'],1)

    def test_annotation_conflict_does_not_overwrite(self):
        with patch.object(annotations,'STATE',self.folder):
            annotations.save(self.key,[self.drawing],0)
            with self.assertRaises(ValueError):annotations.save(self.key,[],0)
            self.assertEqual(len(annotations.read(self.key)['drawings']),1)

    def test_annotation_rejects_injection_nonfinite_price_and_invalid_time(self):
        with patch.object(annotations,'STATE',self.folder):
            for field,value in [('color','url(javascript:bad)'),('points',[dict(ts=20261301100000,price=12),dict(ts=20261201100500,price=13)]),('points',[dict(ts=20261201100000,price=float('nan')),dict(ts=20261201100500,price=13)])]:
                with self.assertRaises(ValueError):annotations.save(self.key,[dict(self.drawing,**{field:value})],0)
            with self.assertRaises(ValueError):annotations.read(dict(self.key,code='../outside'))

    def test_annotation_http_validation(self):
        from flask import Flask
        app=Flask(__name__);annotations.install(app)
        with patch.object(annotations,'STATE',self.folder):
            c=app.test_client()
            self.assertEqual(c.post('/api/trial/annotations',json=dict(key=self.key,revision=0,drawings=[self.drawing])).status_code,200)
            self.assertEqual(c.get('/api/trial/annotations',query_string=self.key).json['revision'],1)
            self.assertEqual(c.post('/api/trial/annotations',json=dict(key=self.key,revision=0,drawings=[])).status_code,409)

    def test_proposal_requires_local_evidence_and_forbids_structure_changes(self):
        with patch.object(work,'evidence',return_value=[]):
            with self.assertRaises(ValueError):work.propose('检验假设','lvp_golden@v1',['invented'])
        with patch.object(work,'evidence',return_value=[dict(id='known',data={})]):
            with self.assertRaises(ValueError):work.propose('检验假设','lvp_golden@v1',['known'],{'events.structure_version':'changed'})

    def test_proposal_snapshots_evidence_and_stage_preserves_published_baseline_and_draft(self):
        base=rules.prepare(rules.get('lvp_golden'),version='v1',status='PUBLISHED')
        base['rule_id']='research_baseline';base['sha256']=rules.content_sha(base)
        rule_root=self.folder/'rules'
        with patch.dict(os.environ,{'RULES_LAB_RULE_ROOT':str(rule_root)}),patch.object(work,'STATE',self.folder),patch.object(work,'evidence',return_value=[dict(id='known',path='reports/mining_fixture.json',data={'folds':[{'skipped':'TRAIN_DAYS_INSUFFICIENT'}]})]):
            original=rules._published()/'research_baseline@v1.json';atomic_write_json(original,base)
            draft=rules._write_draft(rules.prepare(base))
            rules._write_index(dict(latest={'research_baseline':'v1'},drafts={'research_baseline':str(draft.relative_to(ROOT))}))
            before=original.read_bytes(),draft.read_bytes(),rules._read_index()
            p=work.propose('检验筛选条件是否减少无效触发','research_baseline@v1',['known'],{'selection.op':'AND'})
            self.assertEqual(p['status'],'HYPOTHESIS_ONLY')
            self.assertEqual(rules._read_index(),before[2])
            with self.assertRaises(ValueError):work.stage(p['id'],False)
            result=work.stage(p['id'],True)
            self.assertEqual(work.stage(p['id'],True),result)
            self.assertEqual(original.read_bytes(),before[0]);self.assertEqual(draft.read_bytes(),before[1])
            self.assertEqual(rules._read_index()['latest'],before[2]['latest'])
            self.assertIn(result['experimental_draft'],rules._read_index()['drafts'])
            self.assertEqual(result['validation']['out_of_sample'],'待验证')

    def test_help_has_current_contract_and_does_not_claim_real_delivery_for_replay(self):
        from full.assistant_faq import ANSWERS
        self.assertNotIn('0.2',ANSWERS['黄金位']);self.assertIn('本地模拟收件箱',ANSWERS['监控提醒'])
        self.assertIn('不受',ANSWERS['模型开关'])

    def test_historical_fact_query_does_not_leak_later_state_or_delivery(self):
        book=dict(state=dict(last_at=20261202110000,status='LATER'),events={
            'late':dict(at=20261202110000,delivery='SENT'),
            'early':dict(at=20261202100000,delivery='SENT'),
            'first':dict(at=20261202095000,delivery='FAILED')})
        events,state=work.journal_facts(book,20261202103000,historical=True)
        self.assertIsNone(state)
        self.assertEqual([e['at'] for e in events],[20261202095000,20261202100000])
        self.assertTrue(all(e['delivery']=='HISTORICAL_DELIVERY_NOT_RECONSTRUCTED' for e in events))
        self.assertEqual(book['events']['early']['delivery'],'SENT')

    def test_dossier_keeps_original_cutoff_and_frozen_facts(self):
        with patch.object(work,'STATE',self.folder):
            for t in (20261202103000,20261202110000):
                atomic_write_json(self.folder/'agent_evidence/002275'/f'{t}_fixture.json',
                    dict(cutoff=t,data_through=t,facts={'price':'当前事实价：12.00'},snapshot_sha=str(t),
                         execution_map={'sha256':'old_binding'},display_map={},events=[]))
            data=work.dossier('002275')
            self.assertEqual([r['cutoff'] for r in data['records']],[20261202110000,20261202103000])
            self.assertEqual(data['records'][1]['execution_map']['sha256'],'old_binding')


if __name__=='__main__':unittest.main()
