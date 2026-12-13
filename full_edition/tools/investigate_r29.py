"""Read the reported charts and save diagnostics without touching live records."""
import json
from pathlib import Path
import sys
from collections import Counter

FULL=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(FULL),'D:/stargazer/stargazer_desktop','D:/stargazer/stargazer_ml/v5_hybrid/green_common_profile']
REPORT=FULL/'reports/runtime_fixes_20261201'
REPORT.mkdir(exist_ok=True)
from tools.audit_structure_trial import production
if not (REPORT/'baseline.json').exists():
    (REPORT/'baseline.json').write_text(json.dumps(dict(production=production())),encoding='utf-8')
from full import structure_runtime as runtime,vipdoc_reader,unified_live
old=Path('D:/stargazer/output/stargazer_full_trial_20261201_r28/StargazerFullTest_data/f197e977a5002c54')
config=json.loads((old/'stagazer_r/full_edition/data/source_config.json').read_bytes())
runtime.source_config=lambda:config
vipdoc_reader.vipdoc_root=lambda:Path(config['tdx_path'])
unified_live.ROOT=old/'stagazer_r/full_edition'
runtime.STORE=REPORT/'maps'
from full.structure_facts import draw,strong_positions
from full.chan_core.drawing import CausalDrawing
from full.chart_price_map import build_bands
from golden_ladder_v3 import prior_confirmed_waves,wave_levels
import pandas as pd
from full.structure_facts import independent_groups
results=[]
for code in ('300118','001330','SSE','SZSE','CYB','STAR50'):
    daily,bars,_=runtime.read_market(code,20261201220000)
    if not daily:
        print('missing',code,_,flush=True)
        continue
    bands=build_bands(daily,daily[-1]['date'])
    pos=strong_positions(bands,daily[-1]['close'])
    view=runtime.snapshot(code,20261201220000)
    waves={}
    for stop in [*range(62,len(daily),60),len(daily)]:
        for wave in prior_confirmed_waves(pd.DataFrame(daily[:stop])):
            waves[wave['low_day'],wave['high_day']]=wave
    if code in runtime.INDEX:
        waves={}
        for peak in range(2,len(daily)-2):
            b=daily[peak]
            if b['high']<max(r['high'] for r in daily[peak-2:peak+3]):continue
            lows=[i for i in range(max(2,peak-60),peak) if daily[i]['low']<=min(r['low'] for r in daily[i-2:i+3])]
            for i in lows:
                a=daily[i]
                if a['low']>=b['high'] or a['low']>min(r['low'] for r in daily[i:peak+1]) or b['high']<max(r['high'] for r in daily[i:peak+1]):continue
                waves[a['date'],b['date']]=dict(low=a['low'],high=b['high'],low_day=a['date'],high_day=b['date'],known_at=daily[peak+2]['date'])
    sources=[dict(w,**p,wave=[w['low_day'],w['high_day']]) for w in waves.values() for p in wave_levels(w['low'],w['high']) if p['kind']!='REBOUND' and (p['kind']!='DOWNSIDE_EXTENSION_FROM_HIGH' or daily[-1]['close']<w['low'])]
    groups=[]
    for s in sorted(sources,key=lambda s:s['price']):
        if not groups or s['price']/groups[-1][0]['price']-1>=.008:groups.append([])
        groups[-1].append(s)
    extended=strong_positions([dict(lower=g[0]['price'],upper=g[-1]['price'],sources=g) for g in groups],daily[-1]['close'])
    print('extended',code,'waves',len(waves),'strong',len(extended['bands']),'pressure',None if not extended['pressure'] else (extended['pressure']['lower'],extended['pressure']['upper']),flush=True)
    results.append(dict(code=code,daily=len(daily),close=daily[-1]['close'],bands=len(bands),
        strong=len(pos['bands']),support=pos['support'],pressure=pos['pressure'],
        existing_pressure=view['positions']['pressure'],existing_strong=len(view['positions']['bands'])))
(REPORT/'bands_before.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps([{k:r[k] for k in ('code','daily','close','bands','strong','existing_strong')}|dict(pressure=bool(r['pressure'])) for r in results]),flush=True)
daily,bars,_=runtime.read_market('002275',20261201220000)
clock=CausalDrawing();events=[]
for bar in bars:
    step=clock.push(bar)
    if step.get('pen_decision')=='UNRESOLVED_ANCHOR_BROKEN':
        events.append(dict(at=bar['ts'],old_points=previous,mark=step['confirmed_fractal'],chain=clock.chain))
    previous=[dict(p) for p in clock.points]
view=draw(bars,20261201220000,calendar=vipdoc_reader.calendar_days())
(REPORT/'center_before.json').write_text(json.dumps(dict(resets=events,view=view),ensure_ascii=False,indent=2),encoding='utf-8')
print('center',len(view['centers']),'segments',len(view['segments']),'pens',len(view['pens']),'reseed',len(events),flush=True)
for e in events[:5]:print(json.dumps(e),flush=True)
