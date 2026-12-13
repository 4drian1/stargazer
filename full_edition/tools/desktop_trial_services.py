"""The trial serves the unchanged production shell and adds two rules modules."""
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from threading import RLock, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
FULL = ROOT / 'stagazer_r/full_edition'
DESKTOP = ROOT / 'stargazer_desktop'
PROD_RUNTIME = DESKTOP / 'dist'
MODE = sys.argv[1] if __name__ == '__main__' else None


COMPACT_DATA_DIALOG = """async function openDataModal(){
  modal('数据来源与更新', `<form id="trial-data-form" class="trial-data-form">
    <label for="srcSel">来源</label>
    <select id="srcSel"><option value="tdx">本地通达信</option><option value="snapshot">只读行情快照</option><option value="stockdb">StockDB（日线研究）</option><option value="ths">同花顺（日线研究）</option><option value="eastmoney">东方财富（日线研究）</option></select>
    <label for="importSrc">导入路径</label>
    <input id="importSrc" type="text" spellcheck="false">
    <label for="historySrc" data-tdx-history>日线历史补充目录</label>
    <input id="historySrc" data-tdx-history type="text" spellcheck="false" placeholder="可选：用于补齐历史，重叠行情不一致会拒绝混用">
    <div class="button-row"><button class="primary-btn small" type="submit" disabled>保存</button>
    <button class="outline-btn" type="button" data-import disabled>导入本地数据</button></div>
    <div class="muted" role="status"></div>
  </form>`);
  const form=$('#trial-data-form'), status=form.querySelector('[role=status]');
  const select=form.querySelector('select'), path=form.querySelector('input');
  const history=form.querySelector('#historySrc');
  const buttons=[...form.querySelectorAll('button')];
  try{
    const config=await api('/api/source/config');
    if(!form.isConnected)return;
    if(config.ok===false)throw Error(config.error);
    select.value=config.source||'tdx';
    const paths={tdx:config.tdx_path||'',snapshot:config.snapshot_path||'',stockdb:config.stockdb_base||''};
    path.value=paths[select.value]||'';
    history.value=config.tdx_history_path||'';
    const showHistory=()=>form.querySelectorAll('[data-tdx-history]').forEach(n=>n.hidden=select.value!=='tdx');
    showHistory();
    select.onchange=()=>{path.value=paths[select.value]||'';showHistory();};
    buttons.forEach(button=>button.disabled=false);
  }catch(error){status.textContent=error.message;}
  async function save(event){
    event.preventDefault();
    buttons.forEach(button=>button.disabled=true);
    try{
      const key=select.value==='snapshot'?'snapshot_path':select.value==='stockdb'?'stockdb_base':'tdx_path';
      const body={source:select.value};if(path.value.trim())body[key]=path.value.trim();
      if(select.value==='tdx')body.tdx_history_path=history.value.trim();
      const result=await api('/api/source/config',body);
      if(result.ok===false)throw Error(result.error);
      status.textContent='已保存';
    }catch(error){status.textContent=error.message;}
    finally{buttons.forEach(button=>button.disabled=false);}
  }
  form.onsubmit=save;
  form.querySelector('[data-import]').onclick=async()=>{
    if(select.value!=='tdx'){status.textContent='只读快照保存后直接使用；在线源请先检查能力与覆盖。';return;}
    if(!path.value.trim()){status.textContent='请填写导入路径';return;}
    buttons.forEach(button=>button.disabled=true);
    status.textContent='正在导入…';
    try{
      const result=await api('/api/data/import',{src:path.value.trim(),include_minutes:true});
      if(!result.ok)throw Error(result.error||result.note||result.status||'导入失败');
      status.textContent=result.status==='NOTHING_NEW'?'没有新增数据':'导入完成';
      STATE=await api('/api/state').catch(()=>STATE);
    }catch(error){status.textContent=error.message;}
    finally{buttons.forEach(button=>button.disabled=false);}
  };
}"""


def publish_ready(path, port):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(port=port, root=str(ROOT), mode=MODE,
                                   pid=os.getpid(), executable=sys.executable,
                                   backend=__file__, frontend=str(DESKTOP/'web/index.html'),
                                   structure_ui='STRUCTURE_UI_20261211_V35',
                                   trial_exe=os.environ.get('STARGAZER_TRIAL_EXE'),
                                   payload=os.environ.get('STARGAZER_TRIAL_PAYLOAD'))), encoding='utf-8')
    temp.replace(path)


def flask_server(app, port, ready):
    import socket
    from werkzeug.serving import make_server
    original = socket.getfqdn

    def compatible_name(name=''):
        try:
            return original(name)
        except UnicodeError:
            return 'localhost'

    socket.getfqdn = compatible_name
    server = make_server('127.0.0.1', port, app, threaded=True)
    publish_ready(ready, server.server_port)
    server.serve_forever()


