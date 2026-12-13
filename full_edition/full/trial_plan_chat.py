"""Explicit manual additions use the current rule draft, not the retired Tarot snapshot."""
from copy import deepcopy
from datetime import datetime
import re


def add_codes(message, *, now=None, build_row=None):
    from full import unified_live as unified, strong_pool
    from full.vipdoc_reader import calendar_days
    now=now or datetime.now(strong_pool.ZONE)
    codes=list(dict.fromkeys(re.findall(r'(?<!\d)\d{6}(?!\d)',message)))
    if not codes or not re.search(r'加入|添加|纳入|加到|加进',message):
        return None
    if re.search(r'不要|别|取消|能否|可否|[？?]|吗',message):
        return None
    draft=unified.latest()
    p_day,day=strong_pool._day_pair(now,calendar_days())
    if not draft or (draft['p_day'],draft['day'])!=(p_day,day):
        raise ValueError(f'请先生成数据日{p_day}、观察日{day}的规则草案；不会沿用旧观察日或确认过期计划')
    boards=strong_pool.strong_watch()
    changed=draft['boards']!=boards
    if changed and draft['in_plan']:
        raise ValueError('监控板块已变化，草案已有待确认股票；请重新选股后添加，原草案保留')
    if now>=datetime.strptime(str(day)+'0930','%Y%m%d%H%M').replace(tzinfo=strong_pool.ZONE):
        raise ValueError('已超过该观察日09:30，请重新生成下一观察日草案')
    if len(set(draft['in_plan'])|set(codes))>10:
        raise ValueError('交易计划最多10只，请先调整草案后再添加')
    value={k:deepcopy(v) for k,v in draft.items() if k not in ('id','rejected')}
    if changed:
        value.update(boards=boards,rows=[],in_plan=[],manual_codes=[],constituents={},universe=0,
                     decisions={},model_enabled=False,manual_only=True,created_at=now.isoformat(),
                     previous_draft_id=draft['id'])
    lookup={row['code']:row for row in value['rows']}
    for code in codes:
        if code not in lookup:
            row=(build_row or manual_row)(code,value)
            value['rows'].append(row);lookup[code]=row
        if code in value['in_plan']:
            continue
        value['in_plan'].append(code)
        value.setdefault('manual_codes',[]).append(code)
    value['manual_requested_at']=now.isoformat()
    unified.save(value)
    observe=[code for code in codes if not lookup[code]['zones']]
    note=('其中'+ '、'.join(observe)+'没有合格强共振观察区，列为“仅观察、不执行”，不会挂接规则触发；' if observe else '')
    prefix='监控板块已变化，已从空的自动草案新建人工草案，原草案保留。' if changed else ''
    return dict(reply=prefix+f'已将{ "、".join(codes)}加入观察日{day}的待确认计划草案。{note}人工选择单独标记，不代表模型准入；请到交易计划核对并确认。',
                draft_id=unified.latest()['id'])


def manual_row(code,draft):
    from full.structure_runtime import read_market
    from full.chart_price_map import execution_zones
    from full.vipdoc_reader import stock_names
    from rules_lab.factors import _atr
    daily,_,_=read_market(code,draft['p_day']*1000000+150000)
    if not daily or daily[-1]['date']!=draft['p_day']:
        raise ValueError(code+'缺少本次数据日的同源日K，无法生成次日观察区')
    close=daily[-1]['close']
    return dict(code=code,name=stock_names().get(code,code),boards=[],reference_close=close,
                atr_ref=_atr(daily),float_mv=None,zones=execution_zones(code,draft['p_day']))
