from copy import deepcopy
from datetime import datetime,timezone,timedelta
from pathlib import Path
from threading import Event,RLock
from types import SimpleNamespace
import json
import subprocess
from contextlib import contextmanager
from uuid import uuid4
import time
import unittest
from unittest.mock import patch

from flask import Flask,jsonify
TMP=Path(__file__).resolve().parents[1]/'_tmp'


class InteractionLayers(unittest.TestCase):
    @contextmanager
    def folder(self):
        path=TMP/'interaction_tests'/uuid4().hex
        path.mkdir(parents=True)
        yield str(path)

    def test_review_native_scalars_serialize_and_preserve_touch_denominator(self):
        import sys
        sys.path.insert(0,'D:/stargazer/stargazer_desktop')
        import pandas as pd
        import pentacles_review_data as collector
        from full.trial_review import local_day
        frame=pd.DataFrame([dict(date=20261130,open=10.,high=11.,low=9.,close=9.5,volume=100,amount=1000.)])
        snapshot=dict(data_date=20261127,monitor_date=20261130,rows=[dict(code='002275',reference_price=10,zone=dict(zone_upper=9.7))])
        with self.folder() as folder,patch('tdx_daily_source_v2.read_day',return_value=(frame,{})),patch('full.vipdoc_reader.vipdoc_root',return_value=Path(folder)),patch.object(collector,'local_day',local_day),patch.object(collector,'actual_trades',return_value={}):
            facts=collector.collect(snapshot,20261130,Path(folder),{})
        self.assertIs(facts['rows'][0]['daily_touch'],True)
        self.assertEqual(facts['summary']['daily_touch_count'],1)
        json.dumps(facts,allow_nan=False)

    def test_chart_map_does_not_lose_strong_bands_to_watch_binding(self):
        from full import structure_runtime as runtime
        base=dict(status='FROZEN',bands=[dict(lower=9,upper=10,sources=[])],center=None,active_center=False)
        daily=[dict(date=20261130,open=10,high=11,low=9,close=10)]
        drawn=dict(last_at=None,status='MISSING',centers=[],current_chain=[0,0],fractals=[],pending={})
        with patch('full.vipdoc_reader.calendar_days',return_value=[20261130,20261201]),patch.object(runtime,'read_market',return_value=(daily,[],dict(one_minute='MISSING',reason='fixture'))),patch.object(runtime,'freeze',side_effect=lambda *a,**k:dict(base,bands=[] if len(a)>4 else base['bands'])),patch.object(runtime,'draw',return_value=drawn),patch.object(runtime,'strong_positions',return_value={}) as positions:
            runtime.snapshot('002275',20261201100000,zones=[dict(lower=9.4,upper=9.5)])
        self.assertEqual(positions.call_args.args[0],base['bands'])

    def test_chat_session_remains_readable_and_reply_survives_navigation(self):
        import sys
        sys.path.insert(0,'D:/stargazer/stargazer_desktop')
        from full.trial_chat_tasks import install
        import paths,chat_archive
        entered,release=Event(),Event()
        with self.folder() as folder:
            brain=SimpleNamespace(messages=[dict(role='system',content='fixture')],archive=Path(folder)/'session.jsonl')
            app=Flask('chat-fixture')
            lock=RLock()
            @app.post('/api/chat',endpoint='chat')
            def chat():
                with lock:
                    entered.set();release.wait(3)
                    return jsonify(reply='已完成',tools=[])
            @app.route('/api/chat/session',methods=['GET','POST'],endpoint='api_chat_session')
            def session():
                with lock:return jsonify(ok=True,session='session',messages=deepcopy(brain.messages[1:]))
            with patch('full.trial_chat_tasks.STATE',Path(folder)),patch.object(paths,'data_file',side_effect=AssertionError('desktop data is outside rules_lab write root')),patch.object(chat_archive,'append') as archive:
                install(SimpleNamespace(app=app,_brain_lock=lock,get_brain=lambda:brain))
                client=app.test_client()
                try:
                    self.assertEqual(client.post('/api/chat',json=dict(message='测试')).status_code,202)
                    self.assertTrue(entered.wait(1))
                    before=time.monotonic();current=client.get('/api/chat/session').json
                    self.assertLess(time.monotonic()-before,.5)
                    self.assertTrue(current['running']);self.assertEqual(current['messages'][-1]['content'],'测试')
                    self.assertEqual(client.post('/api/chat',json=dict(message='另一个问题')).status_code,409)
                finally:release.set()
                for _ in range(100):
                    result=client.get('/api/trial/tasks/chat').json
                    if result['status']!='RUNNING':break
                    time.sleep(.01)
                self.assertEqual(result['status'],'SUCCEEDED',result)
                self.assertEqual(client.get('/api/chat/session').json['messages'][-1]['content'],'已完成')
                archive.assert_called_once()
                self.assertEqual(json.loads((Path(folder)/'background_tasks/chat.json').read_bytes())['result']['reply'],'已完成')

    def test_research_job_is_durable_and_never_repeats_when_polling(self):
        from full.trial_chat_tasks import install_operations
        import rules_lab.paths as paths
        release=Event();calls=[]
        with self.folder() as folder,patch.object(paths,'STATE',Path(folder)):
            app=Flask('research-fixture')
            @app.post('/api/research/mine')
            def mine():
                calls.append(1);release.wait(3);return jsonify(ok=True,answer=42)
            install_operations(app)
            client=app.test_client()
            try:
                self.assertEqual(client.post('/api/research/mine',json={}).status_code,202)
                self.assertEqual(client.get('/api/trial/tasks/operation').json['tasks'][0]['status'],'RUNNING')
                self.assertEqual(client.post('/api/research/mine',json={}).status_code,409)
            finally:release.set()
            for _ in range(100):
                result=client.get('/api/trial/tasks/operation?path=/api/research/mine').json
                if result['status']!='RUNNING':break
                time.sleep(.01)
            self.assertEqual(result['result']['answer'],42)
            self.assertEqual(calls,[1])
            self.assertEqual(json.loads(next((Path(folder)/'background_tasks').glob('*.json')).read_bytes())['status'],'SUCCEEDED')

    def test_manual_addition_uses_tomorrow_rule_draft_without_promoting_model(self):
        from full import unified_live as unified,strong_pool
        from full.trial_plan_chat import add_codes
        draft=dict(id='fixture',rejected=False,p_day=20261201,day=20261202,boards=['fixture'],rows=[],in_plan=[],created_at='2026-12-01T16:00:00+08:00',rule_ref='fixture@v2',rules={'trigger':{'field':'price_in_zone','op':'==','value':1}},snapshot='fixture')
        saved=[]
        row=dict(code='001330',name='fixture',boards=[],reference_close=10,atr_ref=1,zones=[dict(lower=9,upper=9.2)])
        now=datetime(2026,12,1,16,tzinfo=timezone(timedelta(hours=8)))
        with patch.object(unified,'latest',return_value=draft),patch.object(unified,'save',side_effect=saved.append),patch.object(strong_pool,'strong_watch',return_value=['fixture']),patch('full.vipdoc_reader.calendar_days',return_value=[20261130,20261201,20261202]):
            result=add_codes('帮我把001330加入明天的计划',now=now,build_row=lambda *a:row)
            self.assertIn('20261202',result['reply'])
            self.assertEqual(saved[0]['in_plan'],['001330']);self.assertEqual(saved[0]['manual_codes'],['001330'])
            planned=list(unified.plan_rows(saved[0]))[0]
            self.assertFalse(planned['selection_qualified']);self.assertEqual(planned['rule_binding']['day'],20261202)
            row['zones']=[]
            result=add_codes('帮我把001330加入计划',now=now,build_row=lambda *a:row)
            observed=list(unified.plan_rows(saved[-1]))[0]
            self.assertTrue(observed['observe_only']);self.assertNotIn('rule_binding',observed)
            self.assertIn('仅观察、不执行',result['reply'])
            from trade_plan_v1 import validate_plan
            self.assertEqual(validate_plan(dict(version=1,created_ts='20261201160000',data_date='20261201',monitor_date='20261202',stocks=[observed],boards=[])),[])
            draft['day']=20261130
            with self.assertRaisesRegex(ValueError,'不会沿用旧观察日'):
                add_codes('帮我把001330加入计划',now=now,build_row=lambda *a:row)

    def test_restart_marks_unfinished_chat_interrupted_without_reissuing(self):
        import sys
        sys.path.insert(0,'D:/stargazer/stargazer_desktop')
        import paths
        from full.trial_chat_tasks import install
        with self.folder() as folder,patch('full.trial_chat_tasks.STATE',Path(folder)):
            file=Path(folder)/'background_tasks/chat.json';file.parent.mkdir(parents=True)
            file.write_text(json.dumps(dict(status='RUNNING',id='old')),encoding='utf-8')
            app=Flask('restart-fixture');calls=[]
            @app.post('/api/chat',endpoint='chat')
            def chat():calls.append(1);return jsonify(reply='unexpected')
            @app.route('/api/chat/session',endpoint='api_chat_session')
            def session():return jsonify(ok=True,messages=[])
            install(SimpleNamespace(app=app,_brain_lock=RLock()))
            result=app.test_client().get('/api/trial/tasks/chat').json
            self.assertEqual(result['status'],'INTERRUPTED');self.assertEqual(calls,[])
            self.assertEqual(json.loads(file.read_bytes())['status'],'INTERRUPTED')

    def test_empty_stale_board_draft_can_be_rebased_for_explicit_manual_addition(self):
        from full import unified_live as unified,strong_pool
        from full.trial_plan_chat import add_codes
        draft=dict(id='old',rejected=False,p_day=20261201,day=20261202,boards=['old'],
                   rows=[dict(code='000001',zones=[])],in_plan=[],created_at='2026-12-01T16:00:00+08:00',
                   rule_ref='fixture@v2',rules={},snapshot='fixture',model_enabled=True)
        saved=[]
        row=dict(code='001330',name='fixture',boards=[],reference_close=10,atr_ref=1,zones=[])
        now=datetime(2026,12,1,22,tzinfo=timezone(timedelta(hours=8)))
        with patch.object(unified,'latest',return_value=draft),patch.object(unified,'save',side_effect=saved.append),patch.object(strong_pool,'strong_watch',return_value=['current']),patch('full.vipdoc_reader.calendar_days',return_value=[20261201,20261202]):
            reply=add_codes('请帮我把001330加入计划',now=now,build_row=lambda *a:row)
            self.assertIn('原草案保留',reply['reply'])
            self.assertEqual(saved[0]['boards'],['current'])
            self.assertEqual([r['code'] for r in saved[0]['rows']],['001330'])
            self.assertEqual(saved[0]['in_plan'],['001330'])
            self.assertTrue(saved[0]['manual_only']);self.assertFalse(saved[0]['model_enabled'])
            self.assertEqual(saved[0]['previous_draft_id'],'old')
            self.assertEqual(draft['in_plan'],[]);self.assertEqual(draft['boards'],['old'])
            draft['in_plan']=['000001']
            with self.assertRaisesRegex(ValueError,'原草案保留'):
                add_codes('请帮我把001330加入计划',now=now,build_row=lambda *a:row)
            draft.update(boards=['current'],in_plan=[f'{i:06d}' for i in range(10)])
            with self.assertRaisesRegex(ValueError,'最多10只'):
                add_codes('请帮我把001330加入计划',now=now,build_row=lambda *a:row)
            self.assertEqual(len(saved),1)

    def test_background_refresh_follows_reply_consumption(self):
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const timers=[],events=[];
let active=false;
const fetch=async (input,options={})=>{
 const url=new URL(input,'http://localhost');
 if(options.method==='POST'){active=true;return new Response(JSON.stringify({id:'job',running:true}),{status:202});}
 if(url.pathname==='/api/trial/tasks/operation'&&!url.search)return new Response(JSON.stringify({tasks:[]}));
 if(!active)return new Response(JSON.stringify({status:'IDLE'}));
 return new Response(JSON.stringify({id:'job',status:'SUCCEEDED',http_status:200,result:{reply:'done'}}));
};
const window={fetch,dispatchEvent:e=>events.push(e.type)};
const context={window,Response,URL,location:{pathname:'/',href:'http://localhost'},
 document:{createElement:()=>({setAttribute(){}}),addEventListener(){}},
 setTimeout:(fn)=>{timers.push(fn);},setInterval:()=>{},CustomEvent:class{constructor(type){this.type=type}}};
