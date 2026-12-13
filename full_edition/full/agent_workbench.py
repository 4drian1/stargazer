"""Current facts and auditable research proposals; no execution or publication authority."""
from rules_lab.paths import path_ref, resolve_ref
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
from threading import RLock

from full.strong_pool import ZONE
from rules_lab.paths import ROOT, STATE, REPORTS, canonical_sha, read_json, atomic_write_json

LOCK = RLock()


def current_rules():
    from full.webapp import _active_rule_ref
    from rules_lab import rules
    ref = _active_rule_ref()
    return dict(rule_ref=ref, rule=rules.get(ref),
                policy=Path(__file__).with_name('current_strategy.md').read_text(encoding='utf-8'),
                scope='当前启用规则与项目战法约定；历史计划继续使用原冻结版本。')


def journal_facts(book, at, historical=False):
    events = sorted((deepcopy(v) for v in book.get('events', {}).values() if int(v.get('at') or 0) <= at),
                    key=lambda v:(int(v.get('at') or 0),str(v.get('id') or '')))[-20:]
    if historical:
        for event in events:
            event['delivery']='HISTORICAL_DELIVERY_NOT_RECONSTRUCTED'
    state = book.get('state')
    return events, state if state and state.get('last_at', 0) <= at else None


def stock(code, cutoff=None):
    from full.structure_runtime import snapshot
    from full.structure_explainer import statements
    from full.structure_facts import INDEX
    if not re.fullmatch(r'\d{6}|SSE|SZSE|CYB|STAR50', str(code)):
        raise ValueError('请输入六位股票代码或指数代码')
    now = int(datetime.now(ZONE).strftime('%Y%m%d%H%M%S'))
    at = int(cutoff or now)
    datetime.strptime(str(at), '%Y%m%d%H%M%S')
    if at > now:
        raise ValueError('不能读取未来截止')
    s = snapshot(code, at)
    event_path = STATE/'pullback_structure'/(code+'.json')
    book = read_json(event_path) if event_path.exists() else {}
    events, state = journal_facts(book, at, historical=bool(cutoff and at<now))
    bars = s['daily_bars']
    last = bars[-1] if bars else {}
    previous = bars[-2].get('close') if len(bars) > 1 else None
    result = dict(contract='CURRENT_STRATEGY_FACTS_V1', code=code, cutoff=at,
        data_through=s['data_through'], snapshot_sha=s['sha256'], facts=statements(s),
        daily_qualification=s['map'].get('daily'), display_map=s['chart_map'], positions=s['positions'],
        execution_map={k:s['map'].get(k) for k in ('version','asof','sha256','band_source','bands')},
        structure=dict(status=s['reference'], centers=s['structure']['centers'][-5:],
                       segments_count=len(s['structure']['segments']), pending=s['structure']['pending'],
                       input_gaps=s['structure']['resets'], periods=s['periods']),
        quote=dict(last, previous_close=previous, change=last['close']/previous-1 if previous else None),
        events=events, state=state,
        evidence_link=dict(code=code, cutoff=at, workspace='助手研究'),
        limitations=['规则事件不是成交；登记持仓不等于券商实时账户。', '量价附加信息不增加现行触发门槛。'])
    if code not in INDEX and s.get('market'):
        index = snapshot(s['market'], at)
        result['market'] = dict(code=index['code'], cutoff=at, data_through=index['data_through'],
                               reference=index['reference'], positions=index['positions'], sha256=index['sha256'])
    ident=canonical_sha(result)
    atomic_write_json(STATE/'agent_evidence'/code/(str(at)+'_'+ident+'.json'),result)
    return dict(result,evidence_id=ident)


def dossier(code):
    if not re.fullmatch(r'\d{6}|SSE|SZSE|CYB|STAR50', str(code)):
        raise ValueError('股票代码无效')
    records=[]
    for path in sorted((STATE/'agent_evidence'/code).glob('*.json'), reverse=True)[:30]:
        data=read_json(path)
        records.append(dict(cutoff=data['cutoff'],data_through=data['data_through'],facts=data['facts'],
                            snapshot_sha=data['snapshot_sha'],execution_map=data['execution_map'],
                            display_map=data['display_map'],events=data['events']))
    return dict(code=code,records=records,scope='最近30次本地事实核对记录，按当时截止保存；不是事后重算或实际成交。')


