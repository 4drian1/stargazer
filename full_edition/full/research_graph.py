"""Checkpointed historical selection research, using immutable archived cohorts."""
from contextlib import closing
from datetime import datetime
import json
import sqlite3
import math
from typing import TypedDict
from threading import RLock

from rules_lab.paths import STATE, REPORTS, canonical_sha, read_json, atomic_write_json
LOCK=RLock()


class ResearchState(TypedDict, total=False):
    request: dict
    archives: list
    coverage: dict
    samples: list
    report: dict
    cursor: int


def research_provider(request):
    from full.market_data import get_provider
    provider=get_provider(request['provider_config'])
    if canonical_sha(provider.manifest())!=canonical_sha(request['source_manifest']):
        raise RuntimeError('研究输入数据版本已变化，请重新提交以建立新的研究任务')
    return provider


def collect_archives(state):
    from full import unified_live, strong_pool
    request = state['request']
    start, end = request['start_day'], request['end_day']
    groups = {}
    excluded_model_off_days=set()
    excluded_manual_versions=[]
    for path in sorted(unified_live.STORE.glob('*.json')):
        if len(path.stem)!=64:
            continue
        draft = read_json(path)
        if strong_pool.content_hash(draft)!=path.stem:
            raise ValueError('SELECTION_ARCHIVE_HASH_MISMATCH:'+path.stem)
        if not start<=draft['p_day']<=end:
            continue
        if request['model_only'] and not draft.get('model_enabled'):
            excluded_model_off_days.add(draft['p_day'])
            continue
        if request.get('archive_ids') and path.stem not in request['archive_ids']:
            continue
        if draft.get('manual_only') or draft.get('manual_codes'):
            excluded_manual_versions.append(path.stem)
            continue
        selected = sorted(set(draft.get('in_plan',[]))-set(draft.get('manual_codes',[])))
        identity = canonical_sha(dict(p=draft['p_day'],rule=draft['rule_ref'],snapshot=draft.get('snapshot'),
                                      model=draft.get('model_enabled'),selected=selected,
                                      rows=draft['rows'],model_receipt=draft.get('model_receipt')))
        groups.setdefault(draft['p_day'],{}).setdefault(identity,dict(id=path.stem,draft=draft,selected=selected))
    ambiguous = {str(day):[v['id'] for v in values.values()] for day,values in groups.items() if len(values)>1}
    if ambiguous:
        raise ValueError('同日存在不同模型输出，请通过 archive_ids 指定归档版本：'+json.dumps(ambiguous))
    archives = [next(iter(values.values())) for _,values in sorted(groups.items())]
    provider = research_provider(request)
    expected = [d for d in provider.calendar_days() if start<=d<=end]
    covered = {a['draft']['p_day'] for a in archives}
    return dict(archives=archives,cursor=0,samples=[],coverage=dict(expected_days=len(expected),archived_days=len(covered),
                missing_archive_days=[d for d in expected if d not in covered],
                zero_selection_days=[a['draft']['p_day'] for a in archives if not a['selected']],
                excluded_model_off_days=sorted(excluded_model_off_days),excluded_manual_versions=excluded_manual_versions,
                rule_versions=sorted({a['draft']['rule_ref'] for a in archives}),
                model_receipts=[dict(archive_id=a['id'],receipt=a['draft'].get('model_receipt'),
                                    version_known=bool((a['draft'].get('model_receipt') or {}).get('model_sha256'))) for a in archives],
                provider=provider.manifest()))


