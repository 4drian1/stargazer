"""Single executable boundary for the two isolated Stargazer trial views."""
import ctypes
import hashlib
from html import escape
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event, Lock
import time
import traceback
import urllib.request
import uuid
import zipfile


PROJECT = Path('D:/stargazer')
PRODUCTION = PROJECT / 'stargazer_desktop/dist'
CANDIDATE = PROJECT / 'stagazer_r/full_release'
WORK = Path(sys.executable).resolve().parent / 'StargazerFullTest_data'
BUNDLE = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
TEMP = WORK / 'tmp'
STARTUP_TIMEOUT = 150


def startup_page(message, detail=''):
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <title>Stargazer 完整版</title>
    <style>body{{background:#111315;color:#eee;font:16px system-ui,sans-serif;
    margin:0;min-height:100vh;display:grid;place-items:center}}main{{max-width:75vw}}
    h1{{color:#f4a338;margin:0}}p{{white-space:pre-wrap;overflow-wrap:anywhere}}</style>
    <main><h1>Stargazer 完整版</h1><p role="status">{escape(message)}</p>
    <p>{escape(detail)}</p></main></html>"""


def first_copy(source, target):
    if source.is_file() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def seed_plan(classic):
    source = PRODUCTION / 'data/assistant'
    target = classic / 'data/assistant'
    if not source.is_dir() or any(target.glob('confirmed_*.json')):
        return
    recent = max(source.glob('confirmed_*.json'), key=lambda item: item.stat().st_mtime,
                 default=None)
    if recent:
        first_copy(recent, target / recent.name)
        identity = recent.stem.removeprefix('confirmed_')
        first_copy(source / f'plan_{identity}.json', target / f'plan_{identity}.json')


def configured_tdx():
    pointer = PRODUCTION / 'data/tdx_root.txt'
    if pointer.is_file():
        text = pointer.read_text(encoding='utf-8-sig').strip()
        if text and Path(text).is_dir():
            return Path(text)
    source = CANDIDATE / 'data/source_config.json'
    if source.is_file():
        config = json.loads(source.read_bytes())
        text = config.get('tdx_path')
        if text and Path(text).is_dir():
            return Path(text)
    return ''


def prior_trial_runtime():
    roots = [p for p in (PROJECT/'output').glob('stargazer_full_trial*/StargazerFullTest_data')
             if p.resolve()!=WORK.resolve() and (p/'runtime_identity.json').is_file()]
    if roots:
        old = max(roots,key=lambda p:(p/'runtime_identity.json').stat().st_mtime)
    else:
        old = PROJECT/'output/stargazer_full_trial/StargazerFullTest_data'
    import re
    for pointer in sorted(old.glob('runtime-*.txt'), key=lambda p:p.stat().st_mtime, reverse=True):
        name = pointer.read_text(encoding='utf-8').strip()
        if re.fullmatch(r'[a-f0-9]{16}', name):
            runtime = (old/name).resolve()
            if runtime.is_relative_to(old.resolve()) and (runtime/'.complete').is_file():
                return runtime
    return None


def prepare():
    payload = BUNDLE / 'desktop_trial_payload.zip'
    with payload.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256')
    build = digest.hexdigest()[:16]
    pointer = WORK / f'runtime-{build}.txt'
    runtime = WORK / build
    if pointer.is_file():
        import re
        name = pointer.read_text(encoding='utf-8').strip()
        if re.fullmatch(r'[a-f0-9]{16}', name):
            runtime = WORK / name
    elif not (runtime / '.complete').is_file():
        for receipt in WORK.glob('*/.complete'):
            old = receipt.parent / 'desktop_trial_services.py'
            if old.is_file():
                legacy = digest.copy()
                legacy.update(old.read_bytes())
                if receipt.parent.name == legacy.hexdigest()[:16]:
                    runtime = receipt.parent
                    break
    ready = runtime / '.complete'
    if not ready.is_file():
        with zipfile.ZipFile(payload) as archive:
            archive.extractall(runtime)
        ready.touch()
    pointer.write_text(runtime.name, encoding='utf-8')
    for name, relative in (
        ('desktop_trial_services.py', 'desktop_trial_services.py'),
        ('desktop_trial_nav.js', 'desktop_trial_nav.js'),
        ('webapp.py', 'stagazer_r/full_edition/full/webapp.py'),
        ('trial_rules_lib/rules.py', 'stagazer_r/full_edition/rules_lab/rules.py'),
        ('trial_rules_ui/index.html', 'stagazer_r/full_edition/full/static/index.html'),
        *((f'trial_full/{name}', f'stagazer_r/full_edition/full/{name}')
          for name in ('unified_live.py', 'board_monitor.py', 'strong_touch.py', 'tarot_shadow.py')),
        ('_stockdb.py', '_stockdb.py'),
    ):
        shutil.copyfile(BUNDLE / name, runtime / relative)
    package = runtime / '_python/Lib/site-packages/msgpack'
    if not (package / '__init__.py').is_file():
        shutil.copytree(BUNDLE / 'trial_msgpack', package, dirs_exist_ok=True)
    (runtime / '_dev_venv/pyvenv.cfg').write_text(
        f'home = {runtime / "_python"}\ninclude-system-site-packages = true\n', encoding='utf-8')
    full = runtime / 'stagazer_r/full_edition'
    classic = runtime / 'stargazer_desktop/dist'
    previous = prior_trial_runtime()
    previous_full = previous/'stagazer_r/full_edition' if previous else CANDIDATE
    previous_classic = previous/'stargazer_desktop/dist' if previous else PRODUCTION
    for file in (previous_full/'run/state/rules').rglob('*.json'):
        first_copy(file, full/'run/state/rules'/file.relative_to(previous_full/'run/state/rules'))
    for file in (previous_full/'run/state/live_selection').glob('*.json'):
        first_copy(file, full/'run/state/live_selection'/file.name)
    for name in ('source_config.json', 'model_switch.json'):
        first_copy(previous_full/'data'/name, full/'data'/name)
    tdx = configured_tdx()
    (full / 'data').mkdir(exist_ok=True)
    (classic / 'data').mkdir(parents=True, exist_ok=True)
    source_config = full / 'data/source_config.json'
    config = json.loads(source_config.read_bytes()) if source_config.exists() else {}
    config.setdefault('source', 'tdx')
    config.setdefault('tdx_path', str(tdx))
    config.setdefault('stockdb_base', 'http://127.0.0.1:7899')
    source_config.write_text(json.dumps(config), encoding='utf-8')
    pointer = classic / 'data/tdx_root.txt'
    if not pointer.exists():
        pointer.write_text(str(tdx), encoding='utf-8')
    cfg = classic / 'config.yaml'
    new_config = not cfg.exists()
    if not cfg.exists():
        shutil.copyfile(runtime / 'stargazer_desktop/config.example.yaml', cfg)
        with cfg.open('a', encoding='utf-8') as stream:
            stream.write('\npentacles_demo:\n  daily_dir: ' +
                         json.dumps(str(classic / 'data/postclose_risk/tdx_daily_v2')) + '\n')
    # Authorized settings and receipts are independent copies, never writable links.
    migrated = subprocess.run([str(runtime/'_python/python.exe'),'-I','-B',
        str(full/'full/trial_migration.py'),str(runtime),str(previous) if previous else '',
        str(PRODUCTION),'1' if new_config else '0'],capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW)
    if migrated.returncode:
        raise RuntimeError('本机配置继承失败；旧配置保留，未启动通知')
    first_copy(previous_full / 'data/strong_watch.json', full / 'data/strong_watch.json')
    push_config = full / 'data/push_config.json'
    if not push_config.exists():
        push_config.write_text(json.dumps(dict(channel='none')), encoding='utf-8')
    board_source = previous_full / 'data/board_watch.json'
    board_target = full / 'data/board_watch.json'
    if board_source.is_file() and not board_target.exists():
        board = json.loads(board_source.read_bytes())
        board_target.write_text(json.dumps(board,ensure_ascii=False), encoding='utf-8')
    first_copy(previous_classic / 'data/local_records/trade_plan.json', classic / 'data/trade_plan.json')
    for name in ('watchlist.json', 'trade_plan.json', 'trades.db', 'board_list.json',
                 'user_watch_sectors.json', 'pentacles_demo/snapshot.json',
                 'pentacles_demo/assistant_plan.json'):
        first_copy(previous_classic / 'data' / name, classic / 'data' / name)
    seed_plan(classic)
    source = PRODUCTION / 'data/postclose_risk/board_identities'
    for file in source.rglob('*.json'):
        first_copy(file, classic / 'data/postclose_risk/board_identities' / file.relative_to(source))
    manifest = runtime/'payload_manifest.json'
    identity = dict(exe=str(Path(sys.executable).resolve()), payload_sha256=digest.hexdigest(),
                    runtime=str(runtime), classic_frontend=str(runtime/'stargazer_desktop/web/index.html'),
                    structure_ui='STRUCTURE_UI_20261211_V35',
                    seed_runtime=str(previous) if previous else None,
                    manifest_version=json.loads(manifest.read_bytes()).get('version') if manifest.exists() else None)
    (WORK/'runtime_identity.json').write_text(json.dumps(identity, ensure_ascii=False, indent=2), encoding='utf-8')
    return runtime


class Desktop:
    def __init__(self):
        self.children = {}
        self.window = None
        self.runtime = None
        self.closing = Event()
        self.process_lock = Lock()

    def start_service(self, mode, self_test=False):
        child = self.children.get(mode)
        if child and child[0].poll() is None and child[1]:
            return child[1]
        ready = TEMP / f'{mode}-{uuid.uuid4().hex}.json'
        log = WORK / f'{mode}.log'
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(('STARGAZER_', 'RULES_LAB_', 'PYTHON', '_PYI_'))
               and k not in ('DEEPSEEK_API_KEY', 'I34_INFER_DIR')}
        env.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1',
                   TEMP=str(TEMP), TMP=str(TEMP),
                   STARGAZER_TRIAL_REFERENCE_DATA=str(PRODUCTION / 'data'))
        env['STARGAZER_TRIAL_EXE'] = str(Path(sys.executable).resolve())
        env['STARGAZER_TRIAL_PAYLOAD'] = self.runtime.name
        env['STARGAZER_TRIAL_SHARED_STATE'] = str(WORK/'acceptance_notification_state' if self_test else PROJECT/'output/StargazerNotificationState')
        env['STARGAZER_TRIAL_PRODUCTION_CONFIG'] = str(PRODUCTION/'config.yaml')
        if mode == 'classic':
            env['STARGAZER_TRIAL_RULES_URL'] = self.start_service('rules', self_test=self_test)
        flags = ['--self-test'] if self_test else []
        with self.process_lock:
            if self.closing.is_set():
                return None
            with log.open('ab') as output:
                output.write(f'\n[{time.strftime("%Y-%m-%d %H:%M:%S")}] Starting {mode}\n'.encode())
                output.flush()
                process = subprocess.Popen([
                    str(self.runtime / '_python/python.exe'), '-B',
                    str(self.runtime / 'desktop_trial_services.py'), mode, str(ready), *flags,
                ], cwd=self.runtime, env=env, stdin=subprocess.DEVNULL,
                    stdout=output, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.children[mode] = process, None
        deadline = time.monotonic() + STARTUP_TIMEOUT
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while not self.closing.is_set():
            exit_code = process.poll()
            if exit_code is not None:
                raise RuntimeError(f'{mode} 后端提前退出（退出码 {exit_code}），详情见 {log}')
            if ready.is_file():
                data = json.loads(ready.read_bytes())
                if data.get('pid') == process.pid and data.get('mode') == mode:
                    url = f'http://127.0.0.1:{int(data["port"])}'
                    try:
                        with opener.open(url, timeout=2) as response:
                            if response.status == 200:
                                self.children[mode] = process, url
                                return url
                    except OSError:
                        pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f'{mode} 后端在 {STARTUP_TIMEOUT} 秒内未就绪，详情见 {log}')
            self.closing.wait(min(.25, remaining))
        return None

    def close(self):
        with self.process_lock:
            self.closing.set()
            children = tuple(self.children.values())
        for process, _ in children:
            if process.poll() is None:
                subprocess.run(['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                if process.poll() is None:
                    process.terminate()

    def open_window(self, receipt=None):
        try:
            url = self.start_service('classic', self_test=bool(receipt))
            if url is None or self.closing.is_set():
                return
            self.window.load_url(url)
        except Exception as exc:
            error = traceback.format_exc()
            (WORK / 'startup_error.log').write_text(error, encoding='utf-8')
            if self.closing.is_set():
                return
            if receipt:
                Path(receipt).write_text(json.dumps(dict(ok=False, error=error)), encoding='utf-8')
                self.window.destroy()
            else:
                self.window.load_html(startup_page('启动失败', str(exc)))
                self.close()
            return
        if receipt:
            verify_window(self, receipt)

    def self_test(self, receipt):
        result = {}
        checks = {
            'rules': ('/trial-module/strategy', '/trial-module/review', '/trial-module/data',
                      '/trial-module/push', '/api/state', '/api/rules', '/trial-structure.js',
                      '/api/structure/snapshot?code=603703&cutoff=20261019104000'),
            'classic': ('/', '/api/build_info', '/api/pentacles/state', '/api/assistant/state',
                        '/api/risk/outlook/latest', '/api/info_feed', '/i34', '/api/state',
                        '/api/market_data/state', '/api/strong-pool/state', '/api/trial/overview',
                        '/api/structure/snapshot?code=SSE'),
        }
        for mode, routes in checks.items():
            url = self.start_service(mode, self_test=True)
            result[mode] = {}
            for path in routes:
                with urllib.request.urlopen(url + path, timeout=90) as response:
                    if path == '/':
                        assert b'/trial-modules.js' in response.read()
                    elif 'code=603703&cutoff=20261019104000' in path:
                        snapshot = json.load(response)['snapshot']
                        mark = next(m for m in snapshot['structure']['fractals'] if m['extreme_at']==20261019103500)
                        assert mark['known_at']==20261019104000 and abs(mark['price']-9.11)<1e-6
                        reference = snapshot['map']['daily']['structural_reference']
                        assert abs(reference['low']-8.92)<1e-6 and reference['known_at']==20261013100000
                    result[mode][path] = response.status
        check = '''import importlib,json,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(root/'stagazer_r/full_edition'),str(root/'stargazer_desktop'),str(root/'stargazer_ml/v5_hybrid/risk_r0_v1'),str(root/'stargazer_ml/v5_hybrid/green_common_profile')]
names=['numpy','scipy','sklearn','joblib','pyarrow','msgpack','mcp','dingtalk_stream','full.structure_facts','full.structure_explainer']
files={name:str(Path(importlib.import_module(name).__file__).resolve()) for name in names}
impact=root/'c3/corvus/impact_v1_1'
sys.path.insert(0,str(impact/'i34_demo'))
infer=importlib.import_module('i34_infer')
infer.configure(impact_dir=impact,artifacts_dir=impact/'i34_demo')
assert infer.SCALER.n_features_in_==112
files['i34_infer']=str(Path(infer.__file__).resolve())
assert all(Path(file).is_relative_to(root) for file in files.values()),files
assert all(not p or Path(p).resolve().is_relative_to(root) for p in sys.path),sys.path
print(json.dumps(dict(executable=sys.executable,version=sys.version,modules=files,path=sys.path)))
'''
        env = {k:v for k,v in os.environ.items() if not k.startswith(('PYTHON', '_PYI_'))}
        env.update(PYTHONUTF8='1', TEMP=str(TEMP), TMP=str(TEMP))
        checked = subprocess.run([str(self.runtime/'_python/python.exe'), '-I', '-B', '-c', check, str(self.runtime)],
            cwd=WORK, env=env, capture_output=True, text=True, encoding='utf-8', timeout=90,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if checked.returncode:
            raise RuntimeError('依赖隔离验证失败：'+checked.stderr[-2000:])
        result['isolation'] = json.loads(checked.stdout.strip().splitlines()[-1])
        result['identity'] = json.loads((WORK/'runtime_identity.json').read_bytes())
        Path(receipt).write_text(json.dumps(result, indent=2), encoding='utf-8')


def capture_window(window, path):
    """Export the actual WebView chart SVG to PNG, including in a hidden test window."""
    import base64
    completed, values = Event(), []
    def receive(value):
        values.append(value)
        completed.set()
    window.evaluate_js("""new Promise(resolve=>{
      const svg=document.querySelector('#structure-chart svg');
      if(!svg){resolve('MISSING_SVG');return;}
      const image=new Image(),canvas=document.createElement('canvas');
      canvas.width=1100;canvas.height=390;
      const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'}));
      image.onload=()=>{const ctx=canvas.getContext('2d');ctx.fillStyle='#111315';ctx.fillRect(0,0,1100,390);
        ctx.drawImage(image,0,0,1100,390);URL.revokeObjectURL(url);resolve(canvas.toDataURL('image/png'));};
      image.onerror=()=>resolve('SVG_EXPORT_FAILED');image.src=url;
    })""", callback=receive)
    if not completed.wait(15) or not values or not str(values[0]).startswith('data:image/png;base64,'):
        raise RuntimeError('实际图表PNG导出失败')
    path.write_bytes(base64.b64decode(values[0].split(',',1)[1]))


def verify_window(desktop, receipt):
    window = desktop.window
    result = []
    chart_checks = []
    try:
        window.resize(960, 690)
        for label, match in (
            ('交易计划', '交易计划'), ('持仓', '持仓'), ('观察名单', '观察名单'),
            ('Stargazer助手', '助手'), ('策略规则', '/trial-module/strategy'),
            ('复盘研究', '复盘研究'), ('Corvus信息', 'Corvus'), ('总览', '总览'),
        ):
            click = f"[...document.querySelectorAll('.main-nav button')].find(b=>b.textContent.replace(/\\s/g,'')==={json.dumps(label)})?.click()"
            for _ in range(80):
                window.evaluate_js(click)
                read = """(() => {
                    const main=document.querySelector('main.main-content');
                    if(main?.hidden)return document.querySelector('#trial-module-frame')?.src;
                    return main?.innerText;
                })()"""
                content = window.evaluate_js(read) or ''
                if (match == 'strong' and '强势' in content) or (match != 'strong' and match in content):
                    break
                time.sleep(.25)
            else:
                navigation = window.evaluate_js("[...document.querySelectorAll('.main-nav button')].map(b=>b.textContent)")
                raise RuntimeError(f'页面未就绪：{label}；导航{navigation}；页面{content[:600]}')
            dimensions = window.evaluate_js("""(() => ({
              width: document.documentElement.clientWidth,
              scroll: document.documentElement.scrollWidth,
              nowrap: [...document.querySelectorAll('.main-nav button')]
                       .every(button => getComputedStyle(button).whiteSpace === 'nowrap')
            }))()""")
            if dimensions['scroll'] > dimensions['width'] + 1 or not dimensions['nowrap']:
                raise RuntimeError(f'页面横向溢出：{label} {dimensions}')
            if match.startswith('/trial-module/'):
                assert window.evaluate_js("""(() => {
                  const frame=document.querySelector('#trial-module-frame'), box=frame.getBoundingClientRect();
                  return box.top>=0&&box.top<innerHeight/2&&box.width>innerWidth*.9;
                })()"""), '规则工作区被推到屏幕外'
            if label == '交易计划':
                assert window.evaluate_js("""(() => {
                  const grid=document.querySelector('.plan-layout'), main=grid.querySelector('.plan-main');
                  return main.getBoundingClientRect().width >= grid.getBoundingClientRect().width - 2;
                })()"""), '草案和生效计划未占满可用宽度'
            if label == 'Stargazer助手':
                assert window.evaluate_js("""(() => {
                  const grid=document.querySelector('.sg-assistant'), chat=grid.querySelector('.sg-chat');
                  return chat.getBoundingClientRect().width >= grid.getBoundingClientRect().width * .7;
                })()"""), '对话区域仍然过窄'
            if label == 'Corvus信息':
                assert window.evaluate_js("""(() => {
                  const grid=document.querySelector('.sg-corvus-grid');
                  const china=grid.querySelector('.sg-corvus-main').getBoundingClientRect();
                  const global=grid.querySelector('.sg-side').getBoundingClientRect();
                  return global.top >= china.bottom && Math.abs(global.width-china.width)<2;
                })()"""), '全球行情没有放在 A 股信息下方'
            if label == '复盘研究':
                assert window.evaluate_js("""[...document.querySelectorAll('.main-nav button')]
                    .filter(b=>b.textContent.trim()==='复盘研究').length===1 &&
                    ![...document.querySelectorAll('.main-nav button')].some(b=>b.textContent.trim()==='复盘')""")
                window.run_js("document.querySelector('[data-review-mode=review]').click()")
                assert window.evaluate_js("document.querySelector('#trial-module-frame').src.endsWith('/trial-module/review')")
                window.run_js("document.querySelector('[data-review-mode=\"\"]').click()")
                assert window.evaluate_js("!document.querySelector('main.main-content').hidden")
            result.append(label)
            if label in ('交易计划', '持仓', '观察名单'):
                code = None
                for _ in range(60):
                    code = window.evaluate_js("""(() => {
                      const node=document.querySelector('main [data-structure-chart]');
                      if(!node)return null;node.click();return node.dataset.structureChart;
                    })()""")
                    if code:
                        break
                    time.sleep(.25)
                if code:
                    for _ in range(160):
                        if window.evaluate_js("Boolean(document.querySelector('#structure-chart svg'))"):
                            break
                        time.sleep(.25)
                    else:
                        raise RuntimeError('股票图表未就绪：'+label+' '+code)
                    window.run_js("document.querySelector('#structure-chart [data-period=\"5m\"]').click()")
                    window.run_js("[...document.querySelectorAll('#structure-chart button')].find(b=>b.textContent==='自动结构').click()")
                    assert window.evaluate_js("document.querySelector('#structure-chart [data-period=\"5m\"]').getAttribute('aria-pressed')==='true'")
                    assert window.evaluate_js("document.querySelector('#structure-chart [data-overlay=fractals]').getAttribute('aria-pressed')==='true'")
                    if not window.evaluate_js("document.querySelector('#structure-chart [data-overlay=ma250]').getAttribute('aria-pressed')==='true'"):
                        window.run_js("document.querySelector('#structure-chart [data-overlay=ma250]').click()")
                    with urllib.request.urlopen(desktop.children['classic'][1]+'/api/structure/snapshot?code='+code,timeout=30) as response:
                        fact=json.load(response)['snapshot']
                    ma_checks={}
                    for timeframe in ('5m','1d'):
                        window.run_js(f"document.querySelector('#structure-chart [data-period=\"{timeframe}\"]').click()")
                        history=fact['chart_daily_ma_history'] if timeframe=='1d' else fact['minute_bars']
                        eligible=[b['ts'] for b in history if b.get('complete') is not False][249:]
                        check=window.evaluate_js(r"""(() => {
                          const line=document.querySelector('#structure-chart [data-ma250]');
                          const points=line?.getAttribute('points').trim().split(/\s+/).filter(Boolean)||[];
                          const stamps=[...document.querySelectorAll('#structure-chart [data-candle][data-complete=true]')].map(n=>Number(n.dataset.candle));
                          return {period:line?.dataset.ma250,points:points.length,stamps,in_range:points.every(p=>{const y=Number(p.split(',')[1]);return y>=20&&y<=345;})};
                        })()""")
                        expected=len(set(check['stamps']) & set(eligible))
                        assert check['period']==timeframe and check['points']==expected and expected>0 and check['in_range'], 'MA250与实际可用历史不符或被纵轴裁剪：'+label+' '+timeframe+' '+str(check)
                        ma_checks[timeframe]=dict(points=check['points'],expected=expected,history=len(history),in_range=check['in_range'])
                    assert window.evaluate_js("document.querySelector('#structure-chart').scrollWidth<=document.querySelector('#structure-chart').clientWidth+2")
                    chart_checks.append(dict(page=label,code=code,daily_and_5m=True,overlays=True,ma250=ma_checks))
                    window.run_js("document.querySelector('#structure-chart').close()")
                else:
                    chart_checks.append(dict(page=label,status='EMPTY_NO_STOCK_LINK'))
        for _ in range(40):
            if window.evaluate_js("document.querySelector('#trial-selection')?.disabled === false"):
                break
            time.sleep(.25)
        else:
            raise RuntimeError('总览功能卡片未就绪')
        assert window.evaluate_js("!document.querySelector('main #trial-overview') && document.querySelector('#trial-overview').tagName==='DIALOG'")
        window.evaluate_js("document.querySelector('#trial-overview-open').click();true")
        assert window.evaluate_js("document.querySelector('#trial-overview').open")
        window.run_js("document.querySelector('[data-settings=data]').click()")
        if not window.evaluate_js("document.querySelector('#trial-settings').open"):
            raise RuntimeError('数据源配置弹窗未打开')
        window.run_js("document.querySelector('#trial-settings').close()")
        for _ in range(120):
            if window.evaluate_js("Boolean(document.querySelector('[data-structure] .structure-card-body p'))"):
                break
            time.sleep(.25)
        assert window.evaluate_js("Boolean(document.querySelector('[data-structure]'))"), '大盘结构卡片没有替换旧风险区'
        assert window.evaluate_js("document.querySelector('.brand span').textContent==='Stargazer' && !document.querySelector('.brand small')")
        assert window.evaluate_js("document.querySelector('#trial-selection').getAttribute('role')==='switch' && !document.querySelector('#trial-save-model')")
        initial_switch=window.evaluate_js("document.querySelector('#trial-selection').getAttribute('aria-checked')")
        for expected in ('false' if initial_switch=='true' else 'true',initial_switch):
            window.evaluate_js("document.querySelector('#trial-selection').click();true")
            for _ in range(80):
                if window.evaluate_js("document.querySelector('#trial-selection').disabled===false && document.querySelector('#trial-selection').getAttribute('aria-checked')==="+json.dumps(expected)):
                    break
                time.sleep(.1)
            assert window.evaluate_js("document.querySelector('#trial-selection').getAttribute('aria-checked')")==expected
        assert window.evaluate_js("getComputedStyle(document.querySelector('#trial-overview .panel')).backdropFilter!=='none'")
        assert window.evaluate_js("document.querySelector('[data-structure]').innerText.includes('当前位于强共振带：') || document.querySelector('[data-structure]').innerText.includes('当前位置：强共振带外')")
        window.run_js("document.querySelector('#trial-daily-config').click()")
        for _ in range(60):
            if window.evaluate_js("Boolean(document.querySelector('dialog [data-status]')?.innerText.includes('DeepSeek'))"):
                break
            time.sleep(.25)
        assert window.evaluate_js("Boolean(document.querySelector('dialog [data-time]'))")
        window.run_js("document.querySelector('dialog [data-close]').click()")
        window.run_js("document.querySelector('#trial-overview').close()")
        assert window.evaluate_js("![...document.querySelectorAll('.section-title')].some(e=>e.textContent.includes('风险模型分析'))")
        window.run_js("window.openStargazerChart('603703')")
        for _ in range(120):
            if window.evaluate_js("Boolean(document.querySelector('#structure-chart svg'))"):
                break
            time.sleep(.25)
        window.run_js("document.querySelector('#structure-chart input[type=datetime-local]').value='2026-10-19T10:35';[...document.querySelectorAll('#structure-chart button')].find(b=>b.textContent==='按截止重算').click()")
        for _ in range(120):
            if window.evaluate_js("document.querySelector('#structure-chart [role=status]').textContent.includes('2026-10-19 10:35:00')"):
                break
            time.sleep(.25)
        assert window.evaluate_js("document.querySelector('#structure-chart').dataset.build==='STRUCTURE_UI_20261211_V35'")
        window.run_js("document.querySelector('#structure-chart [data-period=\"5m\"]').click();[...document.querySelectorAll('#structure-chart button')].find(b=>b.textContent==='自动结构').click()")
        window.resize(1240, 820)
        time.sleep(.5)
        capture_window(window, Path(receipt).with_suffix('.chart.png'))
        window.run_js("document.querySelector('#structure-chart').close()")
        window.load_url(desktop.children['rules'][1] + '/trial-module/data')
        for _ in range(40):
            if window.evaluate_js("document.querySelector('#trial-data-form button')?.disabled === false"):
                break
            time.sleep(.25)
        else:
            raise RuntimeError('数据来源表单未就绪')
        assert window.evaluate_js("""(() => {
          const form=document.querySelector('#trial-data-form');
          return form.getBoundingClientRect().bottom <= 208 &&
                 !document.querySelector('#diagOut') &&
                 [...form.querySelectorAll('option')].some(option=>option.textContent.startsWith('StockDB'));
        })()"""), '数据来源表单需要滚动或仍显示诊断项'
        window.load_url(desktop.children['rules'][1]+'/trial-module/strategy')
        for _ in range(80):
            if window.evaluate_js("Boolean(document.querySelector('#ruleRef option'))"):
                break
            time.sleep(.25)
        assert window.evaluate_js("!Array.from(document.querySelector('#ruleRef').options).some(o=>o.value==='strong_sector_live@v1')")
        assert window.evaluate_js("!document.querySelector('#historyRuleRef') && Array.from(document.querySelector('#ruleRef').options).some(o=>o.textContent==='绿盘低吸+黄金分割')")
        assert window.evaluate_js("Array.from(document.querySelector('#ruleRef').options).some(o=>o.hasAttribute('data-draft')) ? !document.querySelector('#deleteRuleDraft').disabled : document.body.textContent.includes('暂无草稿') && document.querySelector('#deleteRuleDraft').disabled")
        Path(receipt).write_text(json.dumps(dict(ok=True, views=result, charts=chart_checks,
                                                structure_card=True, historical_cutoff=True), ensure_ascii=False),
                                 encoding='utf-8')
    except Exception:
        Path(receipt).write_text(json.dumps(dict(ok=False, error=traceback.format_exc())),
                                 encoding='utf-8')
    finally:
        window.destroy()


def main():
    global PROJECT, PRODUCTION, CANDIDATE
    import msvcrt
    isolated_test = '--self-test-isolated' in sys.argv
    if isolated_test:
        PROJECT = WORK/'_no_development_repository'
        PRODUCTION = PROJECT/'stargazer_desktop/dist'
        CANDIDATE = PROJECT/'stagazer_r/full_release'
    WORK.mkdir(parents=True, exist_ok=True)
    TEMP.mkdir(exist_ok=True)
    with (WORK / 'desktop.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            ctypes.windll.user32.MessageBoxW(None, '测试版已在运行。', 'Stargazer 完整版', 0x40)
            return
        desktop = Desktop()
        try:
            desktop.runtime = prepare()
            if len(sys.argv) == 3 and sys.argv[1] in ('--self-test', '--self-test-isolated'):
                desktop.self_test(sys.argv[2])
                return
            testing = len(sys.argv) == 3 and sys.argv[1] == '--ui-smoke'
            import webview
            webview.settings['ALLOW_DOWNLOADS']=True
            desktop.window = webview.create_window('Stargazer 完整版 · 测试',
                                                   html=startup_page('正在启动规则服务与 classic 后端…'),
                                                   width=1240, height=820,
                                                   min_size=(900, 600), text_select=True, hidden=testing)
            webview.start(desktop.open_window, (sys.argv[2] if testing else None,),
                          gui='edgechromium', storage_path=str(WORK / 'webview'))
        except Exception as exc:
            (WORK / 'startup_error.log').write_text(traceback.format_exc(), encoding='utf-8')
            if '--self-test' in sys.argv or isolated_test:
                raise
            ctypes.windll.user32.MessageBoxW(None, str(exc), 'Stargazer 完整版启动失败', 0x10)
        finally:
            desktop.close()


if __name__ == '__main__':
    main()
