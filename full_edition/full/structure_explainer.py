"""Bounded asynchronous fact explanation; model output cannot change any fact."""
from copy import deepcopy
import json
from pathlib import Path
from threading import RLock, Thread
from time import monotonic

from rules_lab.paths import STATE, atomic_write_json, canonical_sha

CONTRACT = Path(__file__).with_name('analysis_contract_v1.md')
VERSION = 'DEEPSEEK_FACT_EXPLANATION_V1'
LOCK = RLock()
JOBS = {}


def statements(snapshot):
    price = snapshot.get('price')
    mapping = snapshot.get('map', {})
    result = dict(scope='以下为程序事实解释，不生成或改变买卖点。',
                  data='数据截至：'+str(snapshot.get('data_through') or '缺数'),
                  price='当前事实价：'+(f'{price:.4f}' if price else '缺数'),
                  freeze='冻结日：'+str(mapping.get('asof') or '待核实'),
                  structure='结构状态：'+str(snapshot.get('reference', {}).get('status', '待确认')),
                  minute1='一分钟缺数时不由五分钟伪造。',
                  minute15='十五分钟同向证据仅为补充，不设硬门槛。')
    for key, label in [('support','下方强黄金共振'), ('pressure','上方强黄金共振')]:
        z = snapshot.get('positions', {}).get(key)
        result[key] = label+'：'+(f"{z['lower']:.4f}—{z['upper']:.4f}，独立组数{z['independent_groups']}" if z else '无已确认位置')
    inside=snapshot.get('positions', {}).get('inside', [])
    result['inside']='当前带内：'+('、'.join(f"{z['lower']:.4f}—{z['upper']:.4f}" for z in inside) if inside else '强共振带外')
    yearly = snapshot.get('ma250', {})
    result['ma250'] = 'MA250：'+(f"{yearly['value']:.4f}；接近容差未定，只报距离。" if yearly.get('value') else '完整日K不足250根。')
    return result


def deepseek_provider(payload, timeout):
    """Called only after explicit UI opt-in; credentials stay in the existing DPAPI store."""
    import paths
    from rules_lab.paths import ROOT
    paths.APP_DIR = str(ROOT.parents[1]/'stargazer_desktop/dist')
    from deepseek_api import get_key, MODEL
    from openai import OpenAI
    client = OpenAI(api_key=get_key(), base_url='https://api.deepseek.com', timeout=timeout, max_retries=0)
    reply = client.chat.completions.create(model=MODEL, max_tokens=500,
        messages=[dict(role='system', content=CONTRACT.read_text(encoding='utf-8')),
                  dict(role='user', content=json.dumps(payload, ensure_ascii=False))],
        response_format={'type':'json_object'})
    return json.loads(reply.choices[0].message.content)


def request(snapshot, *, enabled=False, provider=None, timeout=8):
    frozen = deepcopy(snapshot)
    facts = statements(frozen)
    contract_sha = canonical_sha(CONTRACT.read_text(encoding='utf-8'))
    identity = canonical_sha(dict(snapshot=frozen['sha256'], contract=contract_sha, enabled=enabled))
    result = dict(id=identity, version=VERSION, snapshot_sha=frozen['sha256'], contract_sha=contract_sha,
                  status='OFFLINE_FACTS', model='DeepSeek', paid_api=enabled,
                  text='\n'.join(facts.values()), facts=facts)
    with LOCK:
        if identity in JOBS:
            return public(identity)
        JOBS[identity] = dict(result, deadline=monotonic()+timeout)
    if not enabled:
        atomic_write_json(STATE/'structure_ai'/(identity+'.json'), result)
        return result

    def work():
        try:
            reply = (provider or deepseek_provider)(dict(snapshot=frozen, facts=facts, contract=VERSION), timeout)
            refs = reply.get('evidence_ids')
            if not isinstance(refs, list) or not refs or any(not isinstance(k, str) or k not in facts for k in refs):
                raise ValueError('INVALID_EVIDENCE_IDS')
            update = dict(status='EXPLAINED', text='\n'.join(facts[k] for k in dict.fromkeys(refs)))
        except Exception as exc:
            update = dict(status='FACTS_FALLBACK', error=type(exc).__name__)
        with LOCK:
            job = JOBS[identity]
            if monotonic() <= job['deadline'] and job['status'] == 'PENDING':
                job.update(update)
                atomic_write_json(STATE/'structure_ai'/(identity+'.json'), {k:v for k,v in job.items() if k!='deadline'})

    with LOCK:
        JOBS[identity]['status'] = 'PENDING'
    Thread(target=work, name='structure-explanation', daemon=True).start()
    return public(identity)


def public(identity):
    with LOCK:
        job = JOBS[identity]
        if job['status']=='PENDING' and monotonic()>job['deadline']:
            job.update(status='TIMEOUT_FACTS_FALLBACK')
            atomic_write_json(STATE/'structure_ai'/(identity+'.json'), {k:v for k,v in job.items() if k!='deadline'})
        return {k:deepcopy(v) for k,v in job.items() if k!='deadline'}
