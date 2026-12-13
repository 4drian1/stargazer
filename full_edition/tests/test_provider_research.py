from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import gzip
import hashlib
import json
import os
import subprocess
import sys
import unittest

from rules_lab.paths import ROOT,TMP,canonical_sha,atomic_write_json
from full import market_data,research_graph,agent_artifacts


class ProviderResearch(unittest.TestCase):
    def folder(self):
        root=TMP/'provider_research'/uuid4().hex
        root.mkdir(parents=True)
        return root

    def test_symbol_and_connection_configuration_identity(self):
        self.assertEqual(market_data.symbol('sh600000'),'600000.SH')
        self.assertEqual(market_data.stem('600000.SH'),'sh600000')
        a=market_data.get_provider(dict(source='tdx',tdx_path='D:/one'))
        b=market_data.get_provider(dict(source='tdx',tdx_path='D:/two'))
        self.assertNotEqual(a.root(),b.root())
        self.assertIs(a,market_data.get_provider(dict(source='tdx',tdx_path='D:/one')))
        with self.assertRaises(ValueError):market_data.stem('../bad')

    def test_snapshot_integrity_and_time_slice(self):
        from full.providers.snapshot import SnapshotProvider
        root=self.folder()
        daily=dict(columns=['date','open','high','low','close','volume','amount'],
                   codes={'600000':[[20261127,10,11,9,10,100,1000],[20261130,11,12,10,11,100,1100]]})
        (root/'daily.json.gz').write_bytes(gzip.compress(json.dumps(daily).encode()))
        (root/'minutes.json.gz').write_bytes(gzip.compress(json.dumps(dict(columns=['ts','open','high','low','close'],
             days={'20261130':{'600000':[[20261130093500,11,12,10,11]]}})).encode()))
        atomic_write_json(root/'calendar.json',dict(days=[20261127,20261130,20261201]))
        manifest=dict(contract='RULES_LAB_SNAPSHOT_MANIFEST_V1',price_basis='RAW',
                      data_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir()})
        manifest['snapshot_fingerprint']=hashlib.sha256(json.dumps(manifest,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        atomic_write_json(root/'snapshot_manifest.json',manifest)
        p=SnapshotProvider(dict(snapshot_path=str(root)))
        self.assertEqual(p.daily_rows('600000.SH',5,20261127)[-1]['close'],10)
        self.assertEqual(p.minute_history('600000',20261130093400),[])
        self.assertEqual(len(p.minute_history('600000',20261130093500)),1)
        first=market_data.get_provider(dict(source='snapshot',snapshot_path=str(root)))
        manifest['revision']=2
        manifest.pop('snapshot_fingerprint')
        manifest['snapshot_fingerprint']=hashlib.sha256(json.dumps(manifest,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        atomic_write_json(root/'snapshot_manifest.json',manifest)
        second=market_data.get_provider(dict(source='snapshot',snapshot_path=str(root)))
        self.assertIsNot(first,second)
        self.assertEqual(second.receipt['revision'],2)
        (root/'daily.json.gz').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'SNAPSHOT_FILE_MISMATCH'):
            second.daily_rows('600000',1,20261130)
        with self.assertRaisesRegex(ValueError,'SNAPSHOT_FILE_MISMATCH'):
            SnapshotProvider(dict(snapshot_path=str(root)))

    def test_external_state_rules_round_trip_and_readonly_market_guard(self):
        root=self.folder()
        env=dict(os.environ,STARGAZER_STATE_DIR=str(root/'state'),STARGAZER_DATA_DIR=str(root/'market'))
        code="""
from rules_lab.paths import STATE,SNAPSHOT,ensure_dirs,atomic_write_json,path_ref,resolve_ref
ensure_dirs()
path=STATE/'rules/drafts/fixture.json'
atomic_write_json(path,{'ok':True})
assert resolve_ref(path_ref(path))==path
assert not SNAPSHOT.exists()
try:atomic_write_json(SNAPSHOT/'forbidden.json',{})
except RuntimeError:pass
else:raise AssertionError('market directory was writable')
print('external paths passed')
"""
        result=subprocess.run([sys.executable,'-B','-c',code],cwd=ROOT,env=env,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def cohort(self):
        from full import unified_live,strong_pool
        root=self.folder()
        rows=[dict(code='600000',reference_close=10,zones=[dict(lower=9,upper=10)],tarot_score=.8),
              dict(code='600001',reference_close=10,zones=[],tarot_score=.2)]
        draft=dict(p_day=20261127,day=20261130,rule_ref='fixture@v1',model_enabled=True,
                   snapshot='immutable',rows=rows,in_plan=['600000'])
        archive=root/'archives';archive.mkdir()
        ident=strong_pool.content_hash(draft)
        atomic_write_json(archive/(ident+'.json'),draft)
        daily=[dict(date=d,open=10,high=12,low=9,close=10 if i==0 else 11,volume=10,amount=100)
               for i,d in enumerate([20261127,20261130,20261201,20261202])]
        provider=SimpleNamespace(name='fixture',calendar_days=lambda:[r['date'] for r in daily],
                  daily_rows=lambda *args:daily,manifest=lambda:dict(provider='fixture',revision='one'))
        stack=ExitStack()
        stack.enter_context(patch.object(unified_live,'STORE',archive))
        stack.enter_context(patch.object(research_graph,'STATE',root/'state'))
        stack.enter_context(patch.object(research_graph,'REPORTS',root/'reports'))
        stack.enter_context(patch.object(market_data,'get_provider',return_value=provider))
        return root,stack

    def test_actual_langgraph_batches_statistics_and_checkpoint_recovery(self):
        root,stack=self.cohort()
        with stack:
            with patch.object(research_graph,'review_samples',side_effect=OSError('interrupted')):
                with self.assertRaises(OSError):research_graph.run(20261127,20261202,asof_day=20261202)
            with patch.object(research_graph,'collect_archives',side_effect=AssertionError('archive step repeated')):
                value=research_graph.run(20261127,20261202,asof_day=20261202)
            selected=value['comparison']['selected']
            self.assertEqual(selected['samples'],1)
            self.assertEqual(selected['horizons']['5']['known'],0)
            self.assertAlmostEqual(selected['horizons']['1']['mean_close_change'],.1)
            self.assertEqual(value['coverage']['missing_archive_days'],[20261130,20261201,20261202])
            report=json.loads(next((root/'reports').glob('*.json')).read_bytes())
            self.assertEqual(len(report['samples']),2)

    def test_artifact_fixed_cutoff_persistence_and_escaping(self):
        root=self.folder()
        bars=[dict(ts=20261130093500+i*500,open=10,high=11,low=9,close=10,volume=100) for i in range(4)]
        structure=dict(centers=[],segments=[],pens=[],fractals=[],pending=[])
        snapshot=dict(daily_bars=bars,minute_bars=bars,daily_structure=structure,structure=structure,
            map=dict(asof=20261127),positions=dict(bands=[]),source=dict(source='fixture'),sha256='fixture')
        with patch('full.structure_runtime.snapshot',return_value=snapshot),patch.object(agent_artifacts,'STATE',root):
            artifact=agent_artifacts.chart('002275',cutoff=20261130100000)
            self.assertTrue((root/'agent_artifacts'/(artifact['id']+'.svg')).exists())
            self.assertEqual(artifact['snapshot_sha'],'fixture')
            self.assertEqual(artifact['cutoff'],20261130100000)
            with self.assertRaises(ValueError):agent_artifacts.chart('../bad')

    def test_batch_missing_stock_does_not_stop_other_stocks(self):
        from full import agent_batch,agent_workbench
        folder=self.folder()
        context=dict(watch=[dict(code='600000'),dict(code='600001')],recorded_positions={},confirmed_plan={})
        with patch.object(agent_batch,'STATE',folder),patch.object(agent_workbench,'context',return_value=context), \
             patch.object(agent_workbench,'stock',side_effect=[ValueError('MISSING_DATA'),dict(code='600001')]), \
             patch.object(agent_workbench,'dossier',return_value=dict(records=[])):
            result=agent_batch.run({},cutoff=20261202150000)
        self.assertEqual([r['status'] for r in result['results']],['UNKNOWN','KNOWN'])

    def test_parallel_atomic_writes_keep_one_complete_record(self):
        from concurrent.futures import ThreadPoolExecutor
        path=self.folder()/'shared.json'
        def write(i):atomic_write_json(path,dict(index=i,content=str(i)*10000))
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(write,range(24)))
        value=json.loads(path.read_bytes())
        self.assertEqual(value['content'],str(value['index'])*10000)

    def test_discovery_excludes_labels_crossing_holdout_boundary(self):
        samples=[dict(code='600000',outcomes={'5':dict(status='KNOWN',end_day=20261202,
                 close_change=.9,adverse=-.1)})]
        result=research_graph.summarize(samples,label_cutoff=20261130)
        self.assertEqual(result['horizons']['5']['known'],0)
        self.assertIsNone(result['horizons']['5']['mean_close_change'])
        self.assertEqual(research_graph.summarize(samples)['horizons']['5']['known'],1)

    def test_research_pins_provider_and_rejects_changed_revision(self):
        provider=SimpleNamespace(manifest=lambda:dict(revision='one'))
        request=dict(provider_config=dict(source='fixture'),source_manifest=dict(revision='one'))
        with patch.object(market_data,'get_provider',return_value=provider) as factory:
            self.assertIs(research_graph.research_provider(request),provider)
            factory.assert_called_once_with(dict(source='fixture'))
            provider.manifest=lambda:dict(revision='two')
            with self.assertRaisesRegex(RuntimeError,'版本已变化'):
                research_graph.research_provider(request)

    def test_calendar_month_shortcut_clamps_month_end(self):
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8');
const code=source.split('\n').find(line=>line.includes('function range(months)'));
const RealDate=Date;
for(const [day,expected] of [['2026-03-31T12:00:00','2026-02-28'],['2024-03-31T12:00:00','2024-02-29']]){
 const context={startDay:{},endDay:{},Date:class extends RealDate{constructor(...args){super(...(args.length?args:[day]));}}};
 vm.createContext(context);vm.runInContext(code+';range(1);',context);assert.equal(context.startDay.value,expected);
}
"""
        result=subprocess.run(['node','-e',script,str(ROOT/'full/static/workbench.js')],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_incomplete_window_cannot_prove_no_zone_touch(self):
        root,stack=self.cohort()
        with stack:
            draft=json.loads(next((root/'archives').glob('*.json')).read_bytes())
            for row in draft['rows']:
                row['zones']=[dict(lower=1,upper=2)]
            provider=market_data.get_provider()
            state=dict(request=dict(asof_day=20261202,provider_config={},source_manifest=provider.manifest()),
                       archives=[dict(id='fixture',draft=draft,selected=['600000'])],cursor=0,samples=[])
            result=research_graph.review_samples(state)
        self.assertIsNone(result['samples'][0]['daily_zone_touched'])
        self.assertEqual(result['samples'][0]['daily_touch_status'],'INCOMPLETE_WINDOW')


if __name__=='__main__':unittest.main()
