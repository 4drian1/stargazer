"""Price-only first touch and optional independently computed indicator facts."""
from datetime import datetime
import json
import sys

from full import vipdoc_reader as tdx  # exposes the project's existing readers
from rules_lab.paths import ROOT
from push_compact_v1 import strong_touch, indicator_lines
from index_map_layers_v1 import next_lower_band
from strong_sector_watch_v1 import candidate_events


def make_event(row, quote, observed, boards, source):
    # Older local pools already applied the ATR tolerance but omitted the metadata.
    bands = [dict(b,primary=bool(b.get('primary')),source_waves=int(b.get('source_waves') or 0),
                  tolerance_basis=b.get('tolerance_basis') or '0.2_PREVIOUS_DAILY_ATR') for b in row['positions']]
    event = candidate_events(dict(row,pool=row.get('pool') or 'MONITOR',positions=bands),
                             quote,int(observed.strftime('%Y%m%d')),int(quote['time']))
    if not event or event[0]['kind']!='STRONG_STOCK':
        return None
    band = event[0]['band']
    lo,hi = band['lower'],band['upper']
    following = next_lower_band(bands,min(lo,quote['price']))
    return dict(code=row['code'],name=row.get('name') or quote.get('name'),price=quote['price'],
                at=quote['time'],observed_at=observed.isoformat(timespec='seconds'),lower=lo,upper=hi,
                next_band={k:following[k] for k in ('lower','upper')} if following else None,
                priority='P1' if band['primary'] else 'P2',boards=boards,kind='STRONG_ZONE_TOUCH',source=source,
                quote=quote,delivery='PENDING',indicator_status='PENDING',attempts=0)


def first_card(event):
    if event.get('kind', '').startswith('STRUCTURE_'):
        if event['kind'] == 'STRUCTURE_INDEX_RISK':
            return dict(title=event['code']+' · 大盘结构风险',
                        body=f"{event['period']}分钟顶分型；端点{event['endpoint_at']}；确认{event['at']}\n"
                             f"黄金压力{event['lower']:.4f}—{event['upper']:.4f}\n{event['note']}",
                        includes_indicators=False)
        names = dict(STRUCTURE_OBSERVATION='可能形成买点，留意观察', STRUCTURE_FIRST_TRIAL='一买试探',
                     STRUCTURE_BUY_POINT='二买策略回踩买点', STRUCTURE_INVALIDATED='本轮结构失效')
        title = event['code'] + ' ' + (event.get('name') or '') + ' · ' + names.get(event['kind'], '结构更新')
        fifteen = event.get('periods', {}).get('15', {})
        qualification = event.get('daily_qualification') or {}
        lines = [title, f"确认时刻：{event['at']}；端点：{event.get('endpoint_at') or '见结构记录'}",
                 f"确认价：{event['price']:.4f}；确认时：{event['note'].replace('当前', '')}",
                 f"最新报价：{event.get('current_price', event['price']):.4f}；"
                 + ('当前在冻结黄金带内' if event.get('current_in_band', event['in_band']) else '当前不在黄金带内'),
                 f"触发方式：{event.get('method') or '首底观察'}；规则：{event['rule_ref']}",
                 '用户策略名称，非已认证正式缠论趋势背驰一买。',
                 '日线：'+('近似底部候选，非已认证日线底分型' if qualification.get('candidate') else '已收盘底分型资格'),
                 '1分钟：未接入/缺数；5分钟：已收盘；15分钟截至：'+str(fifteen.get('last_at') or '缺数')+'，仅辅助证据。',
                 '实际执行仍需核对当前绿盘及冻结黄金带，不追旧提醒价。']
        return dict(title=title, body='\n'.join(lines), includes_indicators=False)
    indicator = event.get('indicator') or {}
    card = strong_touch(dict(code=event['code'],name=event['name'],board='、'.join(event['boards']),
                            touch_quote_at=event['at'],level_lower=event['lower'],level_upper=event['upper'],
                            price=event['price'],priority_label=event['priority'],recorded_touch=True,
                            next_lower_band=event['next_band'],period_pairs=indicator.get('periods')))
    body = card['body']
    if event.get('rule_ref'):
        body += f"\n来源：{event['source']} · {event['rule_ref']}\n条件：{event['condition']}"
    return dict(title=f"Stargazer 完整版 · {event['code']} {card['title']}",body=body,
                includes_indicators=bool(indicator.get('periods')))


def supplement_card(event):
    indicator = event['indicator']
    ratio = indicator.get('volume_ratio')
    lines = [f"【触价补充 · {event['code']}】",'首次触价时间: '+event['observed_at'],
             *indicator_lines({'period_pairs':indicator['periods']}),
             '量能比率: '+(f'{ratio:.2f}' if ratio is not None else '待核')]
    return dict(title=f"Stargazer 完整版 · 触价补充 · {event['code']}",body='\n'.join(lines))