def rules_service(ready, self_test):
    sys.path[:0] = [str(FULL), str(DESKTOP), str(ROOT / 'stargazer_ml/v5_hybrid/risk_r0_v1'),
                    str(ROOT / 'stargazer_ml/v5_hybrid/green_common_profile')]
    reference = os.environ.get('STARGAZER_TRIAL_REFERENCE_DATA')
    if reference:
        os.environ['STARGAZER_PROD_DATA'] = reference

    from flask import Response, abort, jsonify, request
    from full import plan_reference
    from full.data_center import import_daily
    from full.strong_pool import ZONE, _day_pair
    from full.vipdoc_reader import calendar_days, vipdoc_root
    from full.webapp import BASE_RULE, _DATA_LOCK, create_app, snapshot_manifest, source_config
    from rules_lab.paths import SNAPSHOT
    from tdx_supply_v1 import daily_index_sessions

    plan_reference.PROD_ASSISTANT = PROD_RUNTIME / 'data/assistant'
    state = {}

    def sync_daily(day):
        from full.market_data import get_provider
        provider=get_provider()
        if provider.name=='snapshot':
            covered=int(provider.manifest().get('daily_through') or provider.manifest().get('monitor_day') or 0)
            if covered<day:
                raise ValueError('只读快照日线未覆盖本次选股日，请先更换完整快照')
            return
        if provider.name!='tdx':
            raise ValueError('该在线数据源的全市场字段口径尚未验收，请先使用日线研究与诊断')
        if int(snapshot_manifest().get('daily_through') or 0) >= day:
            return
        vipdoc = vipdoc_root()
        missing = [stem for stem, item in daily_index_sessions(vipdoc, day).items()
                   if not item['has_target']]
        if missing:
            raise ValueError(f'本地通达信缺 {day} 指数日线，请先在通达信更新。缺口：{", ".join(missing)}')
        result = import_daily(vipdoc, SNAPSHOT, BASE_RULE, include_minutes=False)
        if not result.get('ok'):
            codes = ', '.join(row['code'] for row in result.get('conflicts', [])[:5])
            reason = result.get('error') or ('历史价格冲突 ' + codes if codes else result['status'])
            raise ValueError('规则日线同步失败：' + reason)
        if int(snapshot_manifest().get('daily_through') or 0) < day:
            raise ValueError(f'通达信已有 {day} 指数日线，但个股日线未同步到该日。')

    app = create_app(sync_daily=sync_daily, consume_published_draft=True)
    from full.status_reports import install as install_status_reports
    install_status_reports(app)
    @app.post('/api/trial/research-stage')
    def stage_research():
        from full.agent_workbench import stage
        from full.webapp import _RULE_EDIT_LOCK
        body=request.get_json(silent=True) or {}
        try:
            with _RULE_EDIT_LOCK:
                return jsonify(ok=True,proposal=stage(body.get('id'),body.get('confirmed')))
        except (ValueError,OSError,TypeError,KeyError) as exc:
            return jsonify(ok=False,error=str(exc)),409
    from full import unified_live as unified
    from full.board_monitor import start as start_board_monitor
    from full.strong_pool import strong_watch
    from full.webapp import _PLAN_LOCK
    unified.install_default()
    unified.install_structure_revision()
    unified.install_gold_map_revision()
    from full.structure_runtime import install_routes
    install_routes(app)
    original_rules = app.view_functions['api_rules']
    original_active_rule = app.view_functions['api_active_rule']
    original_replay = app.view_functions['api_run']

    def active_rule_library():
        data = original_rules().get_json()
        if request.args.get('scope') == 'replay':
            data['published'] = [r for r in data['published'] if r['ref'].split('@')[0] != unified.RULE_ID]
        else:
            data['published'] = [r for r in data['published'] if not unified.is_archived_rule(r['ref'])]
        allowed={r['ref'] for r in data['published']}
        data['current']=[r for r in data['current'] if r['ref'] in allowed]
        data['drafts'] = [r for r in data['drafts'] if r not in unified.LEGACY]
        data['history'] = []
        return jsonify(data)

    app.view_functions['api_rules'] = active_rule_library

    def active_live_rule():
        if request.method == 'POST':
            ref = (request.get_json(silent=True) or {}).get('ref')
            if isinstance(ref, str) and unified.is_archived_rule(ref):
                return jsonify(ok=False, error='此版本已归档，可在历史回放中使用'), 409
        return original_active_rule()

    app.view_functions['api_active_rule'] = active_live_rule

    def historical_replay():
        ref = str((request.get_json(silent=True) or {}).get('rule') or '')
        if ref.split('@')[0] == unified.RULE_ID:
            return jsonify(ok=False, mode='REPLAY',
                           error='现行监控板块规则需要同日冻结强势池与黄金地图，当前历史回放只支持历史快照规则'), 409
        return original_replay()

    app.view_functions['api_run'] = historical_replay

    @app.post('/api/trial/unified/select')
    def unified_select():
        if not _PLAN_LOCK.acquire(blocking=False):
            return jsonify(ok=False, error='盘后选股正在运行'), 409
        if not _DATA_LOCK.acquire(blocking=False):
            _PLAN_LOCK.release()
            return jsonify(ok=False, error='行情快照正在更新或使用'), 409
        try:
            draft = unified.generate(sync_daily)
            return jsonify(ok=True, result=unified.public(draft))
        except (OSError, ValueError, RuntimeError, KeyError, ImportError, SystemExit) as exc:
            return jsonify(ok=False, error=str(exc)[:260]), 409
        finally:
            _DATA_LOCK.release()
            _PLAN_LOCK.release()

    @app.get('/api/trial/unified/boards')
    def unified_boards():
        from full.board_monitor import unified_status
        return jsonify(ok=True, boards=strong_watch(), monitor=unified_status())

    @app.get('/api/trial/daily-preview')
    def daily_preview():
        import re
        from urllib.parse import urlsplit
        code = request.args.get('code', '')
        if not re.fullmatch(r'\d{6}', code):
            return jsonify(ok=False, error='请输入六位股票代码'), 400
        config = source_config()[1]
        source = config.get('source', 'tdx')
        try:
            if source == 'stockdb':
                from _stockdb import http_get_raw, make_opener, recs_of
                base = config.get('stockdb_base', '')
                endpoint = urlsplit(base)
                if (endpoint.scheme != 'http' or endpoint.hostname not in ('localhost', '127.0.0.1', '::1')
                        or endpoint.username or endpoint.password or endpoint.path not in ('', '/')
                        or endpoint.query or endpoint.fragment):
                    raise ValueError('StockDB 地址应为本机 HTTP 服务，例如 http://127.0.0.1:7899')
                rows = recs_of(http_get_raw(make_opener(), base.rstrip('/'), '日k', code, '*', timeout=5))
            else:
                from full.vipdoc_reader import daily_rows
                vip = vipdoc_root()
                stems = [market+code for market in ('sh','sz','bj')
                         if (vip / market / 'lday' / (market+code+'.day')).is_file()
                         and not (market == 'sh' and code.startswith('000'))]
                if len(stems) != 1:
                    raise ValueError('本地通达信未找到唯一的个股日线')
                rows = daily_rows(stems[0], 20, int(datetime.now(ZONE).strftime('%Y%m%d')))
            import math
            sample = []
            for row in rows:
                date = str(row.get('date', '')).replace('-', '')
                close = float(row.get('close') or 0)
                if re.fullmatch(r'\d{8}', date) and math.isfinite(close) and close > 0:
                    sample.append(dict(date=date, close=close))
            sample.sort(key=lambda row: row['date'])
            if not sample:
                raise ValueError('所选来源暂无可用日线')
            return jsonify(ok=True, source=source, code=code, count=len(sample), rows=sample[-20:])
        except (OSError, ValueError, TypeError) as exc:
            return jsonify(ok=False, source=source, error=str(exc)), 409

    @app.get('/trial-module/<page>')
    def module(page):
        if page not in ('strategy', 'review', 'replay', 'data', 'push'):
            abort(404)
        body = (FULL / 'full/static/index.html').read_text(encoding='utf-8')
        head = '<link rel="stylesheet" href="/static/refinements.css"><link rel="stylesheet" href="/static/workspaces.css"><script src="/static/status.js"></script><script src="/static/background.js"></script><style>.topbar,.statusbar2{display:none!important}.app-shell{padding-bottom:0}</style>'
        body = body.replace('</head>', head + '</head>', 1)
        if page in ('data', 'replay'):
            start = body.index('async function openDataModal(){')
            end = body.index('\nasync function loadDiag(){', start)
            body = body[:start] + COMPACT_DATA_DIALOG + body[end:]
            style = """<style>
              .trial-data-form{display:grid;grid-template-columns:max-content minmax(0,1fr);
                gap:10px 12px;align-items:center;padding:14px 16px}
              .trial-data-form input,.trial-data-form select{min-width:0;width:100%;padding:7px 8px;
                border:1px solid #343a3e;border-radius:3px;background:#0c0e0f;color:#e4e8eb}
              .trial-data-form .button-row,.trial-data-form [role=status]{grid-column:1/-1}
              .trial-data-form [role=status]:empty{display:none}
              .trial-data-form [role=status]{overflow-wrap:anywhere}
            </style>"""
            body = body.replace('</head>', style + '</head>', 1)
        if page in ('data', 'push'):
            head = '<style>.app-shell{display:none}.modal-backdrop{position:static;display:block;padding:0;background:none}.modal{width:100%!important;max-width:none;box-shadow:none;border:0;padding-bottom:0}.modal .modal-head,.modal .modal-actions{display:none}</style>'
            body = body.replace('</head>', head + '</head>', 1)
            script = ''
        elif page == 'replay':
            script = """V.innerHTML='';
    const replay=document.createElement('div');
    V.before(replay);
    async function setupReplay(){
      const rs=await api('/api/rules?scope=replay');
      replay.innerHTML=panel('历史回放',`<div class="logic-line">
        <label>规则 <select id="runRef"></select></label>
        <label>监控日 <input id="runDay" value="${STATE.monitor_day||''}" size="9"></label>
        <label><input type="checkbox" id="useModel" ${STATE.model_switch?.selection?'checked':''}> 附加 Tarot 影子评分</label>
        <button class="primary-btn small" onclick="runNow()">运行回放</button>
        <button class="outline-btn" onclick="openDataModal()">导入回放数据</button>
        <span id="runState" role="status"></span></div>
        <div class="panel-note">沿用历史快照规则，回执写入本地模拟收件箱。</div><div id="runOut"></div>`)
        +spacing+panel('回放回执','<div class="table-wrap"><table id="inboxTbl"></table></div>');
      for(const rule of rs.published)$('#runRef').add(new Option(rule.title||rule.ref,rule.ref));
      $('#runRef').value=defaultRef(rs.published.map(rule=>rule.ref));
      await showInbox();
    }
    new ResizeObserver(()=>window.parent.postMessage(
      {trialReplayHeight:document.body.scrollHeight},'*')).observe(replay);"""
        else:
            script = ''
        before, marker, startup_block = body.partition('/* TRIAL_STARTUP */')
        if not marker:
            abort(500)
        after = startup_block[startup_block.index('</script>'):]
        launch = {'data': 'await openDataModal();', 'push': 'await openPushModal();'}.get(page)
        if launch:
            # The outer native dialog owns navigation and dismissal.
            body_script = before + script + '\n' + launch.replace('await ', '') + '\n'
            return Response(body_script + after, mimetype='text/html')
        startup = f"""(async()=>{{
      try{{STATE=await api('/api/state');}}catch(error){{toast('数据状态读取失败：'+error.message,true);}}
      {"setupReplay().catch(error=>toast(error.message,true));" if page == 'replay' else f"go('{page}');"}
    }})();"""
        return Response(before + script + '\n' + startup + after, mimetype='text/html')

    @app.route('/api/trial/sync-daily', methods=['GET', 'POST'])
    def synchronization():
        from flask import request
        if request.method == 'GET':
            return jsonify(dict(state,daily_through=snapshot_manifest().get('daily_through'),source_config=source_config()[1]))
        try:
            day, _ = _day_pair(datetime.now(ZONE), calendar_days())
        except (OSError, ValueError) as exc:
            return jsonify(ok=False, status=str(exc)), 409
        if not _DATA_LOCK.acquire(blocking=False):
            return jsonify(ok=False, status='ALREADY_RUNNING')
        state.update(running=True, status='STARTED', error=None)

        def work():
            try:
                sync_daily(day)
            except (OSError, ValueError, RuntimeError) as exc:
                state.update(status='FAILED', error=str(exc))
            else:
                state.update(status='FINISHED')
            finally:
                state.update(running=False)
                _DATA_LOCK.release()

        Thread(target=work, name='trial-daily-sync', daemon=True).start()
        return jsonify(ok=True, status='STARTED')

    from full.trial_chat_tasks import install_operations
    install_operations(app)
    if not self_test:
        from full.notification_journal import import_receipts
        import_receipts(FULL,Path(reference).parent if reference else PROD_RUNTIME)
        start_board_monitor(unified=True)
    flask_server(app, 0, ready)


