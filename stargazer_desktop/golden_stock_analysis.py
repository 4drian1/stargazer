"""Read-only price maps for any stock; selection admission is a separate fact."""
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

FINGERPRINT='live_monitor_fingerprints_20261119_v240_flow.json.gz'

_GOLDEN_QUESTION = re.compile(
    r'^(?:请给我|请告诉我|请问|帮我查一下|帮我查|查一下|帮我算一下|帮我算|算一下|给我|告诉我)?\s*'
    r'(.+?)\s*(?:的)?\s*(?:黄金分割地图|黄金分割位|黄金地图|分割位|推荐买点|买点)'
    r'\s*(?:是哪里|在哪里|是多少|有哪些|怎么看)?吧?[？?。！!]*$')
_STOCK_SEPARATOR = re.compile(r'[、，,／/]|以及|和|与|及')
_GOLDEN_NAME_CORRECTION = re.compile(
    r'^(?:我)?打错了[，,。\s]*(?:请|你|再|帮我)*查(?:一下)?\s*'
    r'([\w、，,／/()（）*·.-]{1,80}?)(?:吧|就好|就行)?[？?。！!]*$')


def golden_question_targets(message):
    match = _GOLDEN_QUESTION.fullmatch(message.strip())
    if not match:
        return None
    target = re.sub(r'\s+', '', match[1]).removesuffix('的')
    return target if len(target)<=80 and re.fullmatch(r'[\w、，,／/()（）*·.-]+',target) else None


def golden_correction_targets(message, previous_question):
    if not golden_question_targets(previous_question):
        return None
    match = _GOLDEN_NAME_CORRECTION.fullmatch(message.strip())
    return match[1] if match else None


def resolve_golden_targets(target):
    """Identify exact listed names; unresolved names stay visible to the user."""
    from datetime import datetime
    from tdx_daily_source_v2 import names_from_tnf, root, security_names_snapshot

    table = {}
    if re.search(r'[\u3400-\u9fff]',target):
        hq = root().parent/'T0002/hq_cache'
        today = datetime.now().strftime('%Y%m%d')
        for snapshot in sorted(hq.glob('security_names_????????.json'),reverse=True):
            stamp = snapshot.stem.rsplit('_',1)[-1]
            if stamp.isdigit() and stamp<=today:
                try: table=security_names_snapshot(hq,int(stamp)) or {}
                except (OSError,ValueError,TypeError): continue
                if table:break
        if not table:
            for market in ('sh','sz'):
                try: table.update({market+code:name for code,name in names_from_tnf(hq/(market+'s.tnf')).items()})
                except (OSError,ValueError):continue
    by_name = {}
    for key,name in table.items():
        if re.fullmatch(r'(?:sh|sz)(?:00|30|60|68)\d{4}',key):
            by_name.setdefault(name,[]).append(key[2:])
    pattern = re.compile(r'(?:00|30|60|68)\d{4}(?!\d)')
    names = sorted(by_name,key=len,reverse=True)
    found = []
    remaining = target
    while remaining:
        code_match = pattern.match(remaining)
        token = code_match[0] if code_match else next((
            name for name in names if remaining.startswith(name) and
            (remaining==name or _STOCK_SEPARATOR.match(remaining,len(name)))),None)
        if token is None:
            split = _STOCK_SEPARATOR.search(remaining,1)
            token = remaining[:split.start()] if split else remaining
        codes = [token] if pattern.fullmatch(token) else by_name.get(token,[])
        found.append((token, codes[0] if len(codes)==1 else None))
        remaining = remaining[len(token):]
        separator = _STOCK_SEPARATOR.match(remaining)
        if separator:remaining=remaining[separator.end():]
    return list(dict.fromkeys(found))


def check_code(code):
    if not isinstance(code,str) or not re.fullmatch(r'(?:00|30|60|68)\d{4}',code):
        raise ValueError('需要六位A股代码')


