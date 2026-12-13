"""Read current trial data; save evidence without touching its records or calling AI."""
import json
from pathlib import Path
import sys
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),'D:/stargazer/stargazer_desktop']
from tools.audit_structure_trial import production
from full import structure_runtime as structure, unified_live, vipdoc_reader

report=Path(__file__).resolve().parents[1]/'reports/interaction_layers_20261201'
report.mkdir(exist_ok=True)
if not (report/'baseline.json').exists():
    (report/'baseline.json').write_text(json.dumps(dict(production=production())),encoding='utf-8')
old=Path('D:/stargazer/output/stargazer_full_trial_20261201_r16/StargazerFullTest_data/87caab2559ec6b49')
config=json.loads((old/'stagazer_r/full_edition/data/source_config.json').read_bytes())
structure.source_config=lambda:config
vipdoc_reader.vipdoc_root=lambda:Path(config['tdx_path'])
unified_live.ROOT=old/'stagazer_r/full_edition'
unified_live.STORE=unified_live.ROOT/'run/state/live_selection'
structure.STORE=report/'investigation_maps'
draft=unified_live.latest()
result=dict(selection=dict(p_day=draft['p_day'],day=draft['day'],rows=len(draft['rows']),selected=len(draft['in_plan']),
    model=draft['model_enabled'],reasons={r['code']:r.get('tarot_reason') for r in draft['rows'] if r.get('tarot_reason')}),charts=[])
for code in ('002275','605258'):
    view=structure.snapshot(code,20261201150000)
    daily,bars,_=structure.read_market(code,20261201150000)
    raw=structure.freeze(code,daily,bars,20261202092500)
    result['charts'].append(dict(code=code,bands=len(view['positions']['bands']),raw_bands=len(raw['bands']),
        strong_raw=len(structure.strong_positions(raw['bands'],view['price'])['bands']),
        center=view['map']['center'],current_centers=len(view['structure']['centers']),
        daily_centers=len(view['daily_structure']['centers']),price=view['price']))
import pentacles_review_data as review
from full.trial_review import local_day,population
review.local_day=local_day
value=population(20261201,unified_live.STORE)
if value is not None:
    try:
        facts=review.collect(value,20261201,old/'stargazer_desktop/dist/data/pentacles_demo',{})
        json.dumps(facts,allow_nan=False)
        result['review_serialization']='OK'
    except Exception as exc:
        import traceback
        result['review_serialization']=traceback.format_exc()
if '--after' in sys.argv:
    from full.trial_plan_chat import manual_row
    try:
        row=manual_row('001330',draft)
        result['manual_001330']=dict(zones=len(row['zones']),p_day=draft['p_day'],day=draft['day'])
    except Exception as exc:
        result['manual_001330']=dict(error=str(exc),type=type(exc).__name__)
(report/('after.json' if '--after' in sys.argv else 'before.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(dict(charts=[{k:r[k] for k in ('code','bands','strong_raw','current_centers')} for r in result['charts']],review=result.get('review_serialization'),manual=result.get('manual_001330')),ensure_ascii=False))
