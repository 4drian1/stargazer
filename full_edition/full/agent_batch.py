"""Durable per-stock analysis assembled from the existing strategy fact tools."""
from contextlib import closing
from datetime import datetime
from threading import RLock
from typing import TypedDict
import sqlite3

from rules_lab.paths import STATE,atomic_write_json,canonical_sha
LOCK=RLock()


class BatchState(TypedDict, total=False):
    request: dict
    cursor: int
    results: list


def run(cfg, scope='watch', codes=None, cutoff=None, charts=False):
    from full import agent_workbench as work
    from full.strong_pool import ZONE
    at=int(cutoff or datetime.now(ZONE).strftime('%Y%m%d%H%M%S'))
    datetime.strptime(str(at),'%Y%m%d%H%M%S')
    if at>int(datetime.now(ZONE).strftime('%Y%m%d%H%M%S')):
        raise ValueError('不能核对未来截止')
    context=work.context(cfg)
    if codes is None:
        sources=dict(watch=context['watch'],positions=context['recorded_positions'].get('positions',[]),
                     plan=context['confirmed_plan'].get('stocks',[]))
        if scope not in sources:
            raise ValueError('批量范围为watch、positions或plan')
        codes=[r['code'] for r in sources[scope]]
    if not isinstance(codes,list):
        raise ValueError('股票列表无效')
    import re
    codes=list(dict.fromkeys(codes))
    if any(not isinstance(c,str) or not re.fullmatch(r'\d{6}',c) for c in codes):
        raise ValueError('股票列表需使用六位代码')
    from full.market_data import get_provider,config as provider_config
    request=dict(codes=codes,scope=scope,cutoff=at,charts=bool(charts),
                 provider_config=provider_config(),source_manifest=get_provider().manifest())
    def verify_source():
        if provider_config()!=request['provider_config'] or canonical_sha(get_provider().manifest())!=canonical_sha(request['source_manifest']):
            raise RuntimeError('批量核对的数据源或数据版本已变化，请重新提交任务')
    folder=STATE/'agent_batches';folder.mkdir(parents=True,exist_ok=True)
    def analyze(state):
        verify_source()
        code=state['request']['codes'][state['cursor']]
        try:
            fact=work.stock(code,at)
            history=work.dossier(code)['records']
            prior=next((r for r in history if r['cutoff']<at),None)
            result=dict(code=code,status='KNOWN',facts=fact,previous=prior)
            if charts:
                from full.agent_artifacts import chart
                result['chart']=chart(code,cutoff=at)
        except (OSError,ValueError,KeyError,TypeError) as exc:
            result=dict(code=code,status='UNKNOWN',error=str(exc))
        verify_source()
        cursor=state['cursor']+1
        atomic_write_json(folder/'progress.json',dict(status='RUNNING',completed=cursor,total=len(codes),cutoff=at))
        return dict(cursor=cursor,results=state['results']+[result])
    from langgraph.graph import StateGraph,START,END
    from langgraph.checkpoint.sqlite import SqliteSaver
    with LOCK,closing(sqlite3.connect(folder/'checkpoints.sqlite',check_same_thread=False)) as db:
        graph=StateGraph(BatchState)
        graph.add_node('analyze',analyze)
        route=lambda state:'analyze' if state['cursor']<len(codes) else END
        graph.add_conditional_edges(START,route);graph.add_conditional_edges('analyze',route)
        app=graph.compile(checkpointer=SqliteSaver(db))
        config=dict(configurable=dict(thread_id=canonical_sha(request)),recursion_limit=max(25,len(codes)+10))
        old=app.get_state(config)
        try:
            result=app.invoke(None if old.next else dict(request=request,cursor=0,results=[]),config)
        except Exception as exc:
            atomic_write_json(folder/'progress.json',dict(status='FAILED',error=str(exc)))
            raise
        value=dict(contract='STRATEGY_BATCH_V1',request=request,results=result['results'])
        ident=canonical_sha(value);value['id']=ident
        atomic_write_json(folder/(ident+'.json'),value)
        atomic_write_json(folder/'progress.json',dict(status='SUCCEEDED',id=ident,completed=len(codes),total=len(codes)))
        return value
