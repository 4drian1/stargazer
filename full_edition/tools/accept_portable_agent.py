"""Packaged data and research acceptance without paid AI, live feeds or delivery."""
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from uuid import uuid4
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import time

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
full=runtime/'stagazer_r/full_edition'
work=full/'_tmp'/('portable_agent_'+uuid4().hex)
(work/'config').mkdir(parents=True)
classic=runtime/'_acceptance'/work.name/'stargazer_desktop/dist'
(classic/'data').mkdir(parents=True)
for name in ('config.yaml','data/trade_plan.json','data/watchlist.json','data/tdx_root.txt'):
    destination=classic/name;destination.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(runtime/'stargazer_desktop/dist'/name,destination)
shutil.copyfile(full/'data/source_config.json',work/'config/source_config.json')
os.environ.update(RULES_LAB_STATE_DIR=str(work/'state'),STARGAZER_CONFIG_DIR=str(work/'config'),
    STARGAZER_DATA_ROOT=str(classic/'data'),STARGAZER_PROJECT_ROOT=str(runtime),STARGAZER_DESKTOP_DIR=str(runtime/'stargazer_desktop'))
sys.path[:0]=[str(runtime/'stargazer_desktop'),str(full)]
import paths
paths.APP_DIR=str(classic);paths.FROZEN=True
from full import market_data,agent_artifacts,research_graph,agent_workbench,structure_runtime,unified_live,strong_pool
from rules_lab.paths import atomic_write_json,read_json,STATE
structure_runtime.STORE=work/'maps'

provider=market_data.get_provider()
manifest=provider.manifest()
assert manifest['provider']=='tdx'
results=dict(ok=True,actual_packaged_modules=True,paid_calls=0,real_messages=0)
for module in (market_data,agent_artifacts,research_graph):
    assert Path(module.__file__).is_relative_to(runtime)

artifact=agent_artifacts.chart('002275',cutoff=20261202150000,period='5m')
assert artifact['data_through']<=artifact['cutoff'] and artifact['count']>20
assert (STATE/'agent_artifacts'/(artifact['id']+'.svg')).read_text('utf8').startswith('<svg')
results['chart']=artifact

archives=work/'archives';archives.mkdir()
rows=[]
for code in ['002275','300118']:
    daily=provider.daily_rows(code,1,20261127)
    assert daily and daily[-1]['date']==20261127
    close=daily[-1]['close']
    rows.append(dict(code=code,reference_close=close,zones=[dict(lower=close*.95,upper=close*.96)],tarot_score=.8))
draft=dict(p_day=20261127,day=20261130,rule_ref='ACCEPTANCE_FIXTURE@v1',model_enabled=True,
           rows=rows,in_plan=['002275'],snapshot='ACCEPTANCE_FIXTURE')
atomic_write_json(archives/(strong_pool.content_hash(draft)+'.json'),draft)
zero=dict(draft,p_day=20261130,day=20261201,rows=[],in_plan=[])
atomic_write_json(archives/(strong_pool.content_hash(zero)+'.json'),zero)
with patch.object(unified_live,'STORE',archives):
    result=research_graph.run(20261127,20261202,asof_day=20261202,
        experiment=dict(field='tarot_score',op='>=',value=.5))
assert result['comparison']['selected']['samples']==1
assert result['coverage']['zero_selection_days']==[20261130]
assert result['comparison']['selected']['horizons']['5']['known']==0
assert (full/'reports'/('cohort_'+result['id']+'.json')).is_file()
results['research']=result
results['research_fixture']='Synthetic selection archive, real local daily prices'

from full.providers.snapshot import SnapshotProvider
snap=SnapshotProvider(dict(snapshot_path=str(full/'snapshot')))
assert snap.daily_rows('002275',5,20261117)
results['snapshot_verified']=dict(contract=snap.receipt['contract'],files=len(snap.receipt['data_sha256']))

from flask import Flask
from full.trial_chat_tasks import install_operations
app=Flask(__name__)
agent_workbench.install(app,lambda:{})
install_operations(app,paths={'/api/trial/charts','/api/trial/research-cohort'},state_route='/api/trial/tasks/agent-operation')
client=app.test_client()
response=client.post('/api/trial/charts',json=dict(code='002275',cutoff=20261202150000))
assert response.status_code==202
for _ in range(200):
    state=client.get('/api/trial/tasks/agent-operation?path=/api/trial/charts').json
    if state['status']!='RUNNING':break
    time.sleep(.05)
assert state['status']=='SUCCEEDED',state
assert client.get(state['result']['artifact']['url']).status_code==200
assert client.get('/api/trial/artifacts/invalid.svg').status_code==404
results['background_chart_and_download_route']=True

spec=importlib.util.spec_from_file_location('portable_migration',full/'full/trial_migration.py')
migration=importlib.util.module_from_spec(spec);spec.loader.exec_module(migration)
source=STATE/'agent_research/checkpoints.sqlite';target=work/'upgraded/checkpoints.sqlite'
migration.copy_database(source,target)
with sqlite3.connect(target) as db:
    assert db.execute('SELECT count(*) FROM checkpoints').fetchone()[0]>0
results['checkpoint_upgrade_backup']=True
(report/'portable_agent.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in results.items() if k not in ('chart','research')},ensure_ascii=False))
