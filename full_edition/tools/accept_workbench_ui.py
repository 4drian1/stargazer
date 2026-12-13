"""Actual candidate UI acceptance. No monitoring, paid calls or real push."""
import base64
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import shutil
import sys
import time
import urllib.request
from websockets.sync.client import connect

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve();report.mkdir(exist_ok=True)
if '--source-css' in sys.argv:
    if runtime.parent.parent.name!='stargazer_full_trial_20261202_r35':
        raise ValueError('CSS development overlay is restricted to this turn\'s disposable R35 candidate')
    shutil.copyfile(Path(__file__).resolve().parents[1]/'full/static/refinements.css',runtime/'stagazer_r/full_edition/full/static/refinements.css')
spec=importlib.util.spec_from_file_location('qa_launcher',Path(__file__).with_name('desktop_trial_launcher.py'))
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
launcher.WORK=runtime.parent;launcher.TEMP=runtime.parent/'tmp'
desktop=launcher.Desktop();desktop.runtime=runtime;browser=None
try:
    url=desktop.start_service('classic',self_test=True)
    with socket.socket() as port_socket:
        port_socket.bind(('127.0.0.1',0));port=port_socket.getsockname()[1]
    browser=subprocess.Popen([r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        '--headless','--disable-gpu','--no-first-run','--disable-background-networking','--hide-scrollbars',
        '--window-size=1600,1050',f'--remote-debugging-port={port}',
        '--user-data-dir='+str(runtime.parent/'tmp/workbench_capture'),url],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    deadline=time.monotonic()+90
    while True:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list',timeout=2) as r:
                page=next(p for p in json.load(r) if p['type']=='page' and p['url'].startswith(url))
            break
        except (OSError,StopIteration):
            if time.monotonic()>deadline:raise
            time.sleep(.3)
    with connect(page['webSocketDebuggerUrl']) as ws:
        sequence=0;errors=[];contexts={}
        def command(method,params=None):
            global sequence
            sequence+=1;ws.send(json.dumps(dict(id=sequence,method=method,params=params or {})))
            while True:
                result=json.loads(ws.recv(timeout=45))
                if result.get('method')=='Runtime.exceptionThrown':errors.append(result['params'])
                if result.get('method')=='Runtime.executionContextCreated':
                    context=result['params']['context']
                    if context.get('auxData',{}).get('isDefault'):
                        contexts[context['auxData']['frameId']]=context['id']
                if result.get('id')==sequence:
                    if 'error' in result:raise RuntimeError(result['error'])
                    return result['result']
        def js(code,await_promise=False):
            r=command('Runtime.evaluate',dict(expression=code,returnByValue=True,awaitPromise=await_promise))
            if 'exceptionDetails' in r:raise RuntimeError(r['exceptionDetails'])
            return r['result'].get('value')
        def until(code):
            end=time.monotonic()+35
            while not js(code):
                if time.monotonic()>end:
                    (report/'ui_failure.json').write_text(json.dumps(dict(condition=code,errors=errors,body=js('document.body.innerText'),dom=js('document.querySelector("main")?.outerHTML')),ensure_ascii=False),encoding='utf8')
                    shot('ui_failure.png')
                    raise RuntimeError('Timed out: '+code)
                time.sleep(.25)
        def ready():until("Boolean(document.querySelector('#structure-chart svg [data-candle]'))")
        def shot(name):(report/name).write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
        def nav(label):js("[...document.querySelectorAll('.main-nav button')].find(b=>b.textContent.replace(/\\s/g,'')==="+json.dumps(label)+").click()")
        def chart_repair_tests():
            nav('总览');until("Boolean(document.querySelector('.trial-index-tabs select'))")
            js("document.querySelector('.trial-index-tabs select').value='SSE';document.querySelector('.trial-index-tabs select').dispatchEvent(new Event('change'))")
            until("document.querySelector('#structure-chart [role=status]').textContent.startsWith('SSE') && !!document.querySelector('.structure-inline svg [data-candle]')")
            assert js("getComputedStyle(document.querySelector('.trial-index-tabs select')).colorScheme==='dark'")
            assert js("getComputedStyle(document.querySelector('.trial-index-tabs select option')).backgroundColor==='rgb(18, 21, 21)'")
            js("document.querySelector('.trial-index-toolbar [data-period=\"5m\"]').click()")
            assert js("document.querySelectorAll('.structure-inline svg [data-volume]').length>0")
            shot('修复后_总览分钟成交量.png')
            js("document.querySelector('.trial-index-tabs select').value='SZSE';document.querySelector('.trial-index-tabs select').dispatchEvent(new Event('change'))")
            until("document.querySelector('#structure-chart [role=status]').textContent.startsWith('SZSE')")
            assert js("""(async()=>{const s=(await(await fetch('/api/structure/snapshot?code=SZSE&cutoff=20261202150000')).json()).snapshot;return s.daily_bars.length===600&&!s.quality.daily_gaps.length&&Boolean(s.source.daily_history_root);})()""",True)
            js("document.querySelector('.trial-detail-open').click()")
            ready()
            js("document.querySelector('#structure-chart [data-period=\"5m\"]').click();const input=document.querySelector('#structure-chart input[type=datetime-local]');input.value='2026-12-02T15:00';[...document.querySelectorAll('#structure-chart button')].find(b=>b.textContent==='按截止重算').click()")
            until("document.querySelector('#structure-chart [role=status]').textContent.includes('2026-12-02 15:00:00') && !!document.querySelector('#structure-chart svg [data-candle]')")
            for layer in ('segments','center','golden'):
                js("(()=>{const b=document.querySelector('#structure-chart [data-overlay="+layer+"]');if(b.getAttribute('aria-pressed')!=='true')b.click();})()")
            actual=js("""(async()=>{const data=await(await fetch('/api/structure/snapshot?code=SZSE&cutoff=20261202150000')).json();const s=data.snapshot,b=s.minute_bars.slice(-100),visible=new Set(b.map(x=>x.ts)),moves=[...s.structure.segments,...s.structure.pending_segments];return {clipped:moves.filter(p=>p.start_at<b[0].ts&&p.end_at>=b[0].ts).length,rendered:document.querySelectorAll('#structure-chart [data-structure-move=segments]').length,boxes:[...document.querySelectorAll('#structure-chart [data-auto-layer=center]')].filter(n=>n.tagName==='rect').map(n=>({x:+n.getAttribute('x'),width:+n.getAttribute('width')})),goldStroke:[...document.querySelectorAll('#structure-chart [data-auto-layer=golden]')].every(n=>n.getAttribute('stroke')==='none')};})()""",True)
            assert actual['clipped']>0 and actual['rendered']>0,actual
            assert actual['goldStroke']
            assert all(box['width']<1004 for box in actual['boxes']),actual
            shot('修复后_深证结构范围.png')
            js("document.querySelector('#structure-chart').close()")
            nav('策略规则');until("document.querySelector('#trial-module-frame')?.src.endsWith('/trial-module/strategy')")
            def strategy_js(code):
                tree=command('Page.getFrameTree')['frameTree']
                def find(node):
                    if node['frame']['url'].endswith('/trial-module/strategy'):return node['frame']['id']
                    for child in node.get('childFrames',[]):
                        value=find(child)
                        if value:return value
                frame=find(tree)
                if frame not in contexts:return None
                result=command('Runtime.evaluate',dict(expression=code,contextId=contexts[frame],returnByValue=True))
                if 'exceptionDetails' in result:raise RuntimeError(result['exceptionDetails'])
                return result['result'].get('value')
            deadline=time.monotonic()+40
            while not strategy_js("!!document.querySelector('#ruleRef option') && document.querySelector('#selConds').children.length>0"):
                if time.monotonic()>deadline:raise RuntimeError('rule form not ready')
                time.sleep(.2)
            rules_ui=strategy_js("({panels:document.querySelectorAll('main section.panel').length,names:[...document.querySelector('#ruleRef').options].map(o=>o.textContent),history:!!document.querySelector('#historyRuleRef')})")
            assert rules_ui['panels']==1 and rules_ui['names']==['绿盘低吸+黄金分割'] and not rules_ui['history'],rules_ui
            shot('修复后_战法规则.png')
            (report/'chart_repair_ui.json').write_text(json.dumps(dict(ok=True,chart=actual,rules=rules_ui,dark_index_options=True,minute_volume_visible=True),ensure_ascii=False,indent=2),encoding='utf8')
        def workspace_tests():
            until("Boolean(document.querySelector('.main-nav'))")
            if not js("!!document.querySelector('.sg-assistant')"):nav('Stargazer助手')
            until("Boolean(document.querySelector('#sg-conversation-toggle'))")
            js("fetch('/api/chat/session').then(r=>r.json())",True)
            js("document.querySelector('#sg-conversation-toggle').click()")
            until("!document.querySelector('#sg-conversations').hidden && document.querySelector('#sg-conversations .sg-conversation-list').children.length>0")
            session_test=js("""(async()=>{const call=async body=>(await(await fetch('/api/trial/sessions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json());const one=await call({action:'new'}),id=one.active;await call({action:'rename',id,title:'验收专用对话'});await call({action:'new'});await call({action:'select',id});const active=await(await fetch('/api/chat/session')).json();if(active.session!=='chat_session_'+id)throw Error('session selection failed');await call({action:'new'});await call({action:'delete',id});return id;})()""",True)
            assert js("[...document.querySelectorAll('.heading-actions button')].filter(b=>b.textContent.trim()==='新建会话').every(b=>getComputedStyle(b).display==='none')")
            js("document.querySelector('#sg-conversation-toggle').click();document.querySelector('#sg-conversation-toggle').click()")
            until("document.querySelector('#sg-conversations').textContent.includes('回收站')")
            js("document.querySelector('#sg-conversations [data-tab=trash]').click()")
            until("document.querySelector('#sg-conversations').textContent.includes('验收专用对话')")
            shot('实际助手_对话历史.png')
            js("document.querySelector('#sg-conversation-toggle').click()")
            js("""fetch('/api/trial/status-reports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({client:{title:'验收状态报告',detail:'缺20261203五分钟行情，仅影响该周期结构计算 · '+Date.now(),source:'验收专用'}})})""",True)
            until("document.querySelector('#sg-report-toasts').textContent.includes('验收状态报告')")
            js("[...document.querySelectorAll('#sg-report-toasts section')].find(n=>n.textContent.includes('验收状态报告')).querySelector('button').click()")
            until("document.querySelector('.sg-reports-dialog[open]')?.textContent.includes('验收状态报告')")
            shot('实际状态报告.png')
            js("document.querySelector('.sg-reports-dialog[open]').close()")
            # The research page is cross-origin locally; select its real frame context.
            nav('复盘研究');js("document.querySelector('[data-review-mode=review]').click()")
            until("!!document.querySelector('#trial-module-frame')?.src.endsWith('/trial-module/review')")
            def frame_js(code,await_promise=False):
                tree=command('Page.getFrameTree')['frameTree']
                def find(node):
                    if node['frame']['url'].endswith('/trial-module/review'):return node['frame']['id']
                    for child in node.get('childFrames',[]):
                        found=find(child)
                        if found:return found
                frame=find(tree)
                if frame not in contexts:return None
                value=command('Runtime.evaluate',dict(expression=code,contextId=contexts[frame],returnByValue=True,awaitPromise=await_promise))
                if 'exceptionDetails' in value:raise RuntimeError(value['exceptionDetails'])
                return value['result'].get('value')
            deadline=time.monotonic()+40
            while not frame_js("!!document.querySelector('.review-tabs')"):
                if time.monotonic()>deadline:raise RuntimeError('research iframe not ready')
                time.sleep(.3)
            frame_js("[...document.querySelectorAll('.review-tabs button')].find(b=>b.textContent==='单因子研究').click()")
            deadline=time.monotonic()+25
            while not frame_js("researchCalendar.length>0 && !document.querySelector('.research-actions button').disabled"):
                if time.monotonic()>deadline:raise RuntimeError('research calendar missing')
                time.sleep(.2)
            assert frame_js("document.querySelector('#factorExpr').value==='ret_5d' && document.querySelector('#factorExpr').getBoundingClientRect().height>=36 && document.querySelector('#factorExpr').getBoundingClientRect().width>350")
            frame_js("researchRange('factor','factorP',1)")
            dates=frame_js("({n:researchCalendar.length,tail:researchCalendar.slice(-3),start:document.querySelector('#factorStart').value,end:document.querySelector('#factorEnd').value,raw:document.querySelector('#factorP').value})")
            (report/'research_dates.json').write_text(json.dumps(dates,ensure_ascii=False,indent=2),encoding='utf-8')
            assert frame_js("researchDays('factorP').length>=15")
            shot('实际因子研究.png')
            frame_js("researchRange('factor','factorP',0)")
            assert frame_js("researchDays('factorP').length===1")
            frame_js("[...document.querySelectorAll('.research-actions button')].find(b=>b.textContent==='开始评估').click()")
            deadline=time.monotonic()+90
            while not frame_js("!!document.querySelector('.research-metrics,.error-view')"):
                if time.monotonic()>deadline:raise RuntimeError('factor result not completed')
                time.sleep(.3)
            assert frame_js("!!document.querySelector('.research-metrics')")
            time.sleep(2.5)
            assert frame_js("document.querySelector('#trial-background-status').textContent===''")
            shot('实际因子研究_结果.png')
            (report/'workspace_ui.json').write_text(json.dumps(dict(ok=True,conversation_switch=True,trash_recovery_ui=True,session_id=session_test,status_report_open=True,research_input_36px=True,month_and_single_day=True,actual_factor_evaluation=True,paid_calls=0,real_messages=0),ensure_ascii=False,indent=2),encoding='utf8')
        command('Runtime.enable')
        if '--workspace-only' in sys.argv:
            workspace_tests()
            print('Workspace forms and status acceptance passed')
            raise SystemExit(0)
        until("Boolean(document.querySelector('main[data-workbench=overview] .structure-inline svg [data-volume]') && document.querySelector('[data-structure] .structure-card-body p'))")
        assert js("document.querySelector('.brand span').textContent==='Stargazer'")
        js("""(async()=>{for(const workspace of ['验收专用:详细结构:002275','另一页面:详细结构:002275'])for(const period of ['1d','5m']){const key={workspace,code:'002275',period};const old=await(await fetch('/api/trial/annotations?'+new URLSearchParams(key))).json();await fetch('/api/trial/annotations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key,drawings:[],revision:old.revision})});}})()""",True)
        metrics=js("""(()=>{const main=document.querySelector('main'),chart=document.querySelector('.trial-unified-market').getBoundingClientRect(),side=document.querySelector('[data-structure]').getBoundingClientRect();return {width:innerWidth,scroll:document.documentElement.scrollWidth,chart:{x:chart.x,y:chart.y,width:chart.width},side:{x:side.x,y:side.y,width:side.width},font:getComputedStyle(main.querySelector('h1')).fontSize,volume:document.querySelectorAll('[data-volume]').length,overview_drawing:!!document.querySelector('.structure-inline .personal-drawing-tools')};})()""")
        assert metrics['scroll']<=metrics['width'] and metrics['side']['x']>metrics['chart']['x']+metrics['chart']['width']-2,metrics
        assert metrics['volume']>=30 and not metrics['overview_drawing'],metrics
        assert js("getComputedStyle(document.querySelector('.workbench-sidebar-extra')).display!=='none'")
        assert js("document.querySelectorAll('.inline-chart-menu').length===2")
        shot('实际总览_1600.png')
        command('Emulation.setDeviceMetricsOverride',dict(width=1224,height=782,deviceScaleFactor=1,mobile=False))
        assert js('document.documentElement.scrollWidth<=innerWidth+1')
        shot('实际总览_1224.png')
        js("window.openStargazerChart('002275',true,'验收专用')");ready()
        until("Boolean(document.querySelector('.personal-drawing-tools')) && !document.querySelector('.personal-drawing-tools').textContent.includes('正在读取')")
        def tool(name):js("document.querySelector('[data-drawing-tool="+name+"]').click()")
        def action(label):js("[...document.querySelectorAll('.personal-drawing-tools button')].find(b=>b.textContent==="+json.dumps(label)+").click()")
        def mouse(kind,pos):
            command('Input.dispatchMouseEvent',dict(type=kind,x=pos[0],y=pos[1],button='none' if kind=='mouseMoved' else 'left',buttons=0 if kind=='mouseReleased' else 1,clickCount=1))
        def click(pos):mouse('mousePressed',pos);mouse('mouseReleased',pos)
        def drag(a,b):mouse('mousePressed',a);mouse('mouseMoved',b);mouse('mouseReleased',b)
        js("document.querySelector('#structure-chart svg').scrollIntoView({block:'center'})")
        def points():return js("""(()=>{const s=document.querySelector('#structure-chart svg'),v=s.viewBox.baseVal;s.scrollIntoView({block:'center'});return [[.22,.25],[.48,.38],[.55,.18]].map(([x,y])=>{const p=new DOMPoint(x*v.width,y*v.height).matrixTransform(s.getScreenCTM());return [p.x,p.y]})})()""")
        a,b,c=points()
        tool('line')
        js("document.querySelector('[aria-label=标注线宽]').value='3';document.querySelector('[aria-label=标注线型]').value='dashed'")
        mouse('mousePressed',a);mouse('mouseMoved',b)
        assert js("!!document.querySelector('[data-drawing-preview]') && StargazerDrawings.busy()")
        mouse('mouseReleased',b)
        assert js("!!document.querySelector('[data-personal-id][stroke-width=\"3\"][stroke-dasharray]')")
        tool('select')
        def handle():return js("""(()=>{const h=document.querySelector('[data-handle="1"]'),p=new DOMPoint(h.cx.baseVal.value,h.cy.baseVal.value).matrixTransform(h.getScreenCTM());return [p.x,p.y]})()""")
        def endpoint():return js("document.querySelector('[data-handle=\"1\"]').getAttribute('cy')")
        before=endpoint();drag(handle(),c);after=endpoint()
        assert before!=after and abs(handle()[1]-c[1])<3,(before,after,handle(),c)
        action('撤销');assert endpoint()==before,(endpoint(),before)
        action('重做');assert endpoint()==after
        p=js("""(()=>{const h=document.querySelector('[data-personal-id] line'),x=(h.x1.baseVal.value+h.x2.baseVal.value)/2,y=(h.y1.baseVal.value+h.y2.baseVal.value)/2,p=new DOMPoint(x,y).matrixTransform(h.getScreenCTM());return [p.x,p.y]})()""")
        drag(p,[p[0]+18,p[1]-15])
        assert endpoint()!=after
        action('撤销');assert endpoint()==after
        tool('line');click(points()[0])
        time.sleep(16)
        assert js("StargazerDrawings.busy() && !!document.querySelector('[data-drawing-start]')")
        action('取消绘制');assert not js("StargazerDrawings.busy()")
        for i,name in enumerate(['arrow','ray','rectangle','fib','measure'],2):
            tool(name);click(points()[0]);click(points()[1])
            assert js("document.querySelectorAll('[data-personal-id]').length")==i,name
        tool('channel');a,b,c=points();drag(a,b);click(points()[2])
        for name in ['text','horizontal']:tool(name);click(points()[2])
        assert js("document.querySelectorAll('[data-personal-id]').length===9")
        js("[...document.querySelectorAll('.personal-drawing-tools button')].find(b=>b.textContent==='保存标注').click()")
        until("document.querySelector('.personal-drawing-tools>span').textContent==='已保存'")
        shot('实际详细结构_手绘.png')
        js("document.querySelector('#structure-chart [data-period=\"5m\"]').click()")
        until("!document.querySelector('.personal-drawing-tools').textContent.includes('正在读取')")
        assert js("document.querySelectorAll('[data-personal-id]').length===0")
        js("document.querySelector('#structure-chart [data-period=\"1d\"]').click()")
        assert js("document.querySelectorAll('[data-personal-id]').length===9")
        js("window.openStargazerChart('002275',true,'另一页面')");ready()
        until("!document.querySelector('.personal-drawing-tools').textContent.includes('正在读取')")
        assert js("document.querySelectorAll('[data-personal-id]').length===0")
        js("document.querySelector('#structure-chart').close()")
        until("Boolean(document.querySelector('.structure-inline svg'))")
        assert js("!document.querySelector('.structure-inline .personal-drawing-tools') && !document.querySelector('.structure-inline [data-personal-id]')")
        nav('Stargazer助手');until("Boolean(document.querySelector('#agent-workbench'))")
        assert js("document.querySelector('#agent-workbench').hidden && document.querySelector('#agent-sidebar-toggle').getAttribute('aria-expanded')==='false'")
        assert js("document.querySelector('.sg-chat').getBoundingClientRect().width>document.querySelector('main').clientWidth*.85")
        js("document.querySelector('#agent-sidebar-toggle').click()")
        until("!document.querySelector('#agent-workbench').hidden")
        assert js("document.querySelectorAll('#agent-workbench details,#agent-workbench select').length===0")
        assistant_metrics=js("""(()=>Object.fromEntries(['main','.page-heading','.sg-assistant','.sg-chat','#agent-workbench','.agent-history-note'].map(s=>{const e=document.querySelector(s),r=e?.getBoundingClientRect();return [s,r?{x:r.x,y:r.y,width:r.width,height:r.height,display:getComputedStyle(e).display,row:getComputedStyle(e).gridRow,column:getComputedStyle(e).gridColumn,parent:e.parentElement.className}:null];})))()""")
        assistant_metrics['children']=js("[...document.querySelector('main').children].map(x=>({tag:x.tagName,cls:x.className,text:x.textContent.slice(0,50)}))")
        (report/'assistant_metrics.json').write_text(json.dumps(assistant_metrics,ensure_ascii=False,indent=2),encoding='utf8')
        assert assistant_metrics['.sg-chat']['y']<300 and assistant_metrics['.sg-chat']['width']>600,assistant_metrics
        assert js('document.documentElement.scrollWidth<=innerWidth+1')
        js("document.querySelector('[data-agent-tab=research]').click()")
        until("!document.querySelector('#agent-workbench').textContent.includes('正在读取研究证据')")
        shot('实际助手研究.png')
        js("document.querySelector('[data-agent-tab=facts]').click();document.querySelector('#agent-workbench input[maxlength=\"6\"]').value='002275';[...document.querySelectorAll('#agent-workbench button')].find(b=>b.textContent==='读取事实').click()")
        until("[...document.querySelectorAll('#agent-workbench button')].some(b=>b.textContent==='查看证据图表 →')")
        expected_cutoff=js("JSON.parse([...document.querySelectorAll('#agent-workbench pre')].find(p=>p.textContent.includes('CURRENT_STRATEGY_FACTS_V1')).textContent).cutoff")
        js("[...document.querySelectorAll('#agent-workbench button')].find(b=>b.textContent==='查看证据图表 →').click()")
        ready()
        assert str(expected_cutoff)==js("document.querySelector('#structure-chart input[type=datetime-local]').value.replace(/[-:T]/g,'').padEnd(14,'0')")
        until("document.querySelector('#structure-chart [role=status]').textContent.includes('固定截止')")
        js("document.querySelector('#structure-chart').close()")
        js("document.querySelector('#agent-sidebar-toggle').click()")
        assert js("document.querySelector('#agent-workbench').hidden && document.querySelector('.sg-chat').getBoundingClientRect().width>document.querySelector('main').clientWidth*.85")
        shot('实际助手_完整聊天.png')
        artifact=js("""(async()=>{const r=await fetch('/api/trial/charts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:'002275',cutoff:20261202150000,period:'5m'})});const d=await r.json();if(!d.running)throw Error(JSON.stringify(d));for(let i=0;i<300;i++){await new Promise(resolve=>setTimeout(resolve,100));const t=await(await fetch('/api/trial/tasks/agent-operation?path=/api/trial/charts')).json();if(t.status==='RUNNING')continue;if(t.status!=='SUCCEEDED')throw Error(JSON.stringify(t));return t.result.artifact;}throw Error('chart timeout');})()""",True)
        js("const message=document.createElement('div');message.textContent="+json.dumps(artifact['chat_marker'])+";document.querySelector('.sg-chat-log').append(message)")
        artifact_selector='[data-agent-artifact="'+artifact['id']+'"]'
        until("Boolean(document.querySelector("+json.dumps(artifact_selector+' img')+")?.naturalWidth)")
        downloads=report/'downloads';downloads.mkdir(exist_ok=True)
        command('Browser.setDownloadBehavior',dict(behavior='allow',downloadPath=str(downloads)))
        js("[...document.querySelector("+json.dumps(artifact_selector)+").querySelectorAll('button')].find(b=>b.textContent==='下载PNG').click()")
        image_file=downloads/('Stargazer-'+artifact['id'][:12]+'.png')
        deadline=time.monotonic()+15
        while not image_file.exists():
            if time.monotonic()>deadline:raise RuntimeError('PNG download missing')
            time.sleep(.1)
        assert image_file.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
        js("document.querySelector("+json.dumps(artifact_selector)+").scrollIntoView({block:'center'})")
        shot('实际助手_聊天出图.png')
        js("[...document.querySelector("+json.dumps(artifact_selector)+").querySelectorAll('button')].find(b=>b.textContent==='打开详细结构').click()")
        until("document.querySelector('#structure-chart input[type=datetime-local]').value.replace(/[-:T]/g,'').padEnd(14,'0')==='20261202150000'")
        ready();until("document.querySelector('#structure-chart [role=status]').textContent.includes('2026-12-02 15:00:00')")
        assert js("document.querySelector('#structure-chart [data-period=\"5m\"]').getAttribute('aria-pressed')==='true'")
        js("document.querySelector('#structure-chart').close()")
        workspace_tests()
        chart_repair_tests()
        (report/'ui_acceptance.json').write_text(json.dumps(dict(ok=True,metrics=metrics,drawings=dict(saved=True,period_isolation=True,page_isolation=True,overview_read_only=True),research_panel=True,collapsible_sidebar_default_hidden=True,chat_full_width=True,no_dropdowns=True,evidence_chart_same_cutoff=True,chat_artifact_download=True,artifact=artifact,errors=errors),ensure_ascii=False,indent=2),encoding='utf8')
        assert not errors,errors
    browser.terminate();browser.wait(timeout=10);browser=None
    desktop.close()
    desktop=launcher.Desktop();desktop.runtime=runtime
    new_url=desktop.start_service('classic',self_test=True)
    query='?workspace='+urllib.parse.quote('验收专用:详细结构:002275')+'&code=002275&period=1d'
    # The saved UI key includes the explicit scope followed by the detailed-view suffix.
    key={'workspace':'验收专用:详细结构:002275','code':'002275','period':'1d'}
    with urllib.request.urlopen(new_url+'/api/trial/annotations?'+urllib.parse.urlencode(key)) as r:stored=json.load(r)
    assert len(stored['drawings'])==9 and len({d['kind'] for d in stored['drawings']})==9,stored
    (report/'restart_annotations.json').write_text(json.dumps(dict(ok=True,revision=stored['revision'],count=len(stored['drawings']))),encoding='utf8')
    print('UI and restart annotation acceptance passed')
finally:
    if browser:browser.terminate()
    desktop.close()
