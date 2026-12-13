"""Deterministic, immutable chart attachments generated from structural snapshots."""
from datetime import datetime
from html import escape
import re

from rules_lab.paths import STATE, REPORTS, atomic_write_json, atomic_write_bytes, canonical_sha


def chart(code, period='5m', cutoff=None, layers=None, count=120):
    from full.structure_runtime import snapshot
    from full.strong_pool import ZONE
    now = int(datetime.now(ZONE).strftime('%Y%m%d%H%M%S'))
    at = int(cutoff or now)
    if at>now or not re.fullmatch(r'\d{6}|SSE|SZSE|CYB|STAR50',str(code)):
        raise ValueError('股票代码或截止时间无效')
    if period not in ('1d','5m') or type(count) is not int or not 20<=count<=600:
        raise ValueError('周期或显示根数无效')
    layers = list(dict.fromkeys(['fractals','pens','segments','center','golden'] if layers is None else layers))
    if set(layers)-{'fractals','pens','segments','center','golden'}:
        raise ValueError('未知图层')
    s = snapshot(code,at)
    all_bars = s['daily_bars'] if period=='1d' else s['minute_bars']
    bars = all_bars[-count:]
    if not bars:
        raise ValueError('所选周期没有可用K线')
    structure = s['daily_structure'] if period=='1d' else s['structure']
    width,height,left,right,top,bottom = 1200,700,50,1100,100,520
    high,low = max(b['high'] for b in bars),min(b['low'] for b in bars)
    span = high-low or high*.01
    hi,lo = high+span*.08,low-span*.08
    y = lambda v:top+(hi-v)/(hi-lo)*(bottom-top)
    x = lambda i:left+(i+.5)*(right-left)/len(bars)
    indices = {b['ts']:i for i,b in enumerate(bars)}
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="#0b0e0f"/>']
    def text(value,xx,yy,color='#c9c9c9',size=15):
        parts.append(f'<text x="{xx}" y="{yy}" fill="{color}" font-size="{size}" font-family="sans-serif">{escape(str(value))}</text>')
    def line(x1,y1,x2,y2,color,stroke=1,dash=''):
        parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{stroke}" stroke-dasharray="{dash}"/>')
    text(f'Stargazer · {code} · {period}',left,32,'#eea25c',23)
    text(f'请求截止 {at} · 数据截至 {bars[-1]["ts"]} · 冻结日 {s["map"].get("asof")}',left,61)
    text('笔和线段实线已确认、虚线待确认；分型可见与封定时间见证据。日K可显示5分钟中枢参照。',left,83,size=12)
    for i in range(6):
        price = lo+(hi-lo)*i/5
        line(left,y(price),right,y(price),'#303638')
        text(f'{price:.3f}',right+10,y(price)+5,size=13)
    parts.append(f'<defs><clipPath id="price-clip"><rect x="{left}" y="{top}" width="{right-left}" height="{bottom-top}"/></clipPath></defs><g clip-path="url(#price-clip)">')
    def band(lower,upper,color,label):
        if upper<lo or lower>hi:
            return
        lower,upper=max(lower,lo),min(upper,hi)
        parts.append(f'<rect data-auto-layer="golden" x="{left}" y="{y(upper)}" width="{right-left}" height="{max(1,y(lower)-y(upper))}" fill="{color}" fill-opacity=".07"/>')
        for value in set((lower,upper)):
            line(left,y(value),right,y(value),color)
        text(label,left+5,y(upper)-3,color,12)
    if 'golden' in layers:
        for z in s['positions']['bands']:
            band(z['lower'],z['upper'],'#e4a042','黄金强共振')
    if 'center' in layers:
        for c in structure.get('centers',[]):
            end=c.get('display_end_at') or c['end_at']
            if c['start_at']>bars[-1]['ts'] or end<bars[0]['ts']:continue
            a=next((i for i,b in enumerate(bars) if b['ts']>=c['start_at']),len(bars)-1)
            b=next((i for i,b in enumerate(bars) if b['ts']>=end),len(bars)-1)
            a,b=max(left,x(a)-(right-left)/len(bars)/2),min(right,x(b)+(right-left)/len(bars)/2)
            parts.append(f'<rect data-auto-layer="center" x="{a}" y="{y(c["zg"])}" width="{max(1,b-a)}" height="{max(1,y(c["zd"])-y(c["zg"]))}" fill="#7799df" fill-opacity=".08" stroke="#7799df"/>')
        if period=='1d' and s['map'].get('center'):
            c=s['map']['center']
            for value in (c['zd'],c['zg']):line(left,y(value),right,y(value),'#7799df',1,'5 5')
    for i,b in enumerate(bars):
        color = '#e6786e' if b['close']>=b['open'] else '#5fb49a'
        line(x(i),y(b['high']),x(i),y(b['low']),color)
        parts.append(f'<rect x="{x(i)-3}" y="{y(max(b["open"],b["close"]))}" width="6" height="{max(1,abs(y(b["open"])-y(b["close"])))}" fill="{color}"/>')
    for key,color in [('pens','#efac62'),('segments','#d19bed')]:
        if key not in layers:
            continue
        lookup={b['ts']:i for i,b in enumerate(all_bars)}
        for p in [*structure.get(key,[]),*(structure.get('pending_pens',[]) if key=='pens' else structure.get('pending_segments',[]))]:
            if p['end_at']<bars[0]['ts'] or p['start_at']>bars[-1]['ts']:continue
            a,b=lookup.get(p['start_at']),lookup.get(p['end_at'])
            if a is None or b is None or b<=a:continue
            offset=len(all_bars)-len(bars);first,last=max(a,offset),min(b,len(all_bars)-1)
            value=lambda i:p['start_price']+(p['end_price']-p['start_price'])*(i-a)/(b-a)
            line(x(first-offset),y(value(first)),x(last-offset),y(value(last)),color,2,'' if p.get('confirmed') else '6 4')
    if 'fractals' in layers:
        for f in structure.get('fractals',[]):
            if f['extreme_at'] in indices:
                b=bars[indices[f['extreme_at']]]
                text('▲' if f['side']=='BOTTOM' else '▼',x(indices[f['extreme_at']])-6,
                     y(b['low'])+16 if f['side']=='BOTTOM' else y(b['high'])-6,'#edac55',12)
    parts.append('</g>')
    volumes = [b.get('volume') for b in bars]
    maximum = max([v for v in volumes if isinstance(v,(int,float))]+[1]) or 1
    text('成交量 · 原始数据单位',left,552,size=12)
    for i,b in enumerate(bars):
        v=b.get('volume')
        if isinstance(v,(int,float)):
            h=v/maximum*75
            parts.append(f'<rect x="{x(i)-3}" y="{637-h}" width="6" height="{h}" fill="{"#e6786e" if b["close"]>=b["open"] else "#5fb49a"}"/>')
    text(bars[0]['ts'],left,662,size=12);text(bars[-1]['ts'],right-130,662,size=12)
    if not structure.get('centers'):
        text('本周期尚无已确认中枢；待确认状态保存在证据中。',left,686,'#e6bb82',12)
    parts.append('</svg>')
    metadata=dict(code=code,period=period,cutoff=at,data_through=bars[-1]['ts'],layers=layers,
                  snapshot_sha=s['sha256'],source=s['source'],pending=structure.get('pending'),
                  visible_fractals=[f for f in structure.get('fractals',[]) if f['extreme_at'] in indices],
                  pending_pens=structure.get('pending_pens',[]),
                  confirmed_centers=len(structure.get('centers',[])),count=len(bars))
    svg=''.join(parts).encode('utf8')
    ident=canonical_sha(dict(metadata=metadata,svg=svg.decode('utf8')))
    folder=STATE/'agent_artifacts'
    atomic_write_bytes(folder/(ident+'.svg'),svg)
    atomic_write_json(folder/(ident+'.json'),metadata)
    summary={k:v for k,v in metadata.items() if k not in ('pending','visible_fractals','pending_pens')}
    return dict(id=ident,**summary,url='/api/trial/artifacts/'+ident+'.svg',
                chat_marker='STARGAZER_ARTIFACT_'+ident)


def install(app):
    from flask import jsonify, request, send_from_directory
    @app.post('/api/trial/charts')
    def create_chart():
        try:
            return jsonify(ok=True,artifact=chart(**(request.get_json(silent=True) or {})))
        except (ValueError,OSError,TypeError,KeyError) as exc:
            return jsonify(ok=False,error=str(exc)),409

    @app.get('/api/trial/artifacts/<name>')
    def artifact_file(name):
        if not re.fullmatch(r'[a-f0-9]{64}\.(svg|json)',name):
            return jsonify(ok=False,error='附件名称无效'),404
        return send_from_directory(STATE/'agent_artifacts',name)

    @app.get('/api/trial/research-report/<ident>')
    def research_report(ident):
        if not re.fullmatch(r'[a-f0-9]{64}',ident):
            return jsonify(ok=False,error='研究编号无效'),404
        return send_from_directory(REPORTS,'cohort_'+ident+'.json')
