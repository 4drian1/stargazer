"""Read-only market adapters and frozen maps for the isolated desktop runtime."""
from datetime import datetime
import json
from threading import RLock

from full.structure_facts import (INDEX, VERSION, aggregate, daily_gaps, daily_qualification, draw, grid,
    independent_groups, ma250, market_for, reference_state, strong_positions, structural_reference, valid_bar)
from rules_lab.paths import STATE, canonical_sha, atomic_write_json, read_json

LOCK = RLock()
STORE = STATE / 'structure_maps'


def source_config():
    from full.webapp import source_config as load
    return load()[1]


def stem_for(code):
    from full.market_data import stem
    return stem(code)


def read_market(code, cutoff):
    from full.market_data import get_provider, stem
    config=source_config()
    provider = get_provider(config)
    value = stem(code)
    day = cutoff//1000000
    daily_warning = None
    daily = provider.daily_rows(value,600,day)
    bars = [b for b in provider.minute_history(value,cutoff)
            if not daily or b['ts']//1000000>=daily[max(0,len(daily)-123)]['date']]
    source = provider.name
    minute_source = provider.name
    from full.chart_minutes import cache_path
    live = cache_path(code,day,state=STATE,config=config)
    if live.is_file() and source=='tdx':
        cached = read_json(live)
        local = {b['ts']:b for b in bars if b['ts']//1000000==day}
        incoming = [b for b in cached['bars'] if b['ts']<=cutoff]
        conflict = any(b['ts'] in local and any(abs(local[b['ts']][k]-b[k])>.011
                       for k in ('open','high','low','close')) for b in incoming)
        if conflict:
            raise ValueError('LOCAL_AND_LIVE_MINUTE_PRICE_CONFLICT')
        merged={b['ts']:b for b in bars}
        for b in incoming:
            old=merged.get(b['ts'])
            merged[b['ts']]=dict(b)
            if old:
                # Matching native bars retain their original activity fields and units.
                for field in ('volume','raw_volume','amount','activity_verified','volume_unit'):
                    if old.get(field) is not None:
                        merged[b['ts']][field]=old[field]
        bars = sorted(merged.values(), key=lambda b:b['ts'])
        if incoming:minute_source=cached.get('source','PUBLIC_MINUTE_CACHE')
    return daily, bars, dict(source=source, symbol=value, daily_warning=daily_warning,
                             daily_root=config.get('tdx_path') if source=='tdx' else None,
                             daily_history_root=config.get('tdx_history_path') if source=='tdx' else None,
                             source_scope=live.parent.name,
                             minute_source=minute_source,one_minute='MISSING', reason='一分钟未接入；不由五分钟伪造')



def index_bands(rows, asof, calendar=()):
    """Use the execution map's confirmed daily anchors and original wave_levels."""
    from full.vendor.golden_ladder_v3 import wave_levels
    past = [r for r in rows if r['date'] <= asof]
    gaps=daily_gaps(past,calendar)
    if gaps:
        past=[r for r in past if r['date']>=gaps[-1]['next']]
    peaks = [i for i in range(max(2, len(past)-60), len(past)-2)
             if past[i]['high'] >= max(r['high'] for r in past[i-2:i+3])]
    sources = []
    for peak in peaks:
        lows = [i for i in range(max(2, peak-60), peak)
                if past[i]['low'] <= min(r['low'] for r in past[i-2:i+3])]
        if not lows:
            continue
        low = min(lows, key=lambda i:past[i]['low'])
        a, b = past[low], past[peak]
        if a['low'] >= b['high']:
            continue
        for level in wave_levels(a['low'], b['high']):
            sources.append(dict(level, wave=[a['date'], b['date']], low_day=a['date'], high_day=b['date'],
                                low=a['low'], high=b['high'], confirmed_at=past[peak+2]['date']))
    groups = []
    for source in sorted(sources, key=lambda s:s['price']):
        if not groups or source['price']/groups[-1][0]['price']-1 >= .008:
            groups.append([])
        groups[-1].append(source)
    return [dict(lower=g[0]['price'], upper=g[-1]['price'], sources=g,
                 independent_groups=independent_groups(g), frozen_day=asof,
                 cluster_basis='EXISTING_GOLDEN_MAP_0.008_MAX_SPAN') for g in groups]


def bound_bands(zones, bands):
    result = []
    for zone in zones:
        node = zone.get('node')
        source = next((b for b in bands if node is not None and abs(b['lower']-node)<1e-5), None)
        result.append(dict(zone, sources=(source or {}).get('sources', zone.get('sources', []))))
    return result


def freeze(code, daily, bars, cutoff, zones=None, *, scheduled=False):
    """Create once from completed prior data; later source revisions do not move a map."""
    current_day = cutoff//1000000
    past = [r for r in daily if r['date']*1000000+150000 <= cutoff and valid_bar(r)]
    # Today's intraday map always uses the preceding completed session.
    prior = [r for r in past if r['date'] < current_day]
    if not prior:
        return dict(status='NO_COMPLETED_PRIOR_DAILY', code=code, bands=[], center=None)
    asof = prior[-1]['date']
    frozen_at = asof*1000000+150000
    from full.market_data import cache_scope
    scope=cache_scope()
    path = (STORE/scope if scope else STORE) / 'continuous_input_v2' / code / f'{asof}.json'
    with LOCK:
        if path.is_file():
            result = read_json(path)
            if zones is not None:
                result = dict(result, bands=bound_bands(zones,result['bands']), band_source='FROZEN_RULE_BINDING')
            return result
        history = [b for b in bars if b['ts'] <= frozen_at]
        from full.vipdoc_reader import calendar_days
        structure = draw(history, frozen_at, calendar=calendar_days())
        centers = structure['centers']
        # CARRY_FILTER retains prior references; never choose by price or returns.
        center = max(centers, key=lambda c:(c['known_at'], c['end_at']), default=None)
        active = bool(center and center['chain_key'] == structure['current_chain']
                      and not center.get('extension_ended_at'))
        if code in INDEX:
            bands = index_bands(prior, asof,calendar_days())
        else:
            from strong_pullback_policy_v1 import build_map
            gaps=daily_gaps(prior,calendar_days())
            continuous=[r for r in prior if not gaps or r['date']>=gaps[-1]['next']]
            bands = build_map(continuous, asof) if len(continuous) >= 60 else []
        result = dict(version=VERSION, status='FROZEN', code=code, asof=asof, frozen_at=frozen_at,
                      recorded_at=datetime.now().isoformat(timespec='seconds'),
                      reconstruction=not scheduled, previous_close=prior[-1]['close'],
                      daily=daily_qualification(prior, frozen_at,calendar_days()), bands=bands, center=center,
                      active_center=active, decomposition='CARRY_FILTER',
                      pending=structure['pending'], source_sha=canonical_sha(dict(daily=prior, minutes=history)))
        result['daily']['structural_reference'] = structural_reference(prior, history, structure, frozen_at,calendar_days())
        result['sha256'] = canonical_sha(result)
        atomic_write_json(path, result)
    return dict(result, bands=bound_bands(zones,result['bands']), band_source='FROZEN_RULE_BINDING') if zones is not None else result


def chart_daily_history(complete_daily,source,cutoff):
    """Extra MA warmup belongs only to the chart, never to the frozen strategy map."""
    if len(complete_daily)<250 or not source.get('symbol'):
        return complete_daily
    from full.market_data import get_provider
    try:
        history=get_provider().daily_rows(source['symbol'],851,cutoff//1000000)
        rows=[dict(r,ts=r['date']*1000000+150000) for r in history if r['date']*1000000+150000<=cutoff][-850:]
        if [r['ts'] for r in rows]!=sorted({r['ts'] for r in rows}) or any(not valid_bar(r) for r in rows):
            return complete_daily
        closes={r['ts']:r['close'] for r in rows}
        if any(r['ts'] not in closes or abs(closes[r['ts']]-r['close'])>1e-8 for r in complete_daily):
            return complete_daily
        for row in rows:datetime.strptime(str(row['ts']),'%Y%m%d%H%M%S')
        from full.vipdoc_reader import calendar_days
        gaps={g['next'] for g in daily_gaps(rows,calendar_days())}
        return [dict(ts=r['ts'],close=r['close'],gap_before=r['ts']//1000000 in gaps) for r in rows]
    except (OSError,ValueError):
        return complete_daily


def snapshot(code, cutoff, zones=None, *, refresh=False):
    from full.vipdoc_reader import calendar_days
    calendar = calendar_days()
    map_cutoff=cutoff
    following=next((d for d in calendar if d>cutoff//1000000),None)
    if cutoff%1000000>=150000 and following:
        map_cutoff=following*1000000+92500
    if zones is None and code not in INDEX:
        from full.unified_live import live_targets
        bound = live_targets(map_cutoff//1000000).get(code)
        if bound and int(datetime.fromisoformat(bound['rule_binding']['available_at']).strftime('%Y%m%d%H%M%S'))<=cutoff:
            zones = bound['rule_binding']['zones']
    daily, bars, source = read_market(code, cutoff)
    if refresh:
        from full.chart_minutes import refresh as refresh_minutes
        freshness=refresh_minutes(code,cutoff,daily,bars,source_scope=source.get('source_scope'))
        if freshness['status']=='UPDATED':
            daily,bars,source=read_market(code,cutoff)
        source['minute_refresh']=freshness
    mapping = freeze(code, daily, bars, map_cutoff, zones)
    current = draw(bars, cutoff, calendar=calendar)
    fifteen = aggregate(bars, 15, cutoff)
    evidence15 = draw(fifteen, cutoff, period=15, calendar=calendar)
    price = bars[-1]['close'] if bars else daily[-1]['close'] if daily else None
    complete_daily = [dict(r, ts=r['date']*1000000+150000) for r in daily if r['date']*1000000+150000 <= cutoff]
    if complete_daily and (not bars or complete_daily[-1]['ts']>bars[-1]['ts']):
        price=complete_daily[-1]['close']
    from full.strong_pool import ZONE
    now=datetime.now(ZONE)
    live_today=(cutoff//1000000==int(now.strftime('%Y%m%d')) and now.hour<15
                and abs((now-datetime.strptime(str(cutoff),'%Y%m%d%H%M%S').replace(tzinfo=ZONE)).total_seconds())<60)
    forming_daily=[dict(r,ts=cutoff,complete=False,known_at=int(now.strftime('%Y%m%d%H%M%S')))
                   for r in daily if live_today and r['date']==cutoff//1000000]
    if forming_daily:
        price=forming_daily[-1]['close']
    daily_view = draw(complete_daily, cutoff, period=0,calendar=calendar)
    gaps=daily_gaps(complete_daily,calendar)
    break_days={g['next'] for g in gaps}
    complete_daily=[dict(b,gap_before=b['date'] in break_days) for b in complete_daily]
    yearly = ma250(daily, cutoff,calendar)
    frozen_center = mapping.get('center')
    active_now = bool(mapping.get('active_center') and frozen_center and any(
        c['known_at']==frozen_center['known_at'] and c['start_at']==frozen_center['start_at']
        and c['chain_key']==current['current_chain'] and not c.get('extension_ended_at') for c in current['centers']))
    # Rule bindings constrain execution; the chart must retain the full frozen
    # strong-resonance map even when a watch row binds only one local zone.
    chart_mapping = freeze(code, daily, bars, map_cutoff) if zones is not None else mapping
    if mapping.get('asof'):
        from full.chart_price_map import freeze as freeze_chart_map
        with LOCK:
            chart_mapping=freeze_chart_map(code,daily,mapping['asof'],STORE.parent/'chart_price_maps')
    chart_positions=strong_positions(chart_mapping.get('bands', []), price) if price else dict(support=None,pressure=None,inside=[],bands=[])
    yearly['golden_distances'] = [dict(lower=z['lower'], upper=z['upper'],
        distance_to_lower=z['lower']/yearly['value']-1, distance_to_upper=z['upper']/yearly['value']-1)
        for z in chart_positions.get('bands', [])] if yearly['value'] else []
    result = dict(version=VERSION, code=code, market=code if code in INDEX else market_for(code), cutoff=cutoff,
                  source=source, quality=dict(daily_gaps=gaps,daily_missing=not complete_daily,
                    minute_volume_missing=sum(not isinstance(b.get('volume',b.get('raw_volume')),(int,float)) for b in bars[-100:]),
                    minute_volume_total=min(len(bars),100)),
                  data_through=max([b['ts'] for b in bars[-1:]]+[b['ts'] for b in complete_daily[-1:]],default=None),
                  daily_through=complete_daily[-1]['ts'] if complete_daily else None,
                  minute_through=bars[-1]['ts'] if bars else None,
                  price=price, map=mapping, ma250=yearly, daily_bars=complete_daily, forming_daily=forming_daily,
                  chart_daily_ma_history=chart_daily_history(complete_daily,source,cutoff),
                  minute_bars=bars, daily_structure=daily_view, structure=current,
                  periods={'1':dict(status='MISSING', reason=source['reason']) if source['one_minute']=='MISSING' else {},
                           '5':dict(status=current['status'], last_at=current['last_at']),
                           '15':dict(status=evidence15['status'], last_at=evidence15['last_at'],
                                     auxiliary_only=True, fractals=evidence15['fractals'])},
                  chart_map={k:chart_mapping.get(k) for k in ('version','asof','scope','source','sha256','history_sessions','history_from')},
                  positions=chart_positions,
                  reference=reference_state(mapping.get('center'), price, active=active_now) if price else {})
    result['sha256'] = canonical_sha(result)
    return result


def strategy_tape(row, view, history_reader=None):
    """One causal prefix per closed bar; no future quote is used for old signals."""
    from full.unified_live import _factors_for_quote, _history_bars, _minute_fields, _QUOTE_ONLY
    from rules_lab.interpreter import evaluate
    binding = row['rule_binding']
    cutoff = view['cutoff']
    frozen_time = int(datetime.fromisoformat(binding['available_at']).strftime('%Y%m%d%H%M%S'))
    qualification = view['map'].get('daily', {})
    marks = view['structure']['fractals']
    sequences = []
    for bar in view['minute_bars']:
        at = bar['ts']
        if at < max(frozen_time, binding['day']*1000000+93000) or at//1000000 != cutoff//1000000:
            continue
        bottom = next((m for m in marks if m['known_at']==at and m['side']=='BOTTOM'), None)
        top = max((m for m in marks if m['known_at']<=at and m['side']=='TOP'), key=lambda m:m['known_at'], default=None)
        bottom = {k:v for k,v in bottom.items() if k != 'sealed_at'} if bottom else None
        top = {k:v for k,v in top.items() if k != 'sealed_at'} if top else None
        # Deterministic rule interpreter is shared with preview and replay.
        z = next((z for z in binding['zones'] if z['lower']<=bar['close']<=z['upper']), binding['zones'][0])
        fake_quote = dict(price=bar['close'], prev=view['map']['previous_close'], time=str(at))
        history = [b for b in view['minute_bars'] if b['ts']<=at and b['ts']//1000000==at//1000000]
        fields = _minute_fields(binding['rule']['trigger'])
        histories = (history_reader or _history_bars)(row['code'], at//1000000) if fields - _QUOTE_ONLY else []
        env = _factors_for_quote(row, fake_quote, z, history, histories)
        env['price_in_zone'] = int(any(z['lower']<=bar['close']<=z['upper'] for z in binding['zones']))
        facts = dict(code=row['code'], version=VERSION, cutoff=at, rule_ref=binding['rule_ref'],
                     previous_close=view['map']['previous_close'], zones=binding['zones'],
                     qualification=qualification.get('qualification'), historical_low=qualification.get('historical_low'),
                     structural_reference=qualification.get('structural_reference'),
                     bottom=bottom, top=top, market=view['market'], map_sha=view['map'].get('sha256'),
                     gap_before=max((r['at'] for r in view['structure']['resets'] if r['at']<=at), default=None),
                     rule_allowed=evaluate(binding['rule']['trigger'], env).verdict=='TRUE', trigger_values=env,
                     periods=view['periods'])
        # Period evidence is cut separately; do not copy the latest 15m marks backward.
        facts['periods'] = {'1':view['periods']['1'], '5':dict(status='KNOWN', last_at=at),
                            '15':dict(status='AUXILIARY_ONLY', last_at=max((b['ts'] for b in aggregate(history, 15, at)), default=None),
                                      fractals=[{k:v for k,v in m.items() if k!='sealed_at'} for m in view['periods'].get('15', {}).get('fractals', [])
                                                if m['known_at']<=at][-4:])}
        facts['sha256'] = canonical_sha(facts)
        sequences.append((bar, facts))
    return sequences


def signal_facts(row, quote, now, snapshot_reader=snapshot):
    from full.pullback_state import advance
    if now is not None and snapshot_reader is snapshot and int(quote['time'])//1000000==int(now.strftime('%Y%m%d')):
        refresh_live(row['code'], quote)
    view = snapshot_reader(row['code'], int(quote['time']), zones=row['rule_binding']['zones'])
    return view, advance(row['code'], strategy_tape(row, view))


def refresh_live(code, quote):
    """Reuse the existing free minute adapter; only the candidate cache is writable."""
    if source_config().get('source') != 'tdx':
        return
    from full.unified_live import _current_bars
    day = int(quote['time'])//1000000
    ends = [t for t in grid(day) if t <= int(quote['time'])]
    if not ends:
        return
    daily, _, _ = read_market(code, int(quote['time']))
    prior = [r for r in daily if r['date']<day]
    if not prior or abs(prior[-1]['close']-quote['prev'])>.011:
        raise ValueError('LIVE_PREVIOUS_CLOSE_UNVERIFIED')
    bars = _current_bars(code, ends[-1], quote['prev'])
    if [b['ts'] for b in bars] != ends or not all(valid_bar(b) for b in bars):
        raise ValueError('LIVE_CLOSED_5M_PREFIX_UNVERIFIED')
    atomic_write_json(STATE/'structure_live'/f'{code}_{day}.json', dict(
        source='EXISTING_PUBLIC_STOCK_MINUTE_ADAPTER', previous_close=quote['prev'],
        quote_time=quote['time'], bars=bars))


def freeze_after_close(now):
    """Persist tomorrow's map only when today's complete source day is available."""
    if now.hour < 15:
        return
    from full.vipdoc_reader import calendar_days
    from full.unified_live import live_targets
    today = int(now.strftime('%Y%m%d'))
    calendar = calendar_days()
    if today not in calendar:
        return
    following = next((d for d in calendar if d>today), None)
    if not following:
        return
    for code in dict.fromkeys(list(INDEX)+list(live_targets(today))+list(live_targets(following))):
        if (STORE/code/f'{today}.json').exists():
            continue
        try:
            daily,bars,_ = read_market(code,today*1000000+150000)
            if daily and daily[-1]['date']==today:
                freeze(code,daily,bars,following*1000000+92500,scheduled=True)
        except (OSError,ValueError,KeyError,TypeError):
            continue


def install_routes(app):
    from flask import jsonify, request, send_from_directory
    import re
    from full.strong_pool import ZONE
    from rules_lab.paths import ROOT

    @app.get('/api/structure/snapshot')
    def api_structure_snapshot():
        code = request.args.get('code', 'SSE')
        if code not in INDEX and not re.fullmatch(r'\d{6}', code):
            return jsonify(ok=False, error='无效股票或指数代码'), 400
        try:
            cutoff = int(request.args.get('cutoff') or datetime.now(ZONE).strftime('%Y%m%d%H%M%S'))
            datetime.strptime(str(cutoff), '%Y%m%d%H%M%S')
            if cutoff>int(datetime.now(ZONE).strftime('%Y%m%d%H%M%S')):
                return jsonify(ok=False,error='FUTURE_CUTOFF_NOT_AVAILABLE',reason='截止时间晚于当前北京时间，请选择已发生的时刻'),400
            return jsonify(ok=True,snapshot=snapshot(code,cutoff,refresh=request.args.get('refresh')=='1'))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return jsonify(ok=False, error=type(exc).__name__, reason='行情或结构证据不足'), 409

    @app.get('/api/structure/events')
    def api_structure_events():
        from full.pullback_state import STORE as event_store
        code = request.args.get('code', '')
        if not re.fullmatch(r'\d{6}', code):
            return jsonify(ok=False, error='请输入六位股票代码'), 400
        file = event_store/(code+'.json')
        return jsonify(ok=True, book=read_json(file) if file.exists() else dict(state={}, events={}, facts={}))

    @app.post('/api/structure/explain')
    def api_structure_explain():
        from full import structure_explainer
        body = request.get_json(silent=True) or {}
        code = body.get('code', '')
        if code not in INDEX and not re.fullmatch(r'\d{6}', code):
            return jsonify(ok=False, error='无效股票或指数代码'), 400
        if body.get('paid_api') is True:
            return jsonify(ok=False, error='本轮仅离线验收，付费API调用未启用'), 409
        try:
            cutoff = int(body.get('cutoff') or datetime.now(ZONE).strftime('%Y%m%d%H%M%S'))
            return jsonify(ok=True, explanation=structure_explainer.request(snapshot(code, cutoff)))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return jsonify(ok=False, error=type(exc).__name__), 409

    @app.get('/trial-structure.js')
    def structure_script():
        return send_from_directory(ROOT/'full/static', 'structure.js')
