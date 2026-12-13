"""Exercise failed selection dates and diagnostics with isolated records."""
from copy import deepcopy
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from unittest.mock import patch,Mock
from uuid import uuid4

runtime=Path(sys.argv[1]).resolve();report=Path(sys.argv[2]).resolve()
packaged=runtime/'stagazer_r/full_edition'
full=Path(__file__).resolve().parents[1] if '--source' in sys.argv else packaged
work=full/'_tmp'/('selection_chain_'+uuid4().hex);work.mkdir(parents=True)
shutil.copytree(packaged/'snapshot',work/'snapshot')
os.environ.update(STARGAZER_CONFIG_DIR=str(packaged/'data'),STARGAZER_DATA_DIR=str(work/'snapshot'),RULES_LAB_SNAPSHOT_DIR=str(work/'snapshot'))
classic=runtime/'_acceptance'/work.name/'stargazer_desktop/dist'
(classic/'data').mkdir(parents=True)
for name in ('config.yaml','data/trade_plan.json','data/watchlist.json','data/tdx_root.txt'):
    dest=classic/name;dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(runtime/'stargazer_desktop/dist'/name,dest)
os.environ.update(RULES_LAB_STATE_DIR=str(work/'state'),RULES_LAB_RULE_ROOT=str(work/'state/rules'),
    RULES_LAB_RUN_ROOT=str(work/'runs'),STARGAZER_PROJECT_ROOT=str(runtime),
    STARGAZER_DATA_ROOT=str(classic/'data'),STARGAZER_DESKTOP_DIR=str(classic),
    STARGAZER_TDX_ROOT=(classic/'data/tdx_root.txt').read_text('utf8').strip(),
    STARGAZER_TRIAL_SHARED_STATE=str(work/'notification_journal'),STARGAZER_TRIAL_RULES_URL='http://127.0.0.1:1')
sys.path[:0]=[str(runtime/'stargazer_desktop'),str(full),str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1'),str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
import paths
paths.APP_DIR=str(classic);paths.FROZEN=True
import server
from full import unified_live as live,strong_pool as pool,webapp,board_monitor as monitor,structure_runtime,notification_journal as journal
from full import pullback_state as strategy
from full.chart_price_map import execution_zones
from full.vipdoc_reader import calendar_days
from rules_lab import rules
from rules_lab.paths import atomic_write_json,read_json

shutil.copytree(packaged/'run/state/rules',work/'state/rules')
pool.STORE=work/'pool';pool.STORE.mkdir()
shutil.copyfile(packaged/'data/strong_watch.json',pool.STORE/'strong_watch.json')
live.STORE=work/'live_selection'
live.ROOT=packaged
structure_runtime.STORE=work/'state/structure_maps'
if '--cache-from' in sys.argv:
    cache=Path(sys.argv[sys.argv.index('--cache-from')+1])
    shutil.copytree(cache,work/'state/chart_price_maps',dirs_exist_ok=True)
original_plan=(classic/'data/trade_plan.json').read_bytes()
import time
from io import BytesIO
from urllib.error import HTTPError
service=full/'tools/desktop_trial_services.py' if '--source' in sys.argv else runtime/'desktop_trial_services.py'
spec=importlib.util.spec_from_file_location('state_services',service);services=importlib.util.module_from_spec(spec);spec.loader.exec_module(services)
services.ROOT=runtime;services.FULL=packaged;services.DESKTOP=runtime/'stargazer_desktop';services.PROD_RUNTIME=classic
services.install_extensions(server)
old=dict(p_day=20261202,day=20261203)
run_route=next(r.rule for r in server.app.url_map.iter_rules() if r.endpoint=='api_pentacles_run')
state_route=next(r.rule for r in server.app.url_map.iter_rules() if r.endpoint=='api_pentacles_state')
client=server.app.test_client()
reports='/api/trial/status-reports'
select_endpoint='/api/trial/unified/select'

def fail():
    assert client.post(run_route,json={}).json['running']
    for _ in range(80):
        value=client.get(state_route).json
        if value.get('analysis_status')=='FAILED':break
        time.sleep(.1)
    assert value['analysis_status']=='FAILED',value
    assert value['snapshot']==dict(data_date=20261204,monitor_date=20261207),value

with patch.object(live,'latest',return_value=old), patch.object(services,'datetime',wraps=datetime) as clock:
    clock.now.return_value=datetime(2026,12,4,18,50,tzinfo=pool.ZONE)
    with patch.object(services,'urlopen',side_effect=OSError('isolated transport outage')):
        fail()
        for _ in range(25):
            assert client.get(state_route).json['analysis_status']=='FAILED'
        first,=client.get(reports).json['items']
        assert first['count']==1 and first['source']==select_endpoint,first
        client.post(reports,json=dict(id=first['id']))
        fail()
        repeated,=client.get(reports).json['items']
        assert repeated['count']==2 and not repeated['dismissed'] and repeated['reopened_at_count']==2,repeated

    from full.status_reports import inspect
    error=dict(ok=False,error='隔离测试缺行情')
    recorded=inspect(error,select_endpoint,409)
    response=HTTPError('http://127.0.0.1:1',409,'fixture',{'X-Stargazer-Report':recorded['id']},
                       BytesIO(json.dumps(error).encode()))
    with patch.object(services,'urlopen',side_effect=response):
        fail()
    reported=next(item for item in client.get(reports).json['items'] if item['id']==recorded['id'])
    assert reported['count']==1,reported

result=dict(ok=True,failed_request_uses_current_dates=True,old_draft_not_used_as_current=True,
            transport_error_reported_once=True,polling_does_not_increment=True,
            repeated_failure_reopens=True,upstream_failure_not_reported_twice=True)
(report/'failed_state.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=False))