def install_extensions(server):
    import copy
    import re
    from flask import Response, jsonify, request
    sys.path.insert(0, str(FULL))
    from full import unified_live as unified
    from full.strong_pool import ZONE
    from full.chart_annotations import install as install_annotations
    from full.chart_views import install as install_chart_views
    from full.trial_agent import install as install_current_agent
    install_annotations(server.app)
    install_chart_views(server.app)
    install_current_agent(server)
    from full.trial_chat_tasks import install_operations
    install_operations(server.app,paths={'/api/trial/research-cohort','/api/trial/charts'},
                       state_route='/api/trial/tasks/agent-operation')
    from full.trial_review import local_day, start as start_review
    import pentacles_review_data
    pentacles_review_data.local_day = local_day
    import assistant_workflow
    legacy_review = assistant_workflow.review_start
    assistant_workflow.review_start = lambda cfg, day: start_review(cfg, day, fallback=legacy_review)
    original_chat=server.app.view_functions['chat']
    def chat_with_current_plan():
        from full.trial_plan_chat import add_codes
        from conversation_intent import plan_work
        body=request.get_json(silent=True) or {}
        message=str(body.get('message') or '')
        if plan_work(message,drafting=body.get('mode')=='next_day_plan'):
            try:
                result=add_codes(message)
                if result is not None:
                    return jsonify(dict(result,tools=[]))
            except ValueError as exc:
                return jsonify(reply='对话失败: '+str(exc),tools=[])
            if re.search('生成|制定|重选',message) and not re.search('不要|取消|能否|可否|[？?]|吗',message):
                response=server.app.make_response(server.app.view_functions['api_pentacles_run']())
                value=response.get_json()
                return jsonify(reply='盘后选股已在后台运行，请到交易计划查看生成结果；草案仍需人工确认。' if value.get('ok') else value.get('error','启动失败'),tools=[])
            with server._brain_lock:
                context=server.get_brain()._dispatch('workbench_context',{})
            from full.agent_workbench import render_context
            return jsonify(reply=render_context(context),tools=[])
        return original_chat()
    server.app.view_functions['chat']=chat_with_current_plan
    from full.trial_chat_tasks import install as install_chat_tasks
    install_chat_tasks(server)
    from full.chat_sessions import install as install_sessions
    install_sessions(server)
    from full.status_reports import install as install_status_reports
    install_status_reports(server.app)
    from rules_lab.paths import atomic_write_json
    from assistant_workflow import root as assistant_root, write as write_assistant_record
    from trade_plan_v1 import load_plan, save_plan

    rules_url = os.environ['STARGAZER_TRIAL_RULES_URL']
    server.app.config['STARGAZER_RESEARCH_STAGE']=lambda body:rules_sync('POST','/api/trial/research-stage',json.dumps(body).encode())
    original_market_state = server.app.view_functions['api_market_data_state']
    lock = RLock()
    watch_lock = RLock()
    job = {}

    def rules_sync(method, path='/api/trial/sync-daily', payload=None, timeout=4, *, report_failure=False):
        def finish(result, status, headers=None):
            if report_failure and not (headers and headers.get('X-Stargazer-Report')):
                from sqlite3 import Error as SQLiteError
                from full.status_reports import inspect
                try:
                    inspect(result, path, status)
                except (OSError, SQLiteError):
                    server.app.logger.exception('Status report could not be saved')
            return result, status

        def read_result(response):
            try:
                result = json.load(response)
            except ValueError:
                result = None
            if not isinstance(result, dict):
                result = dict(ok=False, error='规则服务返回异常响应')
            return result

        try:
            req = Request(rules_url + path, method=method, data=payload,
                          headers={'Content-Type': 'application/json'} if payload is not None else {})
            with urlopen(req, timeout=timeout) as response:
                return finish(read_result(response), response.status, response.headers)
        except HTTPError as exc:
            return finish(read_result(exc), exc.code, exc.headers)
        except (OSError, ValueError):
            return finish(dict(ok=False, status='FAILED', error='规则服务暂不可用'), 503)

    def market_state():
        from tdx_supply_v1 import INDICES, daily_index_sessions, lc5_last_day
        result = original_market_state().get_json()
        synced, _ = rules_sync('GET')
        configured=synced.get('source_config') or {}
        if configured.get('source','tdx')=='tdx' and configured.get('tdx_path'):
            result['vipdoc']=configured['tdx_path']
        result['source_config']=configured
        vipdoc = Path(result['vipdoc'])
        result['configured'] = vipdoc.is_dir()
        result['update_vipdoc'] = result['vipdoc']
        result['rule_daily_through'] = synced.get('daily_through')
        result['state'] = dict(synced, fatal=synced.get('error'))
        if result['configured'] and result.get('target_day'):
            try:
                raw = daily_index_sessions(vipdoc, result['target_day'])
                minutes = {stem: lc5_last_day(vipdoc / stem[:2] / 'fzline' / (stem+'.lc5'))
                           for stem in INDICES}
                result['gaps'] = dict(sources=dict(tdx_daily=dict(indices=raw),
                                                   tdx_minutes=dict(indices=minutes)))
            except (OSError, ValueError):
                result['gaps'] = {}
        return jsonify(result)

    def market_update():
        result, code = rules_sync('POST')
        return jsonify(result), code

    server.app.view_functions['api_market_data_state'] = market_state
    server.app.view_functions['api_market_data_update'] = market_update

    @server.app.get('/api/trial/overview')
    def trial_overview():
        state, code = rules_sync('GET', '/api/state', timeout=12)
        if code != 200:
            return jsonify(state), code
        last, _ = rules_sync('GET', '/api/last_run')
        push, _ = rules_sync('GET', '/api/push/config')
        draft=unified.latest()
        if draft:
            from collections import Counter
            state.update(p_day=draft['p_day'],monitor_day=draft['day'])
            last=dict(run_id='人工草案' if draft.get('manual_only') else '已完成',manual_only=bool(draft.get('manual_only')),selected_n=len(draft['in_plan']),frozen_n=len(draft['rows']),
                      zero_result=not draft['in_plan'],model_enabled=draft['model_enabled'],
                      reasons=dict(Counter(row.get('tarot_reason') or '规则候选' for row in draft['rows'])))
        return jsonify(state=state, last=last, push=push)

    @server.app.route('/api/structure/<path:resource>', methods=['GET', 'POST'])
    def structure_proxy(resource):
        if resource not in ('snapshot', 'events', 'explain'):
            return jsonify(ok=False, error='UNKNOWN_STRUCTURE_RESOURCE'), 404
        result, code = rules_sync(request.method, '/api/structure/'+resource+'?'+request.query_string.decode('ascii'),
                                  request.get_data() if request.method=='POST' else None, timeout=90)
        return jsonify(result), code

    @server.app.get('/trial-structure.js')
    def structure_script():
        return Response((FULL/'full/static/structure.js').read_text(encoding='utf-8'), mimetype='text/javascript')

    @server.app.get('/trial-refinements.css')
    def refinements_css():
        return Response((FULL/'full/static/refinements.css').read_text(encoding='utf-8')+'\n'+(FULL/'full/static/workspaces.css').read_text(encoding='utf-8'), mimetype='text/css')

    @server.app.get('/trial-background.js')
    def background_script():
        return Response((FULL/'full/static/background.js').read_text(encoding='utf-8'),mimetype='text/javascript')

    @server.app.get('/trial-drawings.js')
    def drawings_script():
        return Response((FULL/'full/static/drawings.js').read_text(encoding='utf-8'),mimetype='text/javascript')

    @server.app.get('/trial-workbench.js')
    def workbench_script():
        return Response((FULL/'full/static/workbench.js').read_text(encoding='utf-8'),mimetype='text/javascript')

    @server.app.get('/api/trial/current-rules')
    def current_rules():
        from full.agent_workbench import current_rules as read
        return jsonify(ok=True,rules=read())

    @server.app.get('/trial-status.js')
    def status_script():
        return Response((FULL/'full/static/status.js').read_text(encoding='utf-8'),mimetype='text/javascript')

    @server.app.get('/trial-conversations.js')
    def conversations_script():
        return Response((FULL/'full/static/conversations.js').read_text(encoding='utf-8'),mimetype='text/javascript')

    @server.app.get('/api/trial/tasks/operation')
    def background_operations():
        result,code=rules_sync('GET','/api/trial/tasks/operation')
        return jsonify(result),code

    @server.app.post('/api/trial/model-switch')
    def trial_model_switch():
        body = request.get_json(silent=True) or {}
        if not isinstance(body.get('selection'), bool):
            return jsonify(ok=False, error='选股模型开关需要布尔值'), 400
        result, code = rules_sync('POST', '/api/model_switch',
                                  json.dumps(dict(selection=body['selection'])).encode())
        return jsonify(result), code

    def run_selection():
        with lock:
            if job.get('running'):
                return jsonify(ok=False, error='盘后选股正在运行')
            from full.strong_pool import _day_pair
            from full.vipdoc_reader import calendar_days
            p_day,observation_day=_day_pair(datetime.now(ZONE),calendar_days())
            job.update(running=True, analysis_status='RUNNING', error=None,
                       snapshot=dict(data_date=p_day,monitor_date=observation_day))

        def work():
            result, status = rules_sync('POST', '/api/trial/unified/select', b'{}', timeout=1800, report_failure=True)
            with lock:
                job.update(running=False, analysis_status='SUCCEEDED' if status == 200 and result.get('ok') else 'FAILED',
                           error=result.get('error'))

        Thread(target=work, name='trial-postclose-selection', daemon=True).start()
        return jsonify(ok=True, running=True)

    def selection_state():
        draft = unified.latest()
        with lock:
            state = dict(job)
        if draft is not None and not state.get('analysis_status'):
            state['snapshot'] = dict(data_date=draft['p_day'], monitor_date=draft['day'])
        return jsonify(state)

    server.app.view_functions['api_pentacles_run'] = run_selection
    server.app.view_functions['api_pentacles_state'] = selection_state
    @server.app.route('/api/trial/daily-tarot',methods=['GET','POST'])
    def daily_tarot_settings():
        import yaml
        import deepseek_api
        from full.daily_tarot_task import config_file,production_owns
        with lock:
            file=config_file()
            cfg=yaml.safe_load(file.read_text(encoding='utf-8'))
            tc=cfg.setdefault('push',{}).setdefault('daily_tarot',dict(enabled=True,time='09:00',use_llm=True,persona='klein'))
            if request.method=='POST':
                body=request.get_json(silent=True) or {}
                if not isinstance(body.get('enabled'),bool) or not isinstance(body.get('use_llm'),bool) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',str(body.get('time',''))):
                    return jsonify(ok=False,error='请填写启用状态、北京时间和AI开关'),400
                tc.update(enabled=body['enabled'],use_llm=body['use_llm'],time=body['time'])
                staged=file.with_suffix('.tmp')
                staged.write_text(yaml.safe_dump(cfg,allow_unicode=True),encoding='utf-8')
                staged.replace(file)
        return jsonify(ok=True,settings={k:tc.get(k) for k in ('enabled','time','use_llm','persona')},
                       deepseek_configured=deepseek_api.status()['configured'],owner='日常版' if production_owns() else '新版统一调度')
    original_assistant = server.app.view_functions['api_assistant_state']
    original_confirm = server.app.view_functions['api_assistant_plan_confirm']
    original_reject = server.app.view_functions['api_assistant_plan_reject']

    def assistant_state():
        response = original_assistant()
        draft = unified.latest()
        if not draft:
            return response
        data = server.app.make_response(response).get_json()
        plan = load_plan() or {}
        confirmed = plan.get('assistant_plan_id') == draft['id']
        reason = unified.readiness(draft)
        data.update(ok=True, plan_current=not reason, plan_readiness={'current': not reason, 'reason': reason})
        data['plan'] = dict(id=draft['id'], created_at=draft['created_at'], origin=unified.ORIGIN,
                            confirmed=confirmed, rejected=draft['rejected'], selected_codes=draft['in_plan'],
                            snapshot=dict(data_date=draft['p_day'], monitor_date=draft['day'],
                                          rule_version=draft['rule_ref'],
                                          rows=[dict(stock, plan_source=stock['source'], zone=(dict(
                                              zone_lower=stock['buy_zone'][0], zone_upper=stock['buy_zone'][1]) if stock.get('buy_zone') else None))
                                                for stock in unified.plan_rows(draft)]))
        return jsonify(data)

    def confirm_plan():
        body = request.get_json(silent=True) or {}
        with lock:
            if job.get('running'):
                return jsonify(ok=False, error='新选股任务正在运行，请等待'), 409
            draft = unified.latest()
            if not draft:
                return original_confirm()
            if draft['id'] != body.get('id'):
                return jsonify(ok=False, error='草案已更新，请刷新后重新确认'), 409
            if body.get('confirmed') is not True:
                return jsonify(ok=False, error='必须人工确认计划'), 400
            current = load_plan() or {}
            if current.get('assistant_plan_id') == draft['id']:
                return jsonify(ok=True, confirmed=True)
            reason = unified.readiness(draft)
            if reason:
                return jsonify(ok=False, error=reason), 409
            now = datetime.now(ZONE)
            formal = dict(version=1, created_ts=now.strftime('%Y%m%d%H%M%S'),
                          data_date=str(draft['p_day']), monitor_date=str(draft['day']),
                          stocks=list(unified.plan_rows(draft)), boards=[dict(name=b) for b in draft['boards']],
                          assistant_plan_id=draft['id'], rule_version=draft['rule_ref'], source=unified.ORIGIN)
            marker = assistant_root() / ('confirmed_' + draft['id'] + '.json')
            if not marker.is_file():
                write_assistant_record(marker, dict(draft_id=draft['id'], plan=formal, confirmed_at=now.isoformat()))
            save_plan(formal)
            return jsonify(ok=True, confirmed=True)

    def reject_plan():
        body = request.get_json(silent=True) or {}
        with lock:
            if job.get('running'):
                return jsonify(ok=False, error='新选股任务正在运行，请等待'), 409
            draft = unified.latest()
            if not draft:
                return original_reject()
            if draft['id'] != body.get('id') or (load_plan() or {}).get('assistant_plan_id') == draft['id']:
                return jsonify(ok=False, error='只能拒绝当前待确认草案'), 409
            atomic_write_json(unified.STORE/'latest.json', dict(id=draft['id'], rejected=True))
            return jsonify(ok=True, rejected=True)

    server.app.view_functions['api_assistant_state'] = assistant_state
    server.app.view_functions['api_assistant_plan_confirm'] = confirm_plan
    server.app.view_functions['api_assistant_plan_reject'] = reject_plan

    @server.app.post('/api/trial/plan/edit')
    def edit_draft():
        body = request.get_json(silent=True) or {}
        with lock:
            if job.get('running'):
                return jsonify(ok=False, error='新选股任务正在运行，请等待'), 409
            draft = unified.latest()
            if not draft or draft['id'] != body.get('id') or unified.readiness(draft):
                return jsonify(ok=False, error='草案已更新或不可修改'), 409
            if (load_plan() or {}).get('assistant_plan_id') == draft['id']:
                return jsonify(ok=False, error='已确认计划请通过重新选股生成新草案'), 409
            updated = copy.deepcopy(draft)
            stocks = {row['code']: row for row in updated['rows'] if row['code'] in draft['in_plan']}
            conditions = unified.describe_rule(draft['rules'])
            for code, value in (body.get('edits') or {}).items():
                if code not in stocks or not isinstance(value, dict):
                    return jsonify(ok=False, error='草案股票无效'), 400
                if value.get('entry') not in (conditions, ''):
                    return jsonify(ok=False, error='请在策略规则里修改盘中条件，发布并载入后重新选股'), 409
                numbers = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', str(value.get('zone') or ''))]
                zones = stocks[code]['zones']
                band = next((z for z in zones if len(numbers) == 2 and all(
                    abs(v-z[k]) <= .0050001 for v,k in zip(numbers, ('lower', 'upper')))), None)
                if band is None:
                    return jsonify(ok=False, error='关注区必须来自该股票本次冻结的黄金位'), 400
                stocks[code]['zones'] = [band] + [z for z in zones if z != band]
                updated.setdefault('edits', {})[code] = {k: str(value.get(k) or '')[:400]
                                                          for k in ('add', 'stop', 'abandon')}
            updated.pop('id')
            updated.pop('rejected')
            updated['created_at'] = datetime.now(ZONE).isoformat(timespec='seconds')
            ident = unified.save(updated)
            return jsonify(ok=True, id=ident)

    @server.app.get('/api/trial/candidates')
    def trial_candidates():
        import services
        draft = unified.latest()
        with watch_lock:
            watched_codes = [str(w['code']) for w in services.wl_load(server.get_cfg())['watch']]
        return jsonify(ok=True, result=unified.public(draft) if draft else None,
                       watched_codes=watched_codes)

    @server.app.post('/api/trial/candidates/watch')
    def add_candidate():
        import services
        body = request.get_json(silent=True) or {}
        with lock, watch_lock:
            draft = unified.latest()
            if not draft or draft['id'] != body.get('id'):
                return jsonify(ok=False, error='候选已更新，请重新打开名单'), 409
            code = body.get('code')
            row = next((r for r in draft['rows'] if r['code'] == code and code not in draft['in_plan']), None)
            if row is None:
                return jsonify(ok=False, error='该股票不在本次剩余候选'), 400
            cfg = server.get_cfg()
            watches = services.wl_load(cfg)
            item = next((w for w in watches['watch'] if w['code'] == code), None)
            bound = unified.binding(draft, row)
            if item and item.get('rule_binding'):
                if item['rule_binding'].get('selection_id') == draft['id']:
                    return jsonify(ok=True, already=True)
            bound.update(available_at=datetime.now(ZONE).isoformat(timespec='seconds'), selection_id=draft['id'])
            if item is None:
                item = dict(code=code, added=datetime.now(ZONE).date().isoformat())
                watches['watch'].append(item)
            item.update(name=row['name'], source_date=str(draft['p_day']),
                        rule_binding=bound, strategy=draft['rules']['title'],
                        reason=('推荐黄金观察区 ' + '、'.join(
                            f"{z['lower']:.4f}–{z['upper']:.4f}" for z in row['zones']) if row['zones']
                            else '推荐黄金位待核验'))
            if row['zones']:
                item['target_buy'] = row['zones'][0]['upper']
            else:
                item.pop('target_buy', None)
            services.wl_save(cfg, watches)
            return jsonify(ok=True)

    for name in ('api_watch_add', 'api_watch_update', 'api_watch_remove'):
        original = server.app.view_functions[name]
        def locked_watch(fn=original):
            with watch_lock:
                return fn()
        server.app.view_functions[name] = locked_watch

    @server.app.route('/api/trial/boards', methods=['GET', 'POST'])
    def trial_boards():
        if request.method == 'POST':
            result, code = rules_sync('POST', '/api/strong_pool/watch', request.get_data(), timeout=12)
        else:
            result, code = rules_sync('GET', '/api/trial/unified/boards', timeout=12)
        return jsonify(result), code

    @server.app.after_request
    def production_shell(response):
        if response.status_code != 200:
            return response
        if request.path == '/':
            response.direct_passthrough = False
            html = response.get_data(as_text=True)
            html = html.replace('</head>', '<link rel="stylesheet" href="/trial-refinements.css"><script src="/trial-status.js"></script><script src="/trial-background.js"></script></head>', 1)
            response.set_data(html.replace('</body>', '<script src="/trial-modules.js"></script><script src="/trial-drawings.js"></script><script src="/trial-structure.js"></script><script src="/trial-workbench.js"></script><script src="/trial-conversations.js"></script></body>', 1))
        elif request.path in ('/assets/index-DOUBA6RJ.js', '/assets/index-plan-v231.js'):
            response.direct_passthrough = False
            script = response.get_data(as_text=True)
            script = script.replace('const Rp={chat:"对话",plan:', 'const Rp={plan:')
            script = re.sub(r'(function \w+\(\{onClose:\w+\}\)\{const\[\w+,\w+\]=\w+\.useState\()"chat"',r'\1"plan"',script)
            script = script.replace('历史管理','草案管理')
            script = re.sub(r'(\w+)\.useEffect\(\(\)=>\{(\w+)\(!1\),(\w+)\(\)\},\[\2,\3\]\)',
                lambda m:m.group(0)+','+m[1]+'.useEffect(()=>{const refresh=()=>'+m[2]+'(!1);window.addEventListener("trial-chat-complete",refresh);return()=>window.removeEventListener("trial-chat-complete",refresh)},['+m[2]+'])',script,count=1)
            script = re.sub(r',l.jsx\(\w+,\{formal:\w+,onBoardsChanged:\w+\.reload(?:,selecting:\w+)?\}\)',
                            '', script, count=1)
            script = script.replace('正在分析…（本地日线选股，不调用付费模型）', '正在按监控板块筛选…')
            script = script.replace(
                '关注区间后端仅支持单个目标买入价。',
                '从候选加入的条目，沿用原规则版本与黄金观察区。')
            watch_views = {
                'index-DOUBA6RJ.js': ('R', 'm', 'q', 'qn(q.target_buy)'),
                'index-plan-v231.js': ('I', 'g', 'K', 'Yn(K.target_buy)'),
            }
            hook, state, item, target = watch_views[request.path.rsplit('/', 1)[-1]]
            anchor = f';{hook}.useEffect(()=>{{if(!u)return;const '
            if anchor in script:
                script = script.replace(anchor, (
                    f';{hook}.useEffect(()=>{{const reload={state}.reload;'
                    'window.addEventListener("trial-watch-changed",reload);'
                    'return()=>window.removeEventListener("trial-watch-changed",reload)},'
                    f'[{state}.reload])' + anchor), 1)
            script = script.replace('区间关注区后端待接入', '黄金观察区')
            script = script.replace('children:"目标买入"', 'children:"关注价位"', 1)
            script = script.replace(
                target, f'({item}.rule_binding?.zones?.length?{item}.rule_binding.zones.map('
                'z=>z.lower.toFixed(4)+"–"+z.upper.toFixed(4)).join("、"):'
                f'{item}.rule_binding?"黄金位待核验":{target})', 1)
            edits = {'index-DOUBA6RJ.js': ('he', 'jo', 'V', 'te'),
                     'index-plan-v231.js': ('pe', 'yo', 'W', 'b')}
            result, chat, draft, values = edits[request.path.rsplit('/', 1)[-1]]
            anchor = f'try{{const {result}=await {chat}(`请按以下修改生成新的计划草案版本'
            script = script.replace(anchor,
                f'try{{const {result}={draft}.origin==="RULE_STRONG_SECTOR"'
                f'?await window.trialSaveDraft({draft}.id,{values}):await {chat}(`请按以下修改生成新的计划草案版本', 1)
            response.set_data(script)
        elif request.path == '/assets/market-data-v231.js':
            response.direct_passthrough = False
            script = response.get_data(as_text=True)
            script = script.replace(
                "const details = [",
                """const details = [
      '点击更新数据，将手动更新后的通达信日线同步到规则快照。',
      `规则快照已同步至 ${data.rule_daily_through ?? '待核验'}`,""", 1)
            script = script.replace("else if (state.status) {",
                """else if (state.error) setStatus(current, state.error);
    else if (state.status) {""", 1)
            response.set_data(script)
        return response

    @server.app.get('/trial-modules.js')
    def modules_script():
        script = (ROOT / 'desktop_trial_nav.js').read_text(encoding='utf-8')
        return Response('const trialRulesUrl = ' + json.dumps(rules_url) + ';\n' + script,
                        mimetype='text/javascript')


