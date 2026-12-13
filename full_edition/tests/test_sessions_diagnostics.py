from contextlib import ExitStack, closing
from pathlib import Path
from threading import RLock, Event, Thread
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import json
import os
import subprocess
import sys
import unittest

from flask import Flask
from rules_lab.paths import TMP
from full import chat_sessions, status_reports


class SessionsDiagnostics(unittest.TestCase):
    def setUp(self):
        self.folder=TMP/'sessions_diagnostics'/uuid4().hex
        self.folder.mkdir(parents=True)

    def test_session_resume_archive_trash_restart_and_full_record(self):
        import assistant_workflow as workflow
        import chat_archive
        app=Flask(__name__)
        server=SimpleNamespace(app=app,_brain=None,_brain_lock=RLock())

        class Brain:
            def __init__(self,fresh=False):
                self.archive,self.messages=chat_archive.open_session(dict(role='system',content='current'),fresh=fresh)
        def get_brain():
            if server._brain is None:server._brain=Brain()
            return server._brain
        server.get_brain=get_brain
        with ExitStack() as stack:
            stack.enter_context(patch.object(workflow,'root',return_value=self.folder/'assistant'))
            stack.enter_context(patch.object(chat_sessions,'STATE',self.folder/'state'))
            stack.enter_context(patch.object(chat_archive,'open_session',chat_archive.open_session))
            stack.enter_context(patch.dict(sys.modules,{'agent.brain':SimpleNamespace(Brain=Brain)}))
            chat_sessions.install(server)
            client=app.test_client()
            first=client.post('/api/trial/sessions',json=dict(action='new')).json['active']
            old=server._brain.archive
            rows=[dict(role='user' if i%2==0 else 'assistant',content='历史消息'+str(i)) for i in range(50)]
            chat_archive.append(old,rows)
            second=client.post('/api/trial/sessions',json=dict(action='new')).json['active']
            self.assertNotEqual(first,second)
            value=client.get('/api/trial/sessions?id='+first).json
            self.assertEqual(len(value['messages']),50)
            self.assertEqual(client.post('/api/trial/sessions',json=dict(action='select',id=first)).status_code,200)
            self.assertEqual(server._brain.archive,old)
            self.assertEqual(len(server._brain.messages),51)
            chat_archive.append(server._brain.archive,[dict(role='assistant',content='继续旧话题')])
            client.post('/api/trial/sessions',json=dict(action='rename',id=first,title='战法复盘'))
            self.assertEqual(client.get('/api/trial/sessions').json['items'][0]['title'],'战法复盘')
            self.assertEqual(client.post('/api/trial/sessions',json=dict(action='delete',id=first)).status_code,400)
            client.post('/api/trial/sessions',json=dict(action='select',id=second))
            client.post('/api/trial/sessions',json=dict(action='archive',id=first))
            self.assertTrue(next(r for r in client.get('/api/trial/sessions').json['items'] if r['id']==first)['archived'])
            client.post('/api/trial/sessions',json=dict(action='select',id=first))
            server._brain=None
            self.assertEqual(get_brain().archive.parent,self.folder/'assistant/history')
            self.assertEqual(get_brain().messages[-1]['content'],'继续旧话题')
            client.post('/api/trial/sessions',json=dict(action='select',id=second))
            client.post('/api/trial/sessions',json=dict(action='delete',id=first))
            self.assertEqual(client.post('/api/trial/sessions',json=dict(action='select',id=first)).status_code,400)
            client.post('/api/trial/sessions',json=dict(action='restore',id=first))
            self.assertTrue((self.folder/'assistant'/old.name).exists())
            self.assertEqual(client.get('/api/trial/sessions?id=../bad').status_code,400)
            app.config['STARGAZER_CHAT_BUSY']=lambda:True
            self.assertEqual(client.post('/api/trial/sessions',json=dict(action='new')).status_code,409)
            entered,release=Event(),Event()
            def busy():
                with server._brain_lock:
                    entered.set();release.wait(3)
            thread=Thread(target=busy);thread.start();self.assertTrue(entered.wait(1))
            try:
                self.assertEqual(client.get('/api/trial/sessions?id='+first).status_code,200)
                self.assertEqual(client.post('/api/trial/sessions',json=dict(action='new')).status_code,409)
            finally:
                release.set();thread.join()

    def test_diagnostics_redaction_dedup_dismiss_and_actual_gaps(self):
        with patch.object(status_reports,'STATE',self.folder):
            app=Flask(__name__);status_reports.install(app)
            @app.get('/api/broken')
            def broken():return dict(ok=False,error='key=sk-abcdef1234567890 https://secret.test?token=private'),500
            client=app.test_client()
            response=client.get('/api/broken')
            self.assertEqual(response.status_code,500)
            identifier=response.headers['X-Stargazer-Report']
            client.get('/api/broken')
            data=client.get('/api/trial/status-reports').json
            self.assertEqual(len(data['items']),1)
            self.assertEqual(data['items'][0]['count'],2)
            self.assertNotIn('abcdef',json.dumps(data))
            self.assertNotIn('private',json.dumps(data))
            client.post('/api/trial/status-reports',json=dict(id=identifier))
            client.get('/api/broken')
            self.assertTrue(client.get('/api/trial/status-reports').json['items'][0]['dismissed'])
            healthy=dict(configured=True,target_day=20261203,gaps=dict(sources=dict(tdx_daily=dict(indices=dict(SSE=dict(has_target=True,latest=20261203))),tdx_minutes=dict(indices=dict(SSE=20261203)))))
            self.assertIsNone(status_reports.inspect(healthy,'/api/market_data/state'))
            healthy['gaps']['sources']['tdx_daily']['indices']['SSE']['has_target']=False
            issue=status_reports.inspect(healthy,'/api/market_data/state')
            self.assertIn('20261203',issue['missing'][0])
            self.assertEqual(issue['severity'],'warning')
            with closing(status_reports.database()) as connection:
                self.assertEqual(len(status_reports.entries(connection)),2)
            response=client.post('/api/trial/status-reports',json=dict(client=dict(title='界面异常',detail='网络连接中断',source='界面')))
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.json['id'])

    def test_selection_failure_counts_attempts_and_reopens_after_dismissal(self):
        with patch.object(status_reports, 'STATE', self.folder):
            app = Flask(__name__)
            status_reports.install(app)

            @app.post('/api/trial/unified/select')
            def select():
                return dict(ok=False, error='缺当日行情'), 409

            @app.get('/api/pentacles/state')
            def state():
                return dict(analysis_status='FAILED', running=False, error='缺当日行情')

            client = app.test_client()
            first = client.post('/api/trial/unified/select').headers['X-Stargazer-Report']
            for _ in range(25):
                self.assertNotIn('X-Stargazer-Report', client.get('/api/pentacles/state').headers)
            client.post('/api/trial/status-reports', json=dict(id=first))
            client.get('/api/pentacles/state')
            report, = client.get('/api/trial/status-reports').json['items']
            self.assertEqual(report['count'], 1)
            self.assertTrue(report['dismissed'])
            second = client.post('/api/trial/unified/select').headers['X-Stargazer-Report']
            self.assertEqual(first, second)
            report, = client.get('/api/trial/status-reports').json['items']
            self.assertEqual(report['count'], 2)
            self.assertEqual(report['reopened_at_count'], 2)
            self.assertFalse(report['dismissed'])

    def test_bare_golden_import_available_without_green_profile_path(self):
        script="import sys;sys.path.insert(0,sys.argv[1]);import full;from golden_ladder_v3 import completed_bars,wave_levels;assert wave_levels(10,20);assert 'full/vendor' in sys.modules['golden_ladder_v3'].__file__.replace('\\\\','/')"
        result=subprocess.run([sys.executable,'-B','-c',script,str(Path(__file__).resolve().parents[1])],cwd=self.folder,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_upgrade_preserves_conversation_update_time(self):
        from full.trial_migration import copy_missing
        source=self.folder/'chat_session_source.jsonl'
        target=self.folder/'upgraded/chat_session_source.jsonl'
        source.write_text('{"role":"user","content":"历史对话"}\n',encoding='utf-8')
        os.utime(source,ns=(1700000000000000000,1700000000000000000))
        copy_missing(source,target)
        self.assertEqual(source.stat().st_mtime_ns,target.stat().st_mtime_ns)
        target.write_text('new conversation',encoding='utf-8')
        copy_missing(source,target)
        self.assertEqual(target.read_text('utf-8'),'new conversation')

    def test_status_capture_preserves_streamed_json_attachment(self):
        from flask import send_from_directory
        (self.folder/'evidence.json').write_text('{"cutoff":20261202150000}',encoding='utf-8')
        app=Flask(__name__)
        with patch.object(status_reports,'STATE',self.folder):
            status_reports.install(app)
            @app.get('/api/attachment')
            def attachment():return send_from_directory(self.folder,'evidence.json')
            response=app.test_client().get('/api/attachment')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['cutoff'],20261202150000)
            response.close()

    def test_factor_result_uses_real_backend_field_names(self):
        source=Path(__file__).resolve().parents[1]/'full/static/index.html'
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');const html=fs.readFileSync(process.argv[1],'utf8');
const source=html.slice(html.indexOf('async function doFactor(){'),html.indexOf('/* ================= Stargazer 助手'));
const out={innerHTML:'',isConnected:true},expr={value:'ret_5d'};
const context={$:s=>s==='#factorOut'?out:expr,researchDays:()=>[20261201],esc:String,api:async()=>({ok:true,days:[{p_day:20261201,n:50,n_labeled:40,rank_ic_1d:.1234}],summary:{ic_mean:.1234,ic_n:1,note:'fixture'}})};
vm.createContext(context);vm.runInContext(source,context);context.doFactor().then(()=>{assert(out.innerHTML.includes('.1234'));assert(out.innerHTML.includes('40 / 50'));assert(!out.innerHTML.includes('JSON'));}).catch(e=>{console.error(e);process.exitCode=1});
"""
        result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_factor_dates_wait_for_calendar_and_use_latest_snapshot_days(self):
        source=Path(__file__).resolve().parents[1]/'full/static/index.html'
        script=r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');const html=fs.readFileSync(process.argv[1],'utf8');
const source=html.slice(html.indexOf('async function initResearchDates('),html.indexOf('function syncResearchDates('));
const controls=[{},{}],fields={factorStart:{},factorEnd:{},factorP:{}};let resolve;
const note={isConnected:true,closest:()=>({querySelectorAll:()=>controls})};fields.factorDateNote=note;
const context={$:s=>fields[s.slice(1)],researchCalendar:[20260101],api:()=>new Promise(r=>resolve=r),syncResearchDates(){}};
vm.createContext(context);vm.runInContext(source,context);
(async()=>{const p=context.initResearchDates('factor','factorP');assert(controls.every(c=>c.disabled));assert.equal(context.researchCalendar.length,0);resolve({ok:true,days:[20261127,20261130,20261201,20261202]});await p;assert(controls.every(c=>!c.disabled));assert.equal(fields.factorStart.value,'2026-11-30');assert.equal(fields.factorEnd.value,'2026-12-02');assert.equal(fields.factorP.value,'20261130,20261201,20261202');})().catch(e=>{console.error(e);process.exitCode=1});
"""
        result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
