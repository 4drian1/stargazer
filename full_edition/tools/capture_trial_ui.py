"""Capture the real candidate UI through headless Edge; monitoring stays disabled."""
import base64
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
from websockets.sync.client import connect

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
spec=importlib.util.spec_from_file_location('preview_launcher',Path(__file__).with_name('desktop_trial_launcher.py'))
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
launcher.WORK=runtime.parent;launcher.TEMP=runtime.parent/'tmp'
desktop=launcher.Desktop();desktop.runtime=runtime
browser=None
try:
    url=desktop.start_service('classic',self_test=True)
    with socket.socket() as port_socket:
        port_socket.bind(('127.0.0.1',0));port=port_socket.getsockname()[1]
    browser=subprocess.Popen([
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        '--headless','--disable-gpu','--no-first-run','--disable-background-networking',
        '--hide-scrollbars','--window-size=1600,1100',f'--remote-debugging-port={port}',
        '--user-data-dir='+str(runtime.parent/'tmp/glass_capture_profile'),url,
    ],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    deadline=time.monotonic()+45
    while True:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list',timeout=2) as response:
                page=next(p for p in json.load(response) if p['type']=='page')
            break
        except (OSError,StopIteration):
            if time.monotonic()>deadline:raise
            time.sleep(.3)
    with connect(page['webSocketDebuggerUrl']) as ws:
        sequence=0
        def command(method,params=None):
            global sequence
            sequence+=1;ws.send(json.dumps(dict(id=sequence,method=method,params=params or {})))
            while True:
                result=json.loads(ws.recv(timeout=30))
                if result.get('id')==sequence:
                    if 'error' in result:raise RuntimeError(result['error'])
                    return result['result']
        def evaluate(expression):
            result=command('Runtime.evaluate',dict(expression=expression,returnByValue=True))
            if 'exceptionDetails' in result:raise RuntimeError(result['exceptionDetails'])
            return result['result'].get('value')
        if '--original-layout' in sys.argv:
            command('Emulation.setDeviceMetricsOverride',dict(width=1224,height=782,deviceScaleFactor=1,mobile=False))
        while not evaluate("Boolean(window.stargazerStructureBuild && document.querySelector('[data-structure] .structure-card-body p') && document.querySelector('#trial-selection')?.disabled===false && document.querySelector('.trial-unified-market svg'))"):
            if time.monotonic()>deadline:raise RuntimeError('UI not ready')
            time.sleep(.3)
        time.sleep(.5)
        if '--isolation-check' in sys.argv:
            def until(expression):
                limit=time.monotonic()+30
                while not evaluate(expression):
                    if time.monotonic()>limit:raise RuntimeError(expression)
                    time.sleep(.2)
            def nav(name):
                evaluate("[...document.querySelectorAll('.main-nav button')].find(b=>b.textContent.replace(/\\s/g,'')==="+json.dumps(name)+").click()")
            def ready():until("Boolean(document.querySelector('#structure-chart svg'))")
            def state():return evaluate("Object.fromEntries([...document.querySelectorAll('#structure-chart [data-overlay]')].map(b=>[b.dataset.overlay,b.getAttribute('aria-pressed')]))")
            original=evaluate("Object.fromEntries([...document.querySelectorAll('.trial-index-toolbar [data-overlay]')].map(b=>[b.dataset.overlay,b.getAttribute('aria-pressed')]))")
            nav('持仓');until("Boolean(document.querySelector('[data-structure-chart=\"300118\"]'))")
            evaluate("document.querySelector('[data-structure-chart=\"300118\"]').click()")
            ready()
            evaluate("[...document.querySelectorAll('#structure-chart button')].find(b=>b.textContent==='自动结构').click()")
            holding=state();assert holding['fractals']=='true' and holding['segments']=='true'
            evaluate("[...document.querySelectorAll('#structure-chart button')].find(b=>b.textContent==='规则事实解释').click()")
            until("document.querySelector('[data-fact-explanation]').textContent.includes('已生成本地规则解释')")
            text=evaluate("document.querySelector('[data-fact-explanation]').textContent")
            assert '当前事实价' in text and '300118' in text
            time.sleep(16)
            assert evaluate("document.querySelector('[data-fact-explanation]').textContent")==text,'refresh erased explanation'
            (report/'actual_explanation.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
            evaluate("document.querySelector('#structure-chart').close()")
            nav('观察名单');until("Boolean(document.querySelector('[data-structure-chart]'))")
            evaluate("window.openStargazerChart('300118')");ready()
            assert state()['fractals']=='false','holding state leaked into watchlist'
            evaluate("document.querySelector('#structure-chart [data-overlay=golden]').click()")
            watched=state();assert watched['golden']=='false'
            evaluate("document.querySelector('#structure-chart').close()")
            nav('持仓');until("Boolean(document.querySelector('[data-structure-chart=\"300118\"]'))")
            evaluate("window.openStargazerChart('300118')");ready();assert state()==holding,'holding state not retained'
            assert evaluate("document.querySelector('[data-fact-explanation]').textContent")==text
            evaluate("window.openStargazerChart('002275')");ready();assert state()['fractals']=='false','stock states leaked'
            evaluate("document.querySelector('#structure-chart').close()")
            nav('总览');until("Boolean(document.querySelector('.trial-unified-market svg'))")
            assert evaluate("Object.fromEntries([...document.querySelectorAll('.trial-index-toolbar [data-overlay]')].map(b=>[b.dataset.overlay,b.getAttribute('aria-pressed')]))")==original
            assert evaluate("document.querySelectorAll('.trial-unified-market [data-pen],.trial-unified-market [data-fractal]').length")==0
            evaluate("[...document.querySelectorAll('.trial-index-tabs button')].find(b=>b.textContent.startsWith('详细结构')).click()");ready()
            assert state()['fractals']=='false'
            evaluate("[...document.querySelectorAll('#structure-chart button')].find(b=>b.textContent==='自动结构').click()")
            evaluate("document.querySelector('#structure-chart').close()")
            until("Boolean(document.querySelector('.structure-inline svg'))")
            assert evaluate("Object.fromEntries([...document.querySelectorAll('.trial-index-toolbar [data-overlay]')].map(b=>[b.dataset.overlay,b.getAttribute('aria-pressed')]))")==original
            (report/'chart_isolation.json').write_text(json.dumps(dict(ok=True,page_and_stock_states_independent=True,index_detail_independent=True,holding_restored=True,explanation_visible=True,explanation_survived_refresh=True,paid_calls=0)),encoding='utf-8')
        if '--runtime-fixes' in sys.argv:
            controls=evaluate("""(() => {
              const buttons=[...document.querySelectorAll('.page-heading button')];
              const actions=buttons.map(b=>{const r=b.getBoundingClientRect();return {text:b.textContent,top:r.top,height:r.height,center:r.top+r.height/2};});
              const periods=[...document.querySelectorAll('.trial-index-toolbar [data-period],.trial-index-toolbar [data-overlay=ma250]')].map(b=>({name:b.textContent,pressed:b.getAttribute('aria-pressed'),background:getComputedStyle(b).backgroundImage,border:getComputedStyle(b).borderColor}));
              return {actions,periods,card:document.querySelector('[data-structure] .structure-card-body').textContent,
                useless:[...document.querySelectorAll('button')].filter(b=>['打开指数图表','适配关键位'].includes(b.textContent)).length};
            })()""")
            assert len(controls['actions'])==2 and abs(controls['actions'][0]['center']-controls['actions'][1]['center'])<1,controls
            assert len(controls['periods'])==3,controls
            assert controls['periods'][0]['pressed']=='true' and controls['periods'][1]['pressed']=='false',controls
            assert controls['periods'][0]['background']!=controls['periods'][1]['background'],controls
            assert controls['useless']==0 and '未检出更高' not in controls['card'],controls
            evaluate("document.querySelector('.trial-index-toolbar [data-period=\"5m\"]').click()")
            assert evaluate("document.querySelector('.trial-index-toolbar [data-period=\"5m\"]').getAttribute('aria-pressed')==='true' && document.querySelector('.trial-index-toolbar [data-period=\"1d\"]').getAttribute('aria-pressed')==='false'")
            evaluate("document.querySelector('.trial-index-toolbar [data-period=\"1d\"]').click()")
            (report/'controls.json').write_text(json.dumps(dict(ok=True,**controls),ensure_ascii=False,indent=2),encoding='utf-8')
        if '--original-layout' in sys.argv:
            baseline_expression="""(() => {
              const first=[...document.querySelectorAll('main section.panel')].find(n=>getComputedStyle(n).display!=='none');
              const style=getComputedStyle(document.querySelector('.page-heading h1'));
              return {first_title:first.querySelector('.section-title').textContent.trim(),top:first.getBoundingClientRect().top,
                      overview_in_main:Boolean(document.querySelector('main #trial-overview')),
                      heading_font:style.fontSize,heading_family:style.fontFamily,heading_weight:style.fontWeight,
                      body_family:getComputedStyle(document.body).fontFamily,topbar_height:document.querySelector('.topbar').getBoundingClientRect().height};
            })()"""
            actual=evaluate(baseline_expression)
            evaluate("document.querySelector('link[href=\"/trial-refinements.css\"]').disabled=true")
            original=evaluate(baseline_expression)
            evaluate("document.querySelector('link[href=\"/trial-refinements.css\"]').disabled=false")
            assert not actual['overview_in_main'] and actual['first_title']=='统一行情与结构图',actual
            assert actual['top']<200 and actual['topbar_height']==58,actual
            assert evaluate("(() => {const nav=document.querySelector('.main-nav');return nav.scrollWidth<=nav.clientWidth+1;})()"),'navigation entries are clipped'
            for key in ('heading_font','heading_family','heading_weight','body_family','topbar_height'):
                assert actual[key]==original[key],(key,actual,original)
            (report/'original_layout.json').write_text(json.dumps(dict(ok=True,viewport=[1224,782],actual=actual,original=original),ensure_ascii=False,indent=2),encoding='utf-8')
            time.sleep(.3)
        if '--compact-check' in sys.argv:
            dimensions="""(() => {
              const selectors=['body','.brand span','.main-nav button','.page-heading h1','.section-title','.trial-stat','.trial-stat b','.trial-controls','.outline-btn'];
              return Object.fromEntries(selectors.map(selector=>{const style=getComputedStyle(document.querySelector(selector));
                return [selector,Object.fromEntries(['fontSize','paddingTop','paddingRight','paddingBottom','paddingLeft','minHeight'].map(key=>[key,style[key]]))];}));
            })()"""
            actual=evaluate(dimensions)
            evaluate("document.querySelector('link[href=\"/trial-refinements.css\"]').disabled=true")
            original=evaluate(dimensions)
            evaluate("document.querySelector('link[href=\"/trial-refinements.css\"]').disabled=false")
            assert actual==original,dict(actual=actual,original=original)
            (report/'compact_dimensions.json').write_text(json.dumps(dict(ok=True,actual=actual,original=original),indent=2),encoding='utf-8')
            time.sleep(.3)
        (report/'actual_overview.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
        if '--original-layout' in sys.argv:
            evaluate("document.querySelector('#trial-overview-open').click()")
            assert evaluate("document.querySelector('#trial-overview').open && document.querySelector('#trial-selection').getAttribute('role')==='switch'")
            (report/'actual_settings.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
            evaluate("document.querySelector('#trial-overview').close()")
        evaluate("window.openStargazerChart('000026')")
        while not evaluate("Boolean(document.querySelector('#structure-chart svg'))"):
            if time.monotonic()>deadline:raise RuntimeError('chart not ready')
            time.sleep(.3)
        evaluate("document.querySelector('#structure-chart [data-period=\"5m\"]').click();document.querySelector('#structure-chart [data-overlay=ma250]').click()")
        time.sleep(.5)
        diagnostic=evaluate("JSON.stringify([...document.querySelectorAll('#structure-chart [data-candle]')].map(n=>Object.fromEntries(['data-candle','x','y','width','height','fill'].map(a=>[a,n.getAttribute(a)]))))")
        (report/'screenshot_candles.json').write_text(diagnostic,encoding='utf-8')
        (report/'actual_chart.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
        if '--original-layout' in sys.argv:
            golden=[]
            for code in ('002708','301348','002639','600732','601098','605258',*(['300118','001330'] if '--runtime-fixes' in sys.argv else [])):
                evaluate(f"window.openStargazerChart('{code}')")
                limit=time.monotonic()+30
                while not evaluate("Boolean(document.querySelector('#structure-chart svg') && document.querySelector('#structure-chart [data-golden-status]'))"):
                    if time.monotonic()>limit:raise RuntimeError('watch chart not ready: '+code)
                    time.sleep(.3)
                for period in ('1d','5m'):
                    evaluate(f"document.querySelector('#structure-chart [data-period=\"{period}\"]').click()")
                    fact=evaluate("(() => ({status:document.querySelector('#structure-chart [data-golden-status]').dataset.goldenStatus,text:document.querySelector('#structure-chart [data-golden-status]').textContent,lines:[...document.querySelectorAll('#structure-chart svg rect')].filter(n=>n.getAttribute('stroke')==='#e4a042').length}))()")
                    assert fact['status']=='CONFIRMED' and fact['lines']>0,(code,period,fact)
                    golden.append(dict(code=code,period=period,**fact))
                if code=='002708':
                    evaluate("document.querySelector('#structure-chart [data-period=\"1d\"]').click()")
                    (report/'actual_002708.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
                if code=='300118':
                    evaluate("document.querySelector('#structure-chart [data-period=\"1d\"]').click()")
                    (report/'actual_300118.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
            (report/'golden_display.json').write_text(json.dumps(dict(ok=True,checks=golden),ensure_ascii=False,indent=2),encoding='utf-8')
            evaluate("window.openStargazerChart('002275')")
            limit=time.monotonic()+30
            while not evaluate("Boolean(document.querySelector('#structure-chart [data-center-status]'))"):
                if time.monotonic()>limit:raise RuntimeError('002275 chart not ready')
                time.sleep(.3)
            evaluate("document.querySelector('#structure-chart [data-period=\"5m\"]').click()")
            text=evaluate("document.querySelector('#structure-chart [data-center-status]').textContent")
            (report/'center_boundary.json').write_text(json.dumps(dict(code='002275',period='5m',resolved=False,text=text),ensure_ascii=False),encoding='utf-8')
            (report/'actual_002275.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
        if '--compact-check' in sys.argv:
            evaluate("window.openStargazerChart('002275')")
            limit=time.monotonic()+30
            while not evaluate("Boolean(document.querySelector('#structure-chart svg') && document.querySelector('#structure-chart [data-center-status]'))"):
                if time.monotonic()>limit:raise RuntimeError('002275 chart not ready')
                time.sleep(.3)
            for period in ('1d','5m'):
                evaluate(f"document.querySelector('#structure-chart [data-period=\"{period}\"]').click()")
                text=evaluate("document.querySelector('#structure-chart [data-center-status]').textContent")
                assert '程序尚未确认中枢' in text and '不等于认定该股不存在中枢' in text,text
                if period=='5m':assert '线段12条' in text and '最多2条' in text and '反向端点顺序待确认' in text,text
            time.sleep(.3)
            (report/'actual_002275.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
            (report/'center_display.json').write_text(json.dumps(dict(ok=True,code='002275',period='5m',text=text),ensure_ascii=False),encoding='utf-8')
        evaluate("document.querySelector('#structure-chart').close()")
        if '--runtime-fixes' in sys.argv:
            evaluate("[...document.querySelectorAll('.main-nav button')].find(b=>b.textContent.replace(/\\s/g,'')==='持仓').click()")
            limit=time.monotonic()+20
            while not evaluate("Boolean(document.querySelector('[data-structure-chart=\"300118\"]'))"):
                if time.monotonic()>limit:raise RuntimeError('holding stock link not ready')
                time.sleep(.2)
            evaluate("document.querySelector('[data-structure-chart=\"300118\"]').click()")
            limit=time.monotonic()+30
            while not evaluate("document.querySelector('#structure-chart [data-golden-status]')?.dataset.goldenStatus==='CONFIRMED'"):
                if time.monotonic()>limit:raise RuntimeError('holding chart golden map not visible')
                time.sleep(.2)
            assert evaluate("document.querySelector('#structure-chart').open && document.querySelector('#structure-chart strong').textContent.startsWith('300118')")
            (report/'holding_entry.json').write_text(json.dumps(dict(ok=True,code='300118',opened_from_holding=True,golden_visible=True)),encoding='utf-8')
            evaluate("document.querySelector('#structure-chart').close()")
        def loaders():
            found={}
            def walk(node):
                frame=node['frame']
                for kind in ('strategy','review'):
                    if frame['url'].endswith('/trial-module/'+kind):found[kind]=frame['loaderId']
                for child in node.get('childFrames',[]):walk(child)
            walk(command('Page.getFrameTree')['frameTree'])
            return found
        def workspace(kind):
            if kind=='strategy':evaluate("document.querySelector('[data-trial-page=strategy]').click()")
            else:
                evaluate("[...document.querySelectorAll('.main-nav button')].find(b=>b.textContent.replace(/\\s/g,'')==='复盘研究').click()")
                evaluate("document.querySelector('[data-review-mode=review]').click()")
            limit=time.monotonic()+20
            while kind not in loaders():
                if time.monotonic()>limit:raise RuntimeError('workspace not ready: '+kind)
                time.sleep(.3)
            time.sleep(.5)
            assert evaluate("(() => {const box=document.querySelector('#trial-module-frame').getBoundingClientRect();return box.top>=0&&box.top<innerHeight/2;})()"),'workspace is outside the viewport'
            return loaders()[kind]
        strategy=workspace('strategy');review=workspace('review')
        assert workspace('strategy')==strategy,'strategy frame reloaded after navigation'
        assert workspace('review')==review,'research frame reloaded after navigation'
        hook=command('Runtime.evaluate',dict(expression="fetch([...document.scripts].find(s=>s.src.includes('/assets/index-')).src).then(r=>r.text()).then(t=>(t.match(/trial-chat-complete/g)||[]).length)",awaitPromise=True,returnByValue=True))['result']['value']
        assert hook>=2,'assistant completion refresh hook missing'
        (report/'workspaces.json').write_text(json.dumps(dict(ok=True,strategy_preserved=True,research_preserved=True,assistant_completion_hook=True)),encoding='utf-8')
        command('Browser.close')
    print('Captured actual overview and 5-minute MA250 UI')
finally:
    if browser and browser.poll() is None:browser.terminate();browser.wait(timeout=15)
    desktop.close()