def summarize_map(mapping,close,atr):
    if not math.isfinite(atr) or atr<=0:raise ValueError('ATR_NOT_AVAILABLE')
    bands=[]
    for b in mapping['bands']:
        sources=b['sources'];identities={(s['low_day'],s['high_day']) for s in sources}
        bands.append(dict(node=b['node'],lower=b['lower'],upper=b['upper'],
            source_waves=len(identities),shared_peak_groups=b['shared_peak_groups'],
            sources=[{k:s[k] for k in ('low_day','high_day','low','high','ratio','kind','known_at',
                                      'source_state','anchor_low_breached_later') if k in s}
                     for s in sources[:4]],sources_truncated=len(sources)>4))
    bands.sort(key=lambda b:b['node'],reverse=True)
    new=mapping['policy']=='GOLDEN_RESONANCE_CROSSDAY_V4'
    zones=[]
    for b in ([] if new else bands[:5]):
        node=b['node']
        if not 0<node<=close:raise ValueError('NODE_ABOVE_CLOSE')
        zones.append(dict(node=node,upper_unclipped=node+.2*atr,
            zone_lower=node,zone_upper=min(close,node+.2*atr),
            source_waves=b['source_waves'],shared_peak_groups=b['shared_peak_groups']))
    if new:
        zones=[dict(node=b['lower'],zone_lower=b['lower'],zone_upper=b['zone_upper'],
            source_waves=b['source_waves'],shared_peak_groups=b['shared_peak_groups'])
            for b in mapping['bands'] if b['observable']]
    if not zones and not new:raise ValueError('NO_CONFIRMED_POSITION')
    return dict(policy=mapping['policy'],map_strategy=mapping.get('map_strategy','CURRENT_DOMINANT_CONFIRMED_WAVE'),node_zones=zones,
        confirmed_bands=bands,
        resonance_bands=([b for b in bands if b['source_waves']>=2] if new else [b for b in bands if b['source_waves']>=2][:5]),
        total_bands=len(bands),resonance_band_count=sum(b['source_waves']>=2 for b in bands),
        displayed_limit=None if new else 5,primary_wave=mapping['primary_wave'],
        temporary_waves=mapping['temporary_waves'][-3:],temporary_wave_count=len(mapping['temporary_waves']),
        temporary_waves_truncated=len(mapping['temporary_waves'])>3,
        wave_scope='EXISTING_PRICE_MAP_RECENT_PEAK60_PRIOR_LOW60_NOT_ALL_HISTORY',
        cluster_max_span_fraction=mapping['cluster_max_span_fraction'],
        source_count_note='不同低点/高点端点对计来源；共享高点相关，不是独立资金票数',
        zone_note=('V4至少三端点来源；观察区上沿=min(原带上沿+0.2ATR,昨收下跌超过3%的最高分价)，多档全列；共振参考不等于入场条件' if new else
            '节点至节点+0.2ATR，盘后上沿取不高于P收盘价；共振带另列，均非买入触发'))


def _cached_map(cache, key):
    if cache:
        try:
            doc = json.loads(cache.read_bytes())
            if doc['key'] == key:
                return dict(doc['result'], computed_now=False, source_mode='LOCAL_MAP_CACHE')
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return None


def _store_map(cache, key, result):
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps({'key': key, 'result': result}, ensure_ascii=False, allow_nan=False).encode())
        try:
            temporary.replace(cache)
        finally:
            temporary.unlink(missing_ok=True)
    return dict(result, source_mode='LOCAL_MAP_COMPUTED')


def _verified_fingerprint(risk):
    green=risk.parent/'green_common_profile'
    sys.path[:0]=[str(risk),str(green)]
    from joint_shadow_service_v1 import verify_fingerprints
    body=(risk/FINGERPRINT).read_bytes()
    _,ok=verify_fingerprints(json.loads(gzip.decompress(body)))
    if not ok:raise ValueError('RUNTIME_FINGERPRINT_MISMATCH')
    return hashlib.sha256(body).hexdigest()


def _project_risk():
    project=Path(os.environ.get('STARGAZER_PROJECT_ROOT',Path(__file__).resolve().parents[1]))
    return project/'stargazer_ml/v5_hybrid/risk_r0_v1'


