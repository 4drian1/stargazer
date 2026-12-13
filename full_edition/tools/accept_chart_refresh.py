"""Actual candidate minute acquisition and cutoff acceptance. No AI or messages."""
from pathlib import Path
from datetime import datetime
import json
import sys

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
sys.path[:0]=[str(runtime/'stagazer_r/full_edition'),str(runtime/'stargazer_desktop'),
    str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1'),str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
from full.structure_runtime import snapshot
from full.strong_pool import ZONE
from full.structure_facts import grid
results=[]
for code in ('SSE','SZSE','CYB','000026'):
    now=int(datetime.now(ZONE).strftime('%Y%m%d%H%M%S'))
    view=snapshot(code,now,refresh=True)
    last=view['minute_through']
    assert last and last//1000000==now//1000000,(code,view['source'])
    assert last<=now
    expected=[t for t in grid(now//1000000) if t<=now]
    assert last>=expected[max(0,len(expected)-2)],(code,last,now,'Minute source is stale')
    before=view['map']['sha256']
    earlier=[b['ts'] for b in view['minute_bars'] if b['ts']//1000000==now//1000000][-3]
    fixed=snapshot(code,earlier,refresh=True)
    assert fixed['minute_through']==earlier,(code,earlier,fixed['minute_through'])
    assert all(b['ts']<=earlier for b in fixed['minute_bars'])
    assert all(m['known_at']<=earlier for m in fixed['structure']['fractals'])
    assert fixed['map']['sha256']==before,'Intraday cutoff moved frozen map'
    item=dict(code=code,requested=now,actual_through=last,fixed_cutoff=earlier,
              fixed_actual_through=fixed['minute_through'],frozen_map_unchanged=True,source=view['source'])
    results.append(item)
    print(json.dumps(item,ensure_ascii=False),flush=True)
report.write_text(json.dumps(dict(ok=True,checks=results,paid_calls=0,real_messages=0),ensure_ascii=False,indent=2),encoding='utf-8')