def context(cfg):
    import services
    from full import unified_live
    draft = unified_live.latest()
    tasks = []
    for path in sorted((STATE/'background_tasks').glob('*.json')):
        value = read_json(path)
        tasks.append({k:value.get(k) for k in ('id','path','status','started_at','finished_at','error')})
    return dict(contract='WORKBENCH_V1', asof=datetime.now(ZONE).isoformat(),
                draft={k:draft.get(k) for k in ('id','p_day','day','rule_ref','in_plan','manual_codes','model_enabled','rejected')} if draft else None,
                confirmed_plan=services.confirmed_plan(), recorded_positions=services.portfolio_positions(cfg),
                watch=services.wl_load(cfg).get('watch', []),
                tasks=tasks, broker_cash=None, sellable_shares=None,
                limitations=['未连接券商资金和可卖数量；不得推断仓位或T+1可卖数量。'])


def render_context(value):
    draft = value.get('draft')
    lines = ['当前计划与持仓事实（'+value['asof']+'）']
    if draft:
        lines += [f"选股日 {draft['p_day']} → 观察日 {draft['day']}；规则 {draft['rule_ref']}",
                  '待确认名单：'+('、'.join(draft['in_plan']) or '0只'),
                  '人工选择：'+('、'.join(draft.get('manual_codes') or []) or '无')]
    else:
        lines.append('暂无当前规则草案。')
    formal = value['confirmed_plan']
    lines.append('已确认计划：'+('、'.join(x['code'] for x in formal.get('stocks',[])) or '无'))
    lines.append('登记持仓：'+('、'.join(x['code'] for x in value['recorded_positions'].get('positions',[])) or '无'))
    lines.append('草案需在交易计划人工确认；登记持仓与模拟信号分列，未接入券商资金和可卖数量。')
    return '\n'.join(lines)


def evidence():
    """Only known local result files; arbitrary paths and model-supplied evidence are refused."""
    found = {}
    paths = [(p,path_ref(p)) for p in
             list(REPORTS.glob('factor_*.json'))+list(REPORTS.glob('mining_*.json'))+list(REPORTS.glob('cohort_*.json'))+
             list((STATE/'background_tasks').glob('*.json'))]
    import assistant_workflow
    paths += [(p,'classic/assistant/'+p.name) for p in assistant_workflow.root().glob('review_*.json')]
    for path, relative in paths:
        data = assistant_workflow._read_record(path) if relative.startswith('classic/') else read_json(path)
        if path.parent.name == 'background_tasks':
            if data.get('path') not in ('/api/research/evaluate','/api/research/library','/api/research/mine','/api/run') or data.get('status') != 'SUCCEEDED':
                continue
            data = data.get('result') or {}
        ident = canonical_sha(dict(path=relative, data=data))
        found[ident] = dict(id=ident, path=relative, data=data,
                            limitations='复盘信号与因子相关性不能替代真实成交收益和样本外净收益检验。')
    return list(found.values())


def proposals():
    return [read_json(p) for p in sorted((STATE/'research_proposals').glob('*.json'), reverse=True)]


def propose(hypothesis, baseline_ref, evidence_ids, changes=None):
    from rules_lab import rules
    if not isinstance(hypothesis, str) or not 3 <= len(hypothesis.strip()) <= 2000:
        raise ValueError('请填写3至2000字的可检验假设')
    base = rules.get(baseline_ref)
    catalog = {x['id']:x for x in evidence()}
    if (not isinstance(evidence_ids, list) or not evidence_ids or len(evidence_ids)>20
            or any(not isinstance(i,str) or i not in catalog for i in evidence_ids)):
        raise ValueError('请选择已完成的本地复盘或因子证据；未运行研究时不能伪造证据')
    changes = changes or {}
    if not isinstance(changes, dict) or len(changes)>20:
        raise ValueError('规则改动无效')
    candidate = deepcopy(base)
    for field, value in changes.items():
        if not re.fullmatch(r'(selection|trigger)(\.(children\.\d+|op|field|value))*', field):
            raise ValueError('建议只支持显式筛选或触发条件改动；结构合同需独立研究')
        rules._set_path(candidate, field, value)
    from rules_lab.contract import validate_rule
    validate_rule(candidate)
    value = dict(hypothesis=hypothesis.strip(), baseline_ref=baseline_ref,
                 baseline_sha=rules.content_sha(base), changes=deepcopy(changes),
                 evidence=[deepcopy(catalog[i]) for i in dict.fromkeys(evidence_ids)],
                 status='HYPOTHESIS_ONLY', created_at=datetime.now(ZONE).isoformat(),
                 validation=dict(opportunity_set='待对照', coverage='待对照', trigger_count='待对照',
                                 costs_slippage='待验证', max_drawdown='待验证', out_of_sample='待验证'),
                 next_steps=['在同一机会集回放基线与候选，报告覆盖、缺数与触发数。',
                             '使用未参与挖掘的区间验证净成本表现与回撤。',
                             '实验草稿需人工发布并载入；不得由助手自动替换现行规则。'])
    ident = canonical_sha(value)
    value['id'] = ident
    with LOCK:
        atomic_write_json(STATE/'research_proposals'/(ident+'.json'), value)
    return value


