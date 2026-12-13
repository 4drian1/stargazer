"""Audit real local structures and rule switching in isolated mutable records."""
from pathlib import Path
from uuid import uuid4
import json
import os
import shutil
import sys

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve()
packaged=runtime/'stagazer_r/full_edition'
full=Path(__file__).resolve().parents[1] if '--source' in sys.argv else packaged
scratch=full/'_tmp'/('chart_repair_'+uuid4().hex)
shutil.copytree(packaged/'run/state/rules',scratch/'state/rules')
os.environ.update(STARGAZER_STATE_DIR=str(scratch/'state'),STARGAZER_CONFIG_DIR=str(packaged/'data'),
    STARGAZER_DATA_DIR=str(packaged/'snapshot'),STARGAZER_MODELS_DIR=str(runtime/'stargazer_ml'),
    STARGAZER_DESKTOP_DIR=str(runtime/'stargazer_desktop/dist'),
    STARGAZER_DATA_ROOT=str(runtime/'stargazer_desktop/dist/data'))
sys.path[:0]=[str(runtime/'stargazer_desktop'),str(full)]
from full.structure_runtime import snapshot
from full.webapp import create_app,_rule_title
from full import unified_live,status_reports
from rules_lab import rules
from full.strong_pool import ZONE
from datetime import datetime
through=int(datetime.now(ZONE).strftime('%Y%m%d%H%M%S'))
before={p:p.read_bytes() for p in (packaged/'run/state/rules/published').glob('*.json')}
samples=[]
for code in ('SSE','SZSE','CYB','STAR50','002275','605258','300118','001388'):
    view=snapshot(code,through)
    gaps=view['quality']['daily_gaps']
    for gap in gaps:
        boundary=gap['next']*1000000+150000
        assert not any(p['start_at']<boundary<=p['end_at'] for p in view['daily_structure']['pens']+view['daily_structure']['segments'])
    samples.append(dict(code=code,daily=len(view['daily_bars']),minutes=len(view['minute_bars']),
                        gaps=gaps,daily_segments=len(view['daily_structure']['segments']),
                        minute_segments=len(view['structure']['segments']),
                        pending_segments=len(view['structure']['pending_segments']),
                        missing_minute_volume=view['quality']['minute_volume_missing']))
    if code=='SZSE':
        assert not gaps and view['ma250']['value'] is not None
        assert view['source']['daily_history_root']

app=create_app();status_reports.install(app);client=app.test_client()
unified_live.install_default();unified_live.install_structure_revision();unified_live.install_gold_map_revision()
current=rules.get(unified_live.RULE_ID)
assert _rule_title(current)=='绿盘低吸+黄金分割'
custom=client.post('/api/rule/draft',json=dict(rule=current,name='验收独立战法',source_ref=current['rule_id']+'@'+current['version'])).json
assert custom['ok'],custom
published=client.post('/api/rule/publish',json=dict(rule_id=custom['rule_id'])).json
assert published['ok'],published
ref=published.get('ref') or custom['rule_id']+'@'+rules.get(custom['rule_id'])['version']
assert client.post('/api/rule/active',json=dict(ref=ref)).json['ok']
assert client.get('/api/rule/active').json['ref']==ref
assert client.post('/api/rule/active',json=dict(ref=current['rule_id']+'@'+current['version'])).json['ok']
client.get('/api/last_run');client.get('/api/review')
assert not any(r['detail']=='NO_RUN' for r in client.get('/api/trial/status-reports').json['items'])
assert all(p.read_bytes()==value for p,value in before.items())
value=dict(ok=True,actual_data_samples=samples,no_cross_gap_daily_segments=True,
           custom_rule_create_publish_load=True,original_published_rules_unchanged=True,
           no_run_is_empty_state=True,paid_calls=0,real_messages=0)
(report/'chart_repair.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(value,ensure_ascii=False))