def _local_map_prefix(code, target):
    from tdx_daily_source_v2 import (day_path, events_by_code, names_from_tnf, normalized,
                                     price_views, read_day, security_names_snapshot)

    path = day_path(code)
    frame, receipt = read_day(path, target)
    if frame.empty:
        raise ValueError('TDX_DAILY_PREFIX_MISSING:' + code)
    hq = path.parents[3]/'T0002/hq_cache'
    names = security_names_snapshot(hq, target)
    name = (names.get(path.stem) if names is not None
            else names_from_tnf(hq/(path.stem[:2]+'s.tnf')).get(code))
    events = events_by_code(hq/'gbbq').get(path.stem, [])
    kind = 'TDX_LOCAL_RAW_DAILY'
    try:
        # Price maps need the native OHLC and event-adjusted prior close.
        # Name, float shares and selection metadata do not affect the map.
        frame, _, _ = normalized(frame, path.stem, name, None, events, target, None)
    except ValueError as error:
        if not str(error).startswith('TDX_PRICE_EVENT_UNSUPPORTED:'):
            raise
        # Two 60-bar lookbacks, two confirmation neighbors and a prior close.
        frame, _, _ = price_views(frame.tail(123).reset_index(drop=True), events, target)
        frame = frame.assign(code=code, name=name)
        kind = 'TDX_LOCAL_RAW_DAILY_MAP_ONLY'
    return frame, {
        'kind': kind, 'native_file_sha256': receipt['sha256'], 'through': int(frame.date.iloc[-1]),
        'rows': len(frame), 'from_date': int(frame.date.iloc[0]),
    }