def review_samples(state):
    provider = research_provider(state['request'])
    end = state['request']['asof_day']
    calendar = provider.calendar_days()
    samples = []
    for archive in state['archives'][state['cursor']:state['cursor']+1]:
        draft = archive['draft']
        future = [d for d in calendar if draft['p_day']<d<=end]
        for row in draft['rows']:
            if row['code'] in draft.get('manual_codes',[]):
                continue
            try:
                history = provider.daily_rows(row['code'],600,end)
                by_day = {r['date']:r for r in history}
                reference = float(row['reference_close'])
                original=by_day.get(draft['p_day'])
                if not original or reference<=0 or abs(original['close']-reference)>.011:
                    raise ValueError('REFERENCE_PRICE_MISSING_OR_CONFLICT')
                outcomes = {}
                for horizon in (1,3,5,10):
                    days = future[:horizon]
                    if len(days)<horizon:
                        outcomes[str(horizon)] = dict(status='IMMATURE')
                    elif any(d not in by_day for d in days):
                        outcomes[str(horizon)] = dict(status='MISSING_DATA')
                    else:
                        bars = [by_day[d] for d in days]
                        outcomes[str(horizon)] = dict(status='KNOWN',end_day=days[-1],close_change=bars[-1]['close']/reference-1,
                            favorable=max(r['high'] for r in bars)/reference-1,
                            adverse=min(r['low'] for r in bars)/reference-1)
                day_bars=[by_day[d] for d in future[:10] if d in by_day]
                touched=any(b['low']<=z['upper'] and b['high']>=z['lower'] for b in day_bars for z in row.get('zones',[]))
                touch_known=touched or len(day_bars)==10
                samples.append(dict(code=row['code'],p_day=draft['p_day'],day=draft['day'],archive_id=archive['id'],
                    rule_ref=draft['rule_ref'],selected=row['code'] in archive['selected'],
                    daily_zone_touched=touched if touch_known else None,
                    daily_touch_status='KNOWN' if touch_known else 'INCOMPLETE_WINDOW',daily_touch_is_execution=False,
                    features={k:row.get(k) for k in ('reference_close','atr_ref','float_mv','tarot_score')},
                    zones=row.get('zones',[]),outcomes=outcomes,input_sha=canonical_sha(history)))
            except (ValueError,OSError,KeyError,TypeError) as exc:
                samples.append(dict(code=row['code'],p_day=draft['p_day'],archive_id=archive['id'],
                    selected=row['code'] in archive['selected'],error=str(exc),outcomes={},features={}))
    research_provider(state['request'])
    result=dict(samples=state['samples']+samples,cursor=state['cursor']+1)
    atomic_write_json(STATE/'agent_research/progress.json',dict(status='RUNNING',
                     completed_days=result['cursor'],total_days=len(state['archives']),request=state['request']))
    return result


def summarize(samples, label_cutoff=None):
    result = dict(samples=len(samples),unique_stocks=len({r['code'] for r in samples}),horizons={})
    for h in ('1','3','5','10'):
        outcomes = [r.get('outcomes',{}).get(h,{}) for r in samples]
        known = [r for r in outcomes if r.get('status')=='KNOWN' and
                 (label_cutoff is None or r.get('end_day',99999999)<=label_cutoff)]
        result['horizons'][h] = dict(known=len(known),unknown=len(outcomes)-len(known),
            mean_close_change=sum(r['close_change'] for r in known)/len(known) if known else None,
            positive_fraction=sum(r['close_change']>0 for r in known)/len(known) if known else None,
            mean_adverse=sum(r['adverse'] for r in known)/len(known) if known else None)
    return result


def report_node(state):
    request = state['request']
    samples = state['samples']
    selected = [r for r in samples if r['selected']]
    comparison = dict(selected=summarize(selected),rule_candidates_not_selected=summarize([r for r in samples if not r['selected']]))
    experiment = request.get('experiment')
    if experiment:
        def accepted(row):
            value = row['features'].get(experiment['field'])
            if type(value) not in (int,float):
                return False
            return value>=experiment['value'] if experiment['op']=='>=' else value<=experiment['value']
        days = sorted({r['p_day'] for r in selected})
        boundary = days[max(0,int(len(days)*.7)-1)] if days else None
        comparison['experiment'] = dict(condition=experiment,split_day=boundary,
            discovery=summarize([r for r in selected if boundary and r['p_day']<=boundary and accepted(r)],label_cutoff=boundary),
            holdout=summarize([r for r in selected if boundary and r['p_day']>boundary and accepted(r)]),
            baseline_holdout=summarize([r for r in selected if boundary and r['p_day']>boundary]),
            excluded_missing_feature=sum(type(r['features'].get(experiment['field'])) not in (int,float) for r in selected))
    value = dict(contract='COHORT_RESEARCH_V1',request=request,coverage=state['coverage'],comparison=comparison,
        samples=samples,limitations=['前向价格变化以选股日参考收盘为基准，属于选股表现统计。',
        '未建模真实入场退出、成本、滑点和资金曲线，策略净收益及最大回撤待验证。',
        '同股跨日入选分别计样本，样本相关性需要后续检验；未成熟和缺数不补零。',
        '时间留出区间仅作初步检验；反复观察后的同一区间不能继续称为独立样本外。'])
    value['id'] = canonical_sha(value)
    atomic_write_json(REPORTS/('cohort_'+value['id']+'.json'),value)
    atomic_write_json(STATE/'agent_research/progress.json',dict(status='SUCCEEDED',report_id=value['id'],
                     completed_days=len(state['archives']),total_days=len(state['archives'])))
    return dict(report=value)