def _valid_volume(row):
    v,a = row['raw_volume'],row['amount']
    return (v==a==0) or (v>0 and row['low']*.99<=a/v<=row['high']*1.01)


def _five(native):
    return [dict(day=r['day'],t=r['ts']%1000000,complete=True,nominal_end=r['ts'],volume=r['raw_volume'],
                 **{k:r[k] for k in ('open','high','low','close')}) for r in native]


def _live_five(minutes, quote, day, cutoff):
    from tdx_native_reader_v1 import grid_5min
    groups = {}
    grid = grid_5min(day)
    latest = minutes[-1]['date']
    for r in minutes:
        stamp = r['date']
        end = next(ts for ts in grid if ts>=stamp)
        groups.setdefault(end,[]).append(r)
    if any(end<cutoff and end>latest for end in grid):
        raise ValueError('LIVE_5M_PREFIX_NOT_READY')
    next_end = next((end for end in grid if end>=cutoff),None)
    if next_end and (next_end>cutoff or latest<cutoff):
        price = quote['price']
        groups.setdefault(next_end,[]).append(dict(date=cutoff,open=price,high=price,low=price,close=price,volume=0))
    return [dict(day=day,t=min(end,cutoff)%1000000,nominal_end=end,complete=end<=latest,
                 open=group[0]['open'],high=max(r['high'] for r in group),low=min(r['low'] for r in group),
                 close=group[-1]['close'],volume=sum(r['volume'] for r in group) if end<=latest else None)
            for end,group in groups.items()]


def compute_indicators(event):
    from tdx_native_reader_v1 import validate_day, grid_5min
    from strong_low_indicators_v1 import pair
    directory = str(ROOT.parents[1]/'stargazer_ml/v5_hybrid/green_common_profile')
    if directory not in sys.path:
        sys.path.append(directory)
    from live_five_preview_v1 import fifteen
    from public_stock_minutes_v1 import fetch,parse

    cutoff = int(event['at'])
    day = cutoff//1000000
    days = [d for d in tdx.calendar_days() if d<day][-20:]
    if not days:
        raise ValueError('CALENDAR_UNAVAILABLE')
    previous = days[-1]
    code = event['code']
    from full.market_data import get_provider
    grouped = {}
    for raw_bar in get_provider().minute_history(code,day*1000000):
        bar=dict(raw_bar,day=raw_bar['ts']//1000000,raw_volume=raw_bar.get('raw_volume',raw_bar.get('volume')))
        if bar['day'] in days:
            grouped.setdefault(bar['day'],[]).append(bar)
    verified = {d:rows for d,rows in grouped.items() if validate_day(rows,d)['eligible']}
    if previous not in verified or abs(verified[previous][-1]['close']-event['quote']['prev'])>.011:
        raise ValueError('PREVIOUS_DAY_5M_UNVERIFIED')
    history = _five([b for d in days[-5:] for b in verified.get(d,[])])
    if get_provider().name!='tdx':
        raise ValueError('当前数据源未提供已核验的盘中分钟供应')
    raw,_url = fetch(code)
    raw_rows = json.loads(raw)
    if not isinstance(raw_rows,list):
        raise ValueError('PUBLIC_STOCK_SCHEMA')
    stamps = [int(datetime.strptime(b['day'],'%Y-%m-%d %H:%M:%S').strftime('%Y%m%d%H%M%S')) for b in raw_rows]
    latest = max((s for s in stamps if s//1000000==day and s<=cutoff),default=0)
    if not latest or (datetime.strptime(str(cutoff),'%Y%m%d%H%M%S')-datetime.strptime(str(latest),'%Y%m%d%H%M%S')).total_seconds()>120:
        raise ValueError('LIVE_MINUTE_PREFIX_NOT_READY')
    current = parse(raw,code,previous,latest,event['quote']['prev'])
    bars = history+_live_five(current,event['quote'],day,cutoff)
    periods = {}
    for period, values in [(5,bars),(15,fifteen(bars))]:
        value = pair(values,previous,day,period)
        if value.get('status')=='KNOWN':
            value.update(provisional=any(b['day']==day and not b.get('complete',True) for b in values))
            periods[str(period)] = value
    if not periods:
        raise ValueError('INDICATORS_NOT_READY')
    ratio = None
    slots = [ts for ts in grid_5min(day) if ts<=latest]
    if len(verified)==20 and slots:
        upto = len(slots)
        samples = [r for d in days for r in verified[d][:upto]]
        if all(_valid_volume(r) for r in samples):
            mean = sum(r['raw_volume'] for r in samples)/20
            if mean>0:
                ratio = sum(r['volume'] for r in current if r['date']<=slots[-1])/mean
    return {'periods':periods,'volume_ratio':ratio,'cutoff':cutoff,'minute_last':latest}
