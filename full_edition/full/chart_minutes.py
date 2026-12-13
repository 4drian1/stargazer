"""Read current-session closed minutes using the existing free adapters."""
from datetime import datetime
import json
import math
from threading import RLock
from time import monotonic
from full.structure_facts import INDEX,grid,valid_bar

LOCK=RLock()
ATTEMPTS={}
SYMBOLS=dict(SSE='000001.SH',SZSE='399001.SZ',CYB='399006.SZ',STAR50='000688.SH')


def cache_path(code,day,*,state=None,config=None):
    from rules_lab.paths import STATE
    from full.market_data import cache_scope
    return (state if state is not None else STATE)/'structure_live'/cache_scope(config)/f'{code}_{day}.json'


def index_prefix(code,cutoff,previous_day,previous_close):
    import public_index_feed_v1 as feed
    from full.structure_runtime import stem_for
    stem=stem_for(code)
    symbol=SYMBOLS[code] if code in INDEX else code+'.'+stem[:2].upper()
    feed.QUOTE_SYMBOLS.setdefault(symbol,('sh000688' if code=='STAR50' else stem))
    raw,url,observed=feed.fetch(symbol)
    values=json.loads(raw)
    if not isinstance(values,list) or len(values)>240:
        raise ValueError('PUBLIC_INDEX_SCHEMA')
    previous=[float(r['close']) for r in values if r['day']==datetime.strptime(str(previous_day)+'150000','%Y%m%d%H%M%S').strftime('%Y-%m-%d %H:%M:%S')]
    if len(previous)!=1 or abs(previous[0]-previous_close)>.011:
        raise ValueError('PUBLIC_INDEX_PREVIOUS_CLOSE_BASIS_MISMATCH')
    day_text=datetime.strptime(str(cutoff//1000000),'%Y%m%d').date().isoformat()
    labels=[int(datetime.strptime(r['day'],'%Y-%m-%d %H:%M:%S').strftime('%Y%m%d%H%M%S')) for r in values if r['day'].startswith(day_text)]
    confirmed,_=feed.watermark(labels,observed)
    if confirmed<cutoff:
        raise ValueError('PUBLIC_INDEX_WAIT_NEXT_INTERVAL')
    rows=[]
    day=cutoff//1000000
    for r in values:
        ts=int(datetime.strptime(r['day'],'%Y-%m-%d %H:%M:%S').strftime('%Y%m%d%H%M%S'))
        if ts//1000000!=day or ts>cutoff:
            continue
        bar=dict(ts=ts,**{k:float(r[k]) for k in ('open','high','low','close')},volume=None,amount=None,
                 complete=True,activity_verified=False)
        if code not in INDEX:
            volume,amount=float(r['volume']),float(r['amount'])
            if not all(math.isfinite(v) and v>=0 for v in (volume,amount)) or (volume==0)!=(amount==0) or (volume and not bar['low']*.99<=amount/volume<=bar['high']*1.01):
                raise ValueError('PUBLIC_STOCK_VOLUME_BASIS_UNRESOLVED')
            bar.update(volume=volume,amount=amount,activity_verified=True)
        elif r.get('volume') is not None:
            volume=float(r['volume'])
            if math.isfinite(volume) and volume>=0:
                bar.update(volume=volume,volume_unit='PUBLIC_INDEX_RAW_UNVERIFIED')
        if not valid_bar(bar):raise ValueError('PUBLIC_INDEX_OHLC')
        rows.append(bar)
    if [b['ts'] for b in rows]!=[t for t in grid(day) if t<=cutoff]:
        raise ValueError('PUBLIC_INDEX_COMPLETE_PREFIX_MISSING')
    return rows


def refresh(code,cutoff,daily,local,*,source_scope=None):
    from full.strong_pool import ZONE
    from full.structure_runtime import source_config
    now=datetime.now(ZONE)
    config=source_config()
    if cutoff//1000000!=int(now.strftime('%Y%m%d')) or config.get('source')!='tdx':
        return dict(status='LOCAL_HISTORY',reason='历史截止仅使用已保存的分钟数据')
    from full.market_data import cache_scope
    scope=cache_scope(config)
    if source_scope is not None and scope!=source_scope:
        return dict(status='MISSING',error='SOURCE_CHANGED',reason='数据源已切换，请重新读取行情')
    ends=[t for t in grid(cutoff//1000000) if t<=cutoff]
    if not ends:return dict(status='BEFORE_FIRST_CLOSE',reason='当日首根5分钟K尚未收盘')
    end=ends[-1]
    if [b['ts'] for b in local if b['ts']//1000000==cutoff//1000000]==ends:
        return dict(status='CURRENT',expected_end=end,reason='分钟数据已覆盖请求截止')
    with LOCK:
        key=(code,scope)
        prior_attempt=ATTEMPTS.get(key)
        if prior_attempt and prior_attempt[0]==end and monotonic()-prior_attempt[1]<15:
            return prior_attempt[2]
        result=dict(status='MISSING',expected_end=end,reason='正在读取当日分钟源')
        try:
            previous=[r for r in daily if r['date']<cutoff//1000000]
            if not previous:raise ValueError('PREVIOUS_DAILY_MISSING')
            bars=index_prefix(code,end,previous[-1]['date'],previous[-1]['close'])
            if not all(valid_bar(b) for b in bars):raise ValueError('PUBLIC_MINUTE_INVALID_PRICE')
            from rules_lab.paths import STATE,atomic_write_json
            atomic_write_json(cache_path(code,cutoff//1000000,config=config),dict(
                source='EXISTING_PUBLIC_MINUTE_ADAPTER',observed_at=now.isoformat(),
                time_semantics='PUBLIC_INTERVAL_END_ASSUMPTION_NOT_CERTIFIED',bars=bars))
            result=dict(status='UPDATED',expected_end=end,reason='已读取并校验当日已收盘5分钟K')
        except (OSError,ValueError,KeyError,TypeError) as exc:
            error=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
            reason=('缺少前一交易日日线，分钟价格基准待核验' if error=='PREVIOUS_DAILY_MISSING' else
                    '分钟源与本地前收盘不一致，未混用' if 'BASIS' in error else
                    '当日分钟源尚未补齐已确认5分钟K，稍后重试')
            result=dict(status='MISSING',expected_end=end,reason=reason,error=error)
        ATTEMPTS[key]=(end,monotonic(),result)
        return result
