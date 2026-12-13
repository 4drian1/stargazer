"""Probe actual layer switches and page isolation in a closed-monitor candidate."""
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

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve();report.mkdir(parents=True,exist_ok=True)
spec=importlib.util.spec_from_file_location('probe_launcher',Path(__file__).with_name('desktop_trial_launcher.py'))
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
launcher.WORK=runtime.parent;launcher.TEMP=runtime.parent/'tmp'
desktop=launcher.Desktop();desktop.runtime=runtime;browser=None
try:
    url=desktop.start_service('classic',self_test=True)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    browser=subprocess.Popen([r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe','--headless',
        '--disable-gpu','--no-first-run','--disable-background-networking','--window-size=1400,950',
        f'--remote-debugging-port={port}','--user-data-dir='+str(runtime.parent/'tmp/layer_probe'),url],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    end=time.monotonic()+45
    while True:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list',timeout=2) as r:page=next(x for x in json.load(r) if x['type']=='page' and x['url'].startswith(url))
            break
        except (OSError,StopIteration):
            if time.monotonic()>end:raise
            time.sleep(.2)
    with connect(page['webSocketDebuggerUrl']) as ws:
        seq=0
        def command(method,params=None):
            global seq
            seq+=1;ws.send(json.dumps(dict(id=seq,method=method,params=params or {})))
            while True:
                r=json.loads(ws.recv(timeout=45))
                if r.get('id')==seq:
                    if 'error' in r:raise RuntimeError(r['error'])
                    return r['result']
        def js(code):
            r=command('Runtime.evaluate',dict(expression=code,returnByValue=True,awaitPromise=True))
            if 'exceptionDetails' in r:raise RuntimeError(r['exceptionDetails'])
            return r['result'].get('value')
        def wait(code):
            end=time.monotonic()+40
            while not js(code):
                if time.monotonic()>end:raise RuntimeError(code)
                time.sleep(.2)
        def state():return js("""(()=>({inline:document.querySelector('#structure-chart').classList.contains('structure-inline'),pressed:Object.fromEntries([...document.querySelectorAll('#structure-chart [data-overlay]')].map(b=>[b.dataset.overlay,b.getAttribute('aria-pressed')])),menu:Object.fromEntries([...document.querySelectorAll('[data-layer-choice]')].map(b=>[b.dataset.layerChoice,b.getAttribute('aria-pressed')])),gold:document.querySelectorAll('#structure-chart svg [data-auto-layer=golden]').length,center:document.querySelectorAll('#structure-chart svg [data-auto-layer=center]').length,status:document.querySelector('#structure-chart [role=status]').textContent}))()""")
        wait("Boolean(document.querySelector('.structure-inline svg [data-candle]'))")
        # The current five-minute viewport may contain no confirmed center.
        # Daily mode has an actual frozen five-minute reference for this fixture.
        js("document.querySelector('.trial-index-toolbar [data-period=\"1d\"]').click()")
        results={'initial':state()}
        js("for(const key of ['golden','center']){const b=document.querySelector('[data-layer-choice='+key+']');if(b.getAttribute('aria-pressed')==='true')b.click();}")
        results['menu_off']=state()
        js("document.querySelector('.trial-detail-open').click()")
        wait("document.querySelector('#structure-chart').open && !document.querySelector('#structure-chart').classList.contains('structure-inline') && !!document.querySelector('#structure-chart svg')")
        results['detail_initial']=state()
        assert all(results['detail_initial']['pressed'][k]=='false' for k in ('golden','center'))
        js("for(const k of ['golden','center'])document.querySelector('#structure-chart [data-overlay='+k+']').click()")
        js("document.querySelector('#structure-chart').close()")
        wait("Boolean(document.querySelector('.structure-inline svg [data-candle]'))")
        results['shared_on']=state()
        assert all(results['shared_on']['menu'][k]=='true' for k in ('golden','center')),results['shared_on']
        assert results['shared_on']['gold']>0 and results['shared_on']['center']>0,results['shared_on']
        js("document.querySelector('.trial-detail-open').click()")
        wait("document.querySelector('#structure-chart').open && !document.querySelector('#structure-chart').classList.contains('structure-inline') && !!document.querySelector('#structure-chart svg [data-candle]')")
        js("for(const key of ['golden','center']){const b=document.querySelector('#structure-chart [data-overlay='+key+']');if(b.getAttribute('aria-pressed')==='true')b.click();}")
        results['detail_off']=state()
        js("document.querySelector('#structure-chart').close()")
        wait("Boolean(document.querySelector('.structure-inline svg'))")
        results['returned']=state()
        time.sleep(16);results['after_refresh']=state()
        js("document.querySelector('.trial-detail-open').click()")
        wait("document.querySelector('#structure-chart').open && !document.querySelector('#structure-chart').classList.contains('structure-inline') && !!document.querySelector('#structure-chart svg')")
        results['detail_reopen']=state()
        js("document.querySelector('#structure-chart').close()")
        wait("Boolean(document.querySelector('.structure-inline svg'))")
        command('Page.reload',dict(ignoreCache=True))
        wait("Boolean(document.querySelector('.structure-inline svg'))")
        results['after_page_reload']=state()
        js("document.querySelector('.trial-index-tabs select').value='SZSE';document.querySelector('.trial-index-tabs select').dispatchEvent(new Event('change'))")
        wait("Boolean(document.querySelector('[data-structure][data-index=SZSE]')) && document.querySelector('#structure-chart [role=status]').textContent.startsWith('SZSE')")
        results['index_summary_synced']=True
        js("document.querySelector('.trial-index-tabs select').value='SSE';document.querySelector('.trial-index-tabs select').dispatchEvent(new Event('change'))")
        wait("Boolean(document.querySelector('[data-structure][data-index=SSE]')) && document.querySelector('#structure-chart [role=status]').textContent.startsWith('SSE')")
        results['index_returned']=state()
        (report/'switch_probe.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
        (report/'switch_probe.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
        for step in ('menu_off','detail_off','returned','after_refresh','detail_reopen','after_page_reload','index_returned'):
            assert results[step]['gold']==0 and results[step]['center']==0,(step,results)
        print('Layer switches remain off through close, reopen and refresh')
        browser.terminate();browser.wait(timeout=10);browser=None;desktop.close()
        desktop=launcher.Desktop();desktop.runtime=runtime
        restarted=desktop.start_service('classic',self_test=True)
        with urllib.request.urlopen(restarted+'/api/trial/chart-views') as r:saved=dict(json.load(r)['views'])
        assert saved['总览行情:SSE']['toggles']==[]
        (report/'switch_restart.json').write_text(json.dumps(dict(ok=True,server_preferences_survive_restart=True,new_origin=True)),encoding='utf8')
finally:
    if browser:browser.terminate()
    desktop.close()