def _run(start_day, end_day, model_only=True, asof_day=None, archive_ids=None, experiment=None):
    from full.strong_pool import ZONE
    now=datetime.now(ZONE)
    today = int(now.strftime('%Y%m%d'))
    start_day,end_day,asof_day = int(start_day),int(end_day),int(asof_day or today)
    requested_end_day=end_day
    for day in (start_day,end_day,asof_day):
        datetime.strptime(str(day),'%Y%m%d')
    if not start_day<=end_day<=asof_day<=today:
        raise ValueError('研究日期顺序错误或包含未来日期')
    if (datetime.strptime(str(end_day),'%Y%m%d')-datetime.strptime(str(start_day),'%Y%m%d')).days>366:
        raise ValueError('单次研究范围最多366个自然日')
    if experiment and (not isinstance(experiment,dict) or experiment.get('field') not in ('reference_close','atr_ref','float_mv','tarot_score')
        or experiment.get('op') not in ('>=','<=') or type(experiment.get('value')) not in (int,float)
        or not math.isfinite(experiment['value'])):
        raise ValueError('实验只支持选股时已保存的数值字段和明确阈值')
    from langgraph.graph import StateGraph, START, END
    from langgraph.checkpoint.sqlite import SqliteSaver
    from full.market_data import get_provider,config as provider_config
    from full import unified_live
    if type(model_only) is not bool:
        raise ValueError('model_only必须是布尔值')
    if archive_ids is not None and (not isinstance(archive_ids,list) or any(
            not isinstance(v,str) or len(v)!=64 or any(c not in '0123456789abcdef' for c in v) for v in archive_ids)):
        raise ValueError('archive_ids需为归档指纹列表')
    if asof_day==today and now.hour<15:
        asof_day=max((d for d in get_provider().calendar_days() if d<today),default=asof_day)
        if end_day>asof_day:
            end_day=asof_day
    if start_day>end_day:
        raise ValueError('该区间尚无已完成交易日，请调整研究日期')
    revision=canonical_sha([(p.name,p.stat().st_mtime_ns,p.stat().st_size) for p in sorted(unified_live.STORE.glob('*.json'))])
    request = dict(start_day=start_day,end_day=end_day,model_only=bool(model_only),asof_day=asof_day,
                   archive_ids=archive_ids,experiment=experiment,archive_revision=revision,
                   provider_config=provider_config(),source_manifest=get_provider().manifest(),requested_end_day=requested_end_day)
    thread_id = 'cohort:'+canonical_sha(request)
    root = STATE/'agent_research';root.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(root/'checkpoints.sqlite',check_same_thread=False)) as db:
        graph = StateGraph(ResearchState)
        for name,node in [('archives',collect_archives),('review',review_samples),('report',report_node)]:
            graph.add_node(name,node)
        graph.add_edge(START,'archives')
        choose=lambda s:'review' if s['cursor']<len(s['archives']) else 'report'
        graph.add_conditional_edges('archives',choose)
        graph.add_conditional_edges('review',choose);graph.add_edge('report',END)
        app = graph.compile(checkpointer=SqliteSaver(db))
        previous = app.get_state({'configurable':{'thread_id':thread_id}})
        config = {'configurable':{'thread_id':thread_id},'recursion_limit':400}
        # A completed request is explicitly rerun to include newly imported archives.
        value = app.invoke(None if previous.next else dict(request=request),config)
        report = value['report']
    coverage={k:v for k,v in report['coverage'].items() if k not in ('model_receipts','excluded_manual_versions')}
    coverage['unknown_model_version_count']=sum(not r['version_known'] for r in report['coverage']['model_receipts'])
    return dict(id=report['id'],request=report['request'],coverage=coverage,comparison=report['comparison'],
                limitations=report['limitations'],report_url='/api/trial/research-report/'+report['id'])


def run(*args, **kwargs):
    with LOCK:
        try:
            return _run(*args,**kwargs)
        except Exception as exc:
            atomic_write_json(STATE/'agent_research/progress.json',dict(status='FAILED',error=str(exc)))
            raise