def stage(ident, confirmed=False):
    """Human action creates a separate experimental draft, preserving the baseline and its drafts."""
    from rules_lab import rules
    if confirmed is not True or not re.fullmatch(r'[a-f0-9]{64}', str(ident)):
        raise ValueError('请人工确认转成实验草稿')
    with LOCK:
        path = STATE/'research_proposals'/(ident+'.json')
        value = read_json(path)
        if value.get('experimental_draft'):
            return value
        if not value['changes']:
            raise ValueError('该建议只有假设，尚未指定规则字段改动；请先补充并生成新建议')
        base = rules.get(value['baseline_ref'])
        if rules.content_sha(base) != value['baseline_sha']:
            raise ValueError('基线指纹不一致')
        for field, val in value['changes'].items():
            rules._set_path(base, field, val)
        base.update(rule_id='research_'+ident[:12], title='实验 · '+value['hypothesis'][:36],
                    notes='研究建议 '+ident+'；未验证、未自动启用。')
        candidate = rules.prepare(base, status='DRAFT')
        written = rules._write_draft(candidate)
        index = rules._read_index()
        index.setdefault('drafts', {})[candidate['rule_id']] = path_ref(written)
        rules._write_index(index)
        value.update(status='EXPERIMENT_DRAFT', experimental_draft=candidate['rule_id'])
        atomic_write_json(path, value)
        return value


def install(app, cfg_reader):
    from flask import jsonify, request
    from full.agent_artifacts import install as install_artifacts
    install_artifacts(app)

    @app.get('/api/trial/doctor')
    def doctor():
        from full.doctor import inspect
        try:
            return jsonify(inspect(request.args.get('code','600519'),request.args.get('day')))
        except (ValueError,OSError,KeyError,TypeError) as exc:
            return jsonify(ok=False,error=str(exc)),409

    @app.post('/api/trial/research-cohort')
    def research_cohort():
        from full.research_graph import run
        try:
            return jsonify(ok=True,research=run(**(request.get_json(silent=True) or {})))
        except (ValueError,OSError,KeyError,TypeError) as exc:
            return jsonify(ok=False,error=str(exc)),409

    @app.get('/api/trial/research-progress')
    def research_progress():
        file=STATE/'agent_research/progress.json'
        return jsonify(read_json(file) if file.exists() else dict(status='IDLE'))

    @app.get('/api/trial/workbench')
    def workbench():
        return jsonify(ok=True, context=context(cfg_reader()))

    @app.get('/api/trial/strategy-stock')
    def strategy_stock():
        try:
            return jsonify(ok=True, facts=stock(request.args.get('code'), request.args.get('cutoff')))
        except (ValueError, OSError, TypeError, KeyError) as exc:
            return jsonify(ok=False, error='事实读取失败：'+str(exc)), 409

    @app.get('/api/trial/dossier')
    def stock_dossier():
        try:
            return jsonify(ok=True,**dossier(request.args.get('code')))
        except (ValueError,OSError,TypeError,KeyError) as exc:
            return jsonify(ok=False,error=str(exc)),409

    @app.route('/api/trial/research-proposals', methods=['GET','POST'])
    def research_proposals():
        try:
            if request.method == 'GET':
                return jsonify(ok=True, evidence=evidence(), proposals=proposals())
            body = request.get_json(silent=True) or {}
            if body.get('action') == 'stage':
                forward = app.config.get('STARGAZER_RESEARCH_STAGE')
                if forward:
                    value, status = forward(body)
                    return jsonify(value), status
                value = stage(body.get('id'), body.get('confirmed'))
            else:
                value = propose(body.get('hypothesis'), body.get('baseline_ref'), body.get('evidence_ids'), body.get('changes'))
            return jsonify(ok=True, proposal=value)
        except (ValueError, OSError, TypeError, KeyError, IndexError) as exc:
            return jsonify(ok=False, error=str(exc)), 409
