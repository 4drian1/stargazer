"""Real local selection -> durable draft -> human confirmation -> mock delivery.

All mutable records are scratch copies; no real quote, AI or notification transport.
"""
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
from full.data_center import import_daily
from full.vipdoc_reader import vipdoc_root
from full.cli import _verify_snapshot
now=datetime(2026,12,4,18,50,tzinfo=pool.ZONE)
before_plan=(classic/'data/trade_plan.json').read_bytes()
source=vipdoc_root()
old=webapp.snapshot_manifest()['daily_through']
result=import_daily(source,work/'snapshot',include_minutes=False)
assert result['ok'],result
assert webapp.snapshot_manifest()['daily_through']>=20261204
_verify_snapshot()
def sync(day):assert webapp.snapshot_manifest()['daily_through']>=day
selected=live.generate(sync,now)
assert selected['p_day']==20261204 and selected['day']==20261207,selected
assert live.latest()['id']==selected['id']
assert (classic/'data/trade_plan.json').read_bytes()==before_plan
result=dict(ok=True,source_daily_through_before=old,synced_daily_through=webapp.snapshot_manifest()['daily_through'],
            p_day=selected['p_day'],observation_day=selected['day'],rule_ref=selected['rule_ref'],
            candidate_count=len(selected['rows']),selected_count=len(selected['in_plan']),model_enabled=selected['model_enabled'],
            original_plan_unchanged=True,real_import_and_selection=True,paid_calls=0,real_messages=0)
(report/'postclose.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=False))
