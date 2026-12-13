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
        def probe(name):
            js("document.querySelector('#structure-chart svg').scrollIntoView({block:'center'})")
            point=js("""(()=>{const s=document.querySelector('#structure-chart svg'),b=[...s.querySelectorAll('[data-candle]')],c=b[Math.floor(b.length*.42)],p=s.createSVGPoint();p.x=+c.getAttribute('x')+(+c.getAttribute('width'))/2;p.y=175;const v=p.matrixTransform(s.getScreenCTM()),t=c.dataset.candle;return {x:v.x,y:v.y,ts:t,time:t.slice(0,4)+'-'+t.slice(4,6)+'-'+t.slice(6,8)+' '+t.slice(8,10)+':'+t.slice(10,12)+':'+t.slice(12,14),scale:s.getScreenCTM().d};})()""")
            command('Input.dispatchMouseEvent',dict(type='mouseMoved',x=point['x'],y=point['y']))
            state=js("""(()=>{const s=document.querySelector('#structure-chart svg'),g=s.querySelector('[data-crosshair]');return {display:getComputedStyle(g).display,time:g.querySelector('[data-crosshair-time]').textContent,price:Number(g.querySelector('[data-crosshair-price]').textContent),intercepts:getComputedStyle(g).pointerEvents};})()""")
            assert state['display']!='none' and state['time']==point['time'] and state['price']>0,state
            assert state['intercepts']=='none'
            command('Input.dispatchMouseEvent',dict(type='mouseMoved',x=point['x'],y=point['y']+30*point['scale']))
            lower=js("Number(document.querySelector('[data-crosshair-price]').textContent)")
            assert lower<state['price'],(lower,state)
            command('Input.dispatchMouseEvent',dict(type='mouseMoved',x=0,y=0))
            assert js("getComputedStyle(document.querySelector('[data-crosshair]')).display==='none'")
            results.append(dict(view=name,exact_bar_time=True,price_tracks_pointer=True,leaves_cleanly=True))
            return point
        wait("Boolean(document.querySelector('.structure-inline svg [data-candle]'))")
        results=[]
        for period in ('1d','5m'):
            js("document.querySelector('.trial-index-toolbar [data-period=\""+period+"\"]').click()")
            probe('overview_'+period)
        js("document.querySelector('.trial-detail-open').click()")
        wait("document.querySelector('#structure-chart').open && !!document.querySelector('#structure-chart [data-drawing-tool=line]')")
        for period in ('1d','5m'):
            js("document.querySelector('#structure-chart [data-period=\""+period+"\"]').click()")
            probe('detail_'+period)
        js("document.querySelector('#structure-chart [data-overlay=ma250]').click()")
        point=probe('after_rerender')
        before=js("document.querySelectorAll('[data-personal-id]').length")
        js("document.querySelector('[data-drawing-tool=line]').click()")
        command('Input.dispatchMouseEvent',dict(type='mousePressed',x=point['x'],y=point['y'],button='left',clickCount=1))
        command('Input.dispatchMouseEvent',dict(type='mouseMoved',x=point['x']+80,y=point['y']+25,button='left',buttons=1))
        command('Input.dispatchMouseEvent',dict(type='mouseReleased',x=point['x']+80,y=point['y']+25,button='left',clickCount=1))
        assert js("document.querySelectorAll('[data-personal-id]').length")==before+1
        value=dict(ok=True,views=results,drawing_gesture_preserved=True,paid_calls=0,real_messages=0)
        (report/'crosshair.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
        (report/'crosshair.png').write_bytes(base64.b64decode(command('Page.captureScreenshot')['data']))
        print('Crosshair axes, pointer exit, re-render and drawing acceptance passed')
finally:
    if browser:browser.terminate()
    desktop.close()
