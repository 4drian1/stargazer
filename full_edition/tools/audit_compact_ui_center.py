"""Inspect actual 002275 input and each structural stage without modifying user state."""
from collections import Counter
import json
from pathlib import Path
import sys

full=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(full),'D:/stargazer/stargazer_desktop']
runtime=Path('D:/stargazer/output/stargazer_full_trial_20261201_r24/StargazerFullTest_data/63e677d8098593eb')
report=full/'reports/compact_ui_center_20261201';report.mkdir(exist_ok=True)
from tools.audit_structure_trial import production
if not (report/'baseline.json').exists():
    (report/'baseline.json').write_text(json.dumps(dict(production=production())),encoding='utf-8')
    (report/'original_refinements.css').write_bytes((full/'full/static/refinements.css').read_bytes())
from full import structure_runtime as structure,unified_live,vipdoc_reader
config=json.loads((runtime/'stagazer_r/full_edition/data/source_config.json').read_bytes())
structure.source_config=lambda:config
vipdoc_reader.vipdoc_root=lambda:Path(config['tdx_path'])
unified_live.ROOT=runtime/'stagazer_r/full_edition'
structure.STORE=report/'investigation_maps'
view=structure.snapshot('002275',20261201150000)
bars=view['minute_bars'];by_day={}
for b in bars:by_day.setdefault(b['ts']//1000000,[]).append(b)
profile=[dict(day=d,bars=len(rows),distinct_ohlc=len({tuple(b[k] for k in ('open','high','low','close')) for b in rows}),
              flat=sum(b['open']==b['high']==b['low']==b['close'] for b in rows)) for d,rows in by_day.items()]
result=dict(source=view['source'],minute_from=bars[0]['ts'],minute_through=bars[-1]['ts'],minute_count=len(bars),
            daily_count=len(view['daily_bars']),minute_profile=profile,frozen_center=view['map']['center'])
from full.chan_core.drawing import CausalDrawing
clock=CausalDrawing();breaks=[]
for bar in bars:
    old_chain=clock.chain
    old_anchor=dict(clock.points[-1]) if clock.points else None
    step=clock.push(bar)
    if clock.chain!=old_chain:
        new=clock.points[0]
        units=clock.units[old_anchor['index']:new['index']+1]
        edge='low' if old_anchor['side']=='BOTTOM' else 'high'
        actual=min(u[edge] for u in units) if edge=='low' else max(u[edge] for u in units)
        breaks.append(dict(at=bar['ts'],reason=step.get('pen_decision'),old_chain=old_chain,new_chain=clock.chain,
                           anchor=old_anchor['price'],anchor_side=old_anchor['side'],extreme=actual,
                           breach=actual<old_anchor['price'] if edge=='low' else actual>old_anchor['price']))
result['anchor_breaks']=breaks
for period,key in [('5m','structure'),('1d','daily_structure')]:
    s=view[key]
    result[period]=dict(fractals=len(s['fractals']),pens=len(s['pens']),segments=len(s['segments']),centers=len(s['centers']),
                       resets=s['resets'],pending=s['pending'],pens_tail=s['pens'][-8:],segments_all=s['segments'])
(report/'structure_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
(report/'view_002275.json').write_text(json.dumps(view,ensure_ascii=False),encoding='utf-8')
summary={k:{field:result[k][field] for field in ('fractals','pens','segments','centers','pending')} for k in ('5m','1d')}
print(json.dumps(dict(bars=len(bars),chain_breaks=len(breaks),all_anchor_breaches=all(b['breach'] for b in breaks),
                     gaps=len(result['5m']['resets']),latest_pending=result['5m']['pending'][-1],
                     counts={k:{f:result[k][f] for f in ('fractals','pens','segments','centers')} for k in ('5m','1d')}),ensure_ascii=False))
