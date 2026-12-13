"""A frozen display map built from the existing confirmed historical wave reader.

Execution bindings and already issued notifications remain immutable. Display
references have their own version because the old map lost prior confirmed peaks.
"""
from pathlib import Path

from full.structure_facts import INDEX, independent_groups
from rules_lab.paths import atomic_write_json,canonical_sha,read_json

VERSION='CONFIRMED_HISTORY_CHART_V3'


def index_waves(rows):
    """Confirmed index swings; each low is checked against its whole upswing."""
    waves=[]
    for peak in range(2,len(rows)-2):
        high=rows[peak]
        if high['high']<max(r['high'] for r in rows[peak-2:peak+3]):continue
        for low in range(max(2,peak-60),peak):
            bottom=rows[low]
            if bottom['low']>min(r['low'] for r in rows[low-2:low+3]):continue
            segment=rows[low:peak+1]
            if (bottom['low']>=high['high'] or bottom['low']>min(r['low'] for r in segment)
                    or high['high']<max(r['high'] for r in segment)):continue
            waves.append(dict(low=bottom['low'],high=high['high'],low_day=bottom['date'],high_day=high['date'],
                              low_confirmed=True,high_confirmed=True,known_at=rows[peak+2]['date']))
    return waves


def build_bands(rows,asof,*,index=False,calendar=()):
    import pandas as pd
    from full.vendor.golden_ladder_v3 import prior_confirmed_waves,wave_levels
    past=[r for r in rows if r['date']<=asof]
    if not past or past[-1]['date']!=asof:
        raise ValueError('CHART_MAP_DATE_NOT_COVERED')
    from full.structure_facts import daily_gaps
    gaps=daily_gaps(past,calendar)
    if gaps:
        past=[r for r in past if r['date']>=gaps[-1]['next']]
    if index:
        waves=index_waves(past)
    else:
        # The upstream reader scans only the last 60 peaks. Read consecutive
        # historical prefixes too; the low-to-peak lookback remains 60 sessions.
        waves={}
        for stop in [*range(62,len(past),60),len(past)]:
            for wave in prior_confirmed_waves(pd.DataFrame(past[:stop])):
                waves[wave['low_day'],wave['high_day']]=wave
        waves=list(waves.values())
    sources=[]
    for wave in waves:
        if wave['known_at']>asof or not (wave['low_confirmed'] and wave['high_confirmed']):
            continue
        for point in wave_levels(wave['low'],wave['high']):
            if point['kind']=='REBOUND':continue
            if point['kind']=='DOWNSIDE_EXTENSION_FROM_HIGH' and past[-1]['close']>=wave['low']:continue
            sources.append(dict(wave,**point,wave=[wave['low_day'],wave['high_day']]))
    groups=[]
    for source in sorted(sources,key=lambda s:s['price']):
        if not groups or source['price']/groups[-1][0]['price']-1>=.008:groups.append([])
        groups[-1].append(source)
    return [dict(lower=g[0]['price'],upper=g[-1]['price'],sources=g,independent_groups=independent_groups(g),
                 frozen_day=asof,cluster_basis='EXISTING_GOLDEN_MAP_0.008_MAX_SPAN') for g in groups]


def freeze(code,rows,asof,store):
    from full.market_data import cache_scope
    scope=cache_scope()
    file=(Path(store)/scope if scope else Path(store))/VERSION/code/(str(asof)+'.json')
    if file.exists():return read_json(file)
    past=[r for r in rows if r['date']<=asof]
    from full.vipdoc_reader import calendar_days
    value=dict(version=VERSION,code=code,asof=asof,bands=build_bands(past,asof,index=code in INDEX,calendar=calendar_days()),
               scope='FROZEN_CHART_REFERENCE_ONLY',source='EXISTING_PRIOR_CONFIRMED_WAVES',
               daily_sha=canonical_sha(past),history_sessions=len(past),history_from=past[0]['date'])
    value['sha256']=canonical_sha(value)
    atomic_write_json(file,value)
    return value


def execution_zones(code,asof):
    """New bindings use the same confirmed strong bands as manual plan additions."""
    from full.structure_runtime import read_market, STORE
    from full.structure_facts import strong_positions
    daily,_,_=read_market(code,asof*1000000+150000)
    if not daily or daily[-1]['date']!=asof:
        raise ValueError(code+'缺少本次数据日的同源日K')
    close=daily[-1]['close']
    mapping=freeze(code,daily,asof,STORE.parent/'chart_price_maps')
    bands=strong_positions(mapping['bands'],close)['bands']
    return [dict(b,node=(b['lower']+b['upper'])/2,reference_map_sha=mapping['sha256'],reference_map_version=mapping['version'])
            for b in sorted(bands,key=lambda b:-b['upper']) if b['upper']<close]