def compute(request, *, verified_fingerprint=None):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    code=request['code'];check_code(code)
    binding=verified_fingerprint or _verified_fingerprint(_project_risk())
    import tarot_live_v2 as tarot
    from golden_resonance_v4 import build_map as price_map
    now=datetime.fromisoformat(request['as_of']) if request.get('as_of') else datetime.now(ZoneInfo('Asia/Shanghai'))
    if now.tzinfo is None:raise ValueError('OBSERVATION_TIMEZONE_REQUIRED')
    now=now.astimezone(ZoneInfo('Asia/Shanghai'));day=int(now.strftime('%Y%m%d'))
    from tdx_daily_source_v2 import calendar_days
    calendar=calendar_days()
    target=max(d for d in calendar if d<=day and (d<day or now.hour>=15))
    if request.get('data_date') is not None:
        requested=int(request['data_date'])
        if requested not in calendar or requested>target:raise ValueError('COMPLETED_TRADING_DATE_REQUIRED')
        target=requested
    g, receipt = _local_map_prefix(code, target)
    actual = receipt['through']
    reference_only = receipt['kind'] == 'TDX_LOCAL_RAW_DAILY_MAP_ONLY'
    prefix=g[['code','date','open','high','low','close','pre_close','name']].to_json(orient='records',double_precision=15)
    prefix_sha=hashlib.sha256(prefix.encode()).hexdigest()
    map_source = dict(receipt, price_prefix_sha256=prefix_sha)
    key=[code,target,prefix_sha,binding,receipt['kind']]
    cache=Path(request['cache_dir']) / (code+'.json') if request.get('cache_dir') else None
    cached=_cached_map(cache,key)
    if cached is not None:
        return dict(cached, as_of=now.isoformat())
    core=tarot.frozen();atr=float(core.indicators(g).atr.iloc[-1])
    close=float(g.close.iloc[-1])
    try:mapping=price_map(g,atr)
    except ValueError as error:
        if str(error)!='NO_CAUSAL_WAVE_MAP':raise
        return _store_map(cache,key,dict(code=code,status='NO_CONFIRMED_MAP',reason='现行最近显著波段规则未找到合格的已确认端点组合；不能虚构黄金节点或共振带',
            data_date=actual,requested_data_date=target,as_of=now.isoformat(),reference_close=close,atr_ref=atr,
            atr_basis='TAROT_FROZEN_TRUE_RANGE14_LAST5_MEDIAN',computed_now=True,
            node_zones=[],resonance_bands=[],plan_instruction=None,plan_eligible=False,
            source=map_source,
            selection_score=None,risk_status='NOT_COMPUTED',plan_changed=False,orders_sent=False))
    result=summarize_map(mapping,close,atr)
    # Current wave references remain provisional; never enter confirmed bands/ladder.
    from golden_ladder_v3 import wave_levels
    result['temporary_references']=[]
    for wave in [w for w in mapping['temporary_waves'] if w['low_confirmed'] and not w['high_confirmed']][-2:]:
        points=[v for v in wave_levels(wave['low'],wave['high']) if v['kind']=='RETRACEMENT' and v['price']<=close]
        result['temporary_references'].append(dict(wave=wave,status='TEMPORARY_HIGH_NOT_CONFIRMED',
            formal_eligible=False,node_zones=[dict(node=v['price'],ratio=v['ratio'],zone_lower=v['price'],
                zone_upper=min(close,v['price']+.2*atr)) for v in sorted(points,key=lambda v:v['price'],reverse=True)]))
    nearest=next(iter(result['node_zones']),None)
    result.update(code=code,status='AVAILABLE' if actual==target else 'STALE_REFERENCE_ONLY',
        data_date=actual,requested_data_date=target,as_of=now.isoformat(),reference_close=close,atr_ref=atr,
        atr_basis='TAROT_FROZEN_TRUE_RANGE14_LAST5_MEDIAN',
        source=map_source,
        map_basis='EXISTING_GOLDEN_PRICE_RULE_NOT_LEARNED_SCORE',computed_now=True,
        selection_admission='NOT_EVALUATED_BY_THIS_PRICE_TOOL',selection_score=None,risk_status='NOT_COMPUTED',
        plan_changed=False,orders_sent=False,plan_eligible=not reference_only and actual==target and nearest is not None,
        plan_instruction=(f'请把{code}加入次日计划 关注区间{nearest["zone_lower"]:.4f}-{nearest["zone_upper"]:.4f}'
                          if not reference_only and actual==target and nearest is not None else None))
    if result['plan_eligible']:
        observable=[{k:b[k] for k in ('lower','upper','zone_upper','source_waves','shared_peak_groups')}
                    for b in mapping['bands'] if b['observable']]
        from golden_watch_groups import watch_groups
        rule=dict(version='TAROT_A_SECOND_CASH_V2',eligible=True,policy=mapping['policy'],
            levels=mapping['levels'],f618=mapping['levels'][0],atr_ref=atr,close_p=close,
            p_date=actual,history_days=mapping['history_days'],observation_map=mapping,
            observation_bands=observable,combination_policy='POSITION_TWO_OF_THREE_O20_CROSS1_V1')
        rule['quote_observation_bands']=watch_groups(rule)
        result['execution_row']=dict(code=code,name=str(g.iloc[-1].get('name',code)),date=actual,
            setup='USER_GOLDEN_ANALYSIS',stage='USER',reference_price=close,atr_ref=atr,
            zone=dict(zone_lower=nearest['zone_lower'],zone_upper=nearest['zone_upper']),
            entry_rule=rule,selection_score=None,selection_admission='USER_REQUEST_NOT_MODEL_ADMISSION')
        future=[d for d in calendar if d>actual]
        result['monitor_date']=min(future) if future else None
        frozen_manifest=json.loads(gzip.decompress(tarot.MANIFEST.read_bytes()))
        result['rule_inputs']=[dict(path=k,sha256=v) for k,v in frozen_manifest['frozen_inputs'].items()]
    if nearest is None:result.update(status='REFERENCE_ONLY_NO_V4_ZONE',reason='历史档位可读，但暂无满足V4下杀幅度和三来源的入场观察区')
    elif reference_only:
        result.update(status='REFERENCE_ONLY_LOCAL_DAILY', reason='按本地日线复核区间计算，仅供黄金地图参考')
    return _store_map(cache,key,result)