def classic_service(ready, self_test):
    def stage(message):
        print(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] classic: {message}', flush=True)

    stage('initializing runtime')
    risk = ROOT / 'stargazer_ml/v5_hybrid/risk_r0_v1'
    sys.path[:0] = [str(DESKTOP), str(risk)]
    os.environ['STARGAZER_PROJECT_ROOT'] = str(ROOT)
    os.environ['STARGAZER_DATA_ROOT'] = str(PROD_RUNTIME / 'data')
    os.environ['STARGAZER_MARKET_DATA'] = str(ROOT / 'market_data')
    os.environ['STARGAZER_PYTHON'] = str(ROOT / '_dev_venv/Scripts/python.exe')
    os.environ['STARGAZER_DESKTOP_DIR'] = str(PROD_RUNTIME)
    os.environ['STARGAZER_TDX_ROOT'] = (PROD_RUNTIME / 'data/tdx_root.txt').read_text(encoding='utf-8').strip()

    import paths
    paths.APP_DIR = str(PROD_RUNTIME)
    paths.FROZEN = True
    import yaml
    cfg = PROD_RUNTIME / 'config.yaml'
    config = yaml.safe_load(cfg.read_text(encoding='utf-8'))
    config['push']['enabled'] = False
    cfg.write_text(yaml.safe_dump(config, allow_unicode=True), encoding='utf-8')
    stage('loading backend and model dependencies')
    import server
    server.log = server.notifier.log
    import i34_bridge
    reference = os.environ.get('STARGAZER_TRIAL_REFERENCE_DATA')
    if reference:
        corvus = Path(reference).parents[2] / 'corvus/data'
        if (corvus / 'corvus.sqlite').is_file():
            i34_bridge._news_root = lambda: corvus
    install_extensions(server)
    if self_test:
        server.register_extension_routes()
        flask_server(server.app, 0, ready)
        return
    stage('starting HTTP and monitor services')
    port = server.start(port=17942)
    from full.daily_tarot_task import start as start_daily_tarot
    start_daily_tarot()
    publish_ready(ready, port)
    stage(f'published readiness on port {port}')
    from threading import Event
    Event().wait()


if __name__ == '__main__':
    mode, receipt, *flags = sys.argv[1:]
    handlers = {'rules': rules_service, 'classic': classic_service}
    handlers[mode](Path(receipt), '--self-test' in flags)
