"""Compare current watch charts to the original confirmed-wave calculator, read-only."""
from pathlib import Path
from collections import Counter
import json
import sys
full=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(full),'D:/stargazer/stargazer_desktop','D:/stargazer/stargazer_ml/v5_hybrid/green_common_profile']
runtime=Path('D:/stargazer/output/stargazer_full_trial_20261201_r25/StargazerFullTest_data/ece151ccad4c6c03')
report=full/'reports/original_overview_layers_20261201';report.mkdir(exist_ok=True)
from tools.audit_structure_trial import production
if not (report/'baseline.json').exists():
    (report/'baseline.json').write_text(json.dumps(dict(production=production())),encoding='utf-8')
    for name in ('full/static/structure.js','tools/desktop_trial_nav.js','full/static/refinements.css','full/structure_runtime.py'):
        target=report/'initial_source'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((full/name).read_bytes())
from full import structure_runtime as structure,vipdoc_reader,unified_live
config=json.loads((runtime/'stagazer_r/full_edition/data/source_config.json').read_bytes())
structure.source_config=lambda:config
vipdoc_reader.vipdoc_root=lambda:Path(config['tdx_path'])
unified_live.ROOT=runtime/'stagazer_r/full_edition'
structure.STORE=report/'investigation_maps'
import pandas as pd
from golden_ladder_v3 import prior_confirmed_waves,wave_levels
from full.structure_facts import independent_groups
watched=json.loads((runtime/'stargazer_desktop/dist/data/watchlist.json').read_bytes()).get('watch',[])
codes=list(dict.fromkeys(['002275','002708','605258']+[r['code'] for r in watched]))
result=[]
for code in codes:
    daily,bars,source=structure.read_market(code,20261201150000)
    frame=pd.DataFrame(daily)
    waves=prior_confirmed_waves(frame)
    sources=[dict(w,**level) for w in waves for level in wave_levels(w['low'],w['high']) if level['kind']!='REBOUND']
    groups=[]
    for s in sorted(sources,key=lambda s:s['price']):
        if not groups or s['price']/groups[-1][0]['price']-1>=.008:groups.append([])
        groups[-1].append(s)
    strong=[dict(lower=g[0]['price'],upper=g[-1]['price'],independent_groups=independent_groups(g),
                 endpoints=sorted(set((s['low_day'],s['high_day']) for s in g))) for g in groups if independent_groups(g)>=2]
    view=structure.snapshot(code,20261201150000)
    result.append(dict(code=code,legacy_bands=len(view['map']['bands']),chart_strong=len(view['positions']['bands']),
                       confirmed_waves=len(waves),historical_strong=strong,
                       minute_centers=len(view['structure']['centers']),daily_centers=len(view['daily_structure']['centers']),
                       watch_binding=next((dict(day=r['rule_binding']['day'],zones=r['rule_binding']['zones']) for r in watched if r['code']==code and r.get('rule_binding')),None)))
(report/('golden_audit_after.json' if '--after' in sys.argv else 'golden_audit.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps([dict(code=r['code'],legacy=r['chart_strong'],historical=len(r['historical_strong']),waves=r['confirmed_waves']) for r in result],ensure_ascii=False))
from full.structure_facts import draw
daily,bars,source=structure.read_market('002275',20261201150000)
path=Path(source['minute_path']);stat=path.stat()
native=[b for b in structure._native_minutes(str(path),stat.st_mtime_ns,stat.st_size) if b['ts']<=20261201150000]
print('native bars',len(native),'from',native[0]['ts'],'vs window',len(bars),bars[0]['ts'],flush=True)
all_view=draw(native,20261201150000,calendar=vipdoc_reader.calendar_days())
center_result=dict(native_bars=len(native),window_bars=len(bars),from_native=native[0]['ts'],from_window=bars[0]['ts'],
                   centers=all_view['centers'],segments=len(all_view['segments']),resets=all_view['resets'])
(report/'center_full_history.json').write_text(json.dumps(center_result,ensure_ascii=False,indent=2),encoding='utf-8')
print('full history centers',len(all_view['centers']),'segments',len(all_view['segments']),flush=True)