def _invoke_map(request, timeout):
    import paths
    app=Path(paths.APP_DIR).resolve()
    project=app.parent.parent if app.name=='dist' else app.parent
    project=Path(os.environ.get('STARGAZER_PROJECT_ROOT',project))
    python=Path(os.environ.get('STARGAZER_PYTHON') or project/'_dev_venv/Scripts/python.exe')
    if not python.is_file():python=project/'rule_venv/Scripts/python.exe'
    worker=Path(paths.resource('golden_stock_analysis.py'))
    if not python.is_file() or not worker.is_file():
        return dict(status='UNAVAILABLE',reason='LOCAL_WORKER_MISSING')
    try:
        cache_dir=str(Path(paths.APP_DIR)/'data'/'stock_golden_maps')
        done=subprocess.run([str(python),'-B','-X','utf8',str(worker)],input=json.dumps(dict(request,cache_dir=cache_dir)),
            capture_output=True,text=True,encoding='utf-8',timeout=timeout,
            env={**os.environ,'STARGAZER_PROJECT_ROOT':str(project),'OMP_NUM_THREADS':'1'},
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        result=json.loads(done.stdout)
        if done.returncode:raise ValueError('WORKER_EXIT')
        return result
    except subprocess.TimeoutExpired:
        return dict(status='UNAVAILABLE',reason='本地黄金地图计算超时，请稍后重试',plan_changed=False)
    except (OSError,ValueError):
        return dict(status='UNAVAILABLE',reason='LOCAL_GOLDEN_WORKER_UNAVAILABLE',plan_changed=False)


def stock_golden_levels(code):
    check_code(code)
    return dict(_invoke_map(dict(code=code),40),code=code)


def stock_golden_maps(codes):
    for code in codes:
        check_code(code)
    result=_invoke_map(dict(codes=codes),48)
    return result.get('maps') or {code:dict(result,code=code) for code in codes}


def _compute_batch(request):
    codes=request['codes']
    if not isinstance(codes,list) or not 1<=len(codes)<=5:
        raise ValueError('GOLDEN_BATCH_SIZE')
    binding=_verified_fingerprint(_project_risk())
    maps={}
    for code in dict.fromkeys(codes):
        try:
            maps[code]=compute(dict(request,code=code),verified_fingerprint=binding)
        except Exception as error:
            maps[code]=dict(code=code,status='UNAVAILABLE',reason=type(error).__name__+':'+str(error)[:160])
    return dict(maps=maps)


def render_stock_golden_map(result, complete=False):
    from strong_pool_display_v1 import nearby_observation_zones
    code = result['code']
    if not result.get('reference_close'):
        return f"{code} 黄金地图暂不可用。{result.get('reason') or result.get('status') or ''}"
    close = result['reference_close']
    mode = '本地缓存' if result.get('source_mode') == 'LOCAL_MAP_CACHE' else '本次计算'
    lines = [f"**{code} 黄金分割地图** · {result['data_date']} · {mode} · 收盘参考 {close:.2f}"]
    if result.get('data_date') != result.get('requested_data_date'):
        lines.append(f"数据截至 {result['data_date']}，最新完整日线待更新。")
    if result.get('source', {}).get('kind') == 'TDX_LOCAL_RAW_DAILY_MAP_ONLY':
        lines.append('用通达信本地日线核算近期地图，仅供观察。')
    confirmed = result.get('confirmed_bands') or []
    zones = [{'node_lower': band['lower'], 'lower': band['lower'], 'upper': band['upper']}
             for band in confirmed]
    nearby = nearby_observation_zones(zones, close)
    if nearby:
        lines.extend(f"- 下方第 {i} 档 {lower:.4f}–{upper:.4f}，节点距参考价 {node / close - 1:+.1%}"
                     for i, (node, lower, upper) in enumerate(nearby, 1))
    else:
        lines.append('参考价附近暂无已确认的下方黄金档。')
    if complete and confirmed:
        lines.append('已确认地图档位  ' + '、'.join(f"{b['lower']:.4f}–{b['upper']:.4f}" for b in confirmed))
    rule_zones = result.get('node_zones') or []
    if rule_zones:
        shown = rule_zones if complete else rule_zones[:2]
        lines.append('规则观察区  ' + '、'.join(
            f"{b['zone_lower']:.4f}–{b['zone_upper']:.4f}" for b in shown))
    elif result.get('status') == 'REFERENCE_ONLY_NO_V4_ZONE':
        lines.append('暂无符合 V4 规则的入场观察区。')
    lines.append('进场条件仍需核验。')
    return '\n\n'.join(lines)


if __name__=='__main__':
    try:
        request=json.load(sys.stdin)
        value=_compute_batch(request) if 'codes' in request else compute(request)
    except Exception as error:value=dict(status='UNAVAILABLE',reason=type(error).__name__+':'+str(error)[:160],plan_changed=False)
    print(json.dumps(value,ensure_ascii=False,allow_nan=False))