vm.createContext(context);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),context);
(async()=>{
 await Promise.resolve();events.length=0;
 const response=await window.fetch('/api/chat',{method:'POST',signal:new AbortController().signal});
 assert.equal((await response.json()).reply,'done');
 assert(!events.includes('trial-chat-complete'),'refresh raced the consumer and could duplicate the reply');
 timers.forEach(fn=>fn());assert(events.includes('trial-chat-complete'));
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        result=subprocess.run(['node','-e',script,str(Path(__file__).resolve().parents[1]/'full/static/background.js')],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_upgrade_keeps_conversation_evidence_and_archived_records(self):
        from full.trial_migration import migrate
        with self.folder() as folder:
            root=Path(folder);previous=root/'previous';runtime=root/'new';production=root/'production'
            classic=runtime/'stargazer_desktop/dist';old=previous/'stargazer_desktop/dist'
            for directory in (production,classic,old):
                directory.mkdir(parents=True);(directory/'config.yaml').write_text('push: {}',encoding='utf-8')
            marker=previous/'stagazer_r/full_edition/data/trial_import.json'
            marker.parent.mkdir(parents=True);marker.write_text('{"notifications_from":"fixture"}',encoding='utf-8')
            records=['analysis_a.json','tool_evidence_b.json','history/review_c.json','chat_session_test.jsonl']
            for name in records:
                file=old/'data/assistant'/name;file.parent.mkdir(parents=True,exist_ok=True)
                file.write_text('{"fixture":true}\n',encoding='utf-8')
            migrate(runtime,previous,production,new_config=True)
            for name in records:
                source=old/'data/assistant'/name;target=classic/'data/assistant'/name
                self.assertEqual(target.read_bytes(),source.read_bytes())
                self.assertEqual(target.stat().st_mtime_ns,source.stat().st_mtime_ns)
