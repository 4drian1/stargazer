"""Exercise the packaged assistant/review integration using isolated records and a fake model."""
from pathlib import Path
import importlib.util
import json
import os
import shutil
import sys
from threading import Event
import time
from types import SimpleNamespace
from uuid import uuid4

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
full=runtime/'stagazer_r/full_edition'
sys.path[:0]=[str(full),str(runtime/'stargazer_desktop'),str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1'),str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
work=full/'_tmp'/('interaction_acceptance_'+uuid4().hex)
work.mkdir(parents=True)
classic=runtime/'_acceptance'/work.name/'stargazer_desktop/dist'
(classic/'data/assistant').mkdir(parents=True)
for name in ('config.yaml','data/trade_plan.json','data/watchlist.json'):
    target=classic/name;target.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(runtime/'stargazer_desktop/dist'/name,target)
os.environ.update(STARGAZER_PROJECT_ROOT=str(runtime),STARGAZER_DATA_ROOT=str(classic/'data'),
                  STARGAZER_DESKTOP_DIR=str(classic),STARGAZER_MARKET_DATA=str(runtime/'market_data'),
                  STARGAZER_TDX_ROOT=(runtime/'stargazer_desktop/dist/data/tdx_root.txt').read_text('utf-8').strip())
os.environ['STARGAZER_TRIAL_RULES_URL']='http://127.0.0.1:1'
os.environ['STARGAZER_TRIAL_EXE']=str(runtime.parents[1]/'StargazerFullTest.exe')
import paths
paths.APP_DIR=str(classic);paths.FROZEN=True
import server,assistant_workflow as workflow
from full import unified_live,structure_runtime,trial_plan_chat,strong_pool,trial_chat_tasks
trial_chat_tasks.STATE=work/'state'
assert not classic.is_relative_to(full), 'must reproduce separate desktop/full write roots'
if '--current-services' in sys.argv:
    source=Path(__file__).resolve().parents[1]/'full/unified_live.py'
    exec(compile(source.read_text('utf-8'),str(source),'exec'),unified_live.__dict__)
unified_live.ROOT=classic.parents[1]/'stagazer_r/full_edition'
unified_live.STORE=work/'live_selection'
unified_live.STORE.mkdir()
for file in (full/'run/state/live_selection').glob('*.json'):
    shutil.copyfile(file,unified_live.STORE/file.name)
# Keep the reported board change when exercising the runtime fixes.
strong_pool.STORE=work/'pool_data';strong_pool.STORE.mkdir()
if '--runtime-fixes' in sys.argv:
    shutil.copyfile(full/'data/strong_watch.json',strong_pool.STORE/'strong_watch.json')
else:
    (strong_pool.STORE/'strong_watch.json').write_text(json.dumps(dict(boards=unified_live.latest()['boards'])),encoding='utf-8')
structure_runtime.STORE=work/'maps'
archive=classic/'data/assistant/chat_session_acceptance.jsonl'
archive.write_text('',encoding='utf-8')
entered,release=Event(),Event()
brain=SimpleNamespace(archive=archive,messages=[dict(role='system',content='验收')])
def fake_chat(message,on_tool=None):
    import chat_archive
    user=dict(role='user',content=message);brain.messages.append(user);chat_archive.append(archive,[user])
    entered.set();release.wait(5)
    answer=dict(role='assistant',content='后台验收回复已完成')
    brain.messages.append(answer);chat_archive.append(archive,[answer])
    return answer['content']
brain.chat=fake_chat
server._brain=brain
service_file=Path(__file__).with_name('desktop_trial_services.py') if '--current-services' in sys.argv else runtime/'desktop_trial_services.py'
spec=importlib.util.spec_from_file_location('accept_services',service_file)
services=importlib.util.module_from_spec(spec);spec.loader.exec_module(services)
services.ROOT=runtime;services.FULL=full;services.DESKTOP=runtime/'stargazer_desktop';services.PROD_RUNTIME=classic
services.install_extensions(server)
client=server.app.test_client()
started=time.monotonic()
assert client.post('/api/chat',json=dict(message='后台对话验收')).status_code==202
assert entered.wait(2)
read_at=time.monotonic();session=client.get('/api/chat/session')
read_seconds=time.monotonic()-read_at
assert session.status_code==200 and session.json['running'] and read_seconds<1
assert client.get('/api/trial/tasks/chat').json['status']=='RUNNING'
release.set()
def await_chat():
    for _ in range(100):
        value=client.get('/api/trial/tasks/chat').json
        if value['status']!='RUNNING':return value
        time.sleep(.05)
    raise AssertionError('chat job timed out')
result=await_chat();assert result['status']=='SUCCEEDED',result
assert client.get('/api/chat/session').json['messages'][-1]['content']=='后台验收回复已完成'
assert archive.read_text('utf-8').count('后台验收回复已完成')==1
selection_before=unified_live.latest()
if '--runtime-fixes' in sys.argv:
    # Preserve actual user selections; create an empty, stale-board fixture only in this scratch store.
    from copy import deepcopy
    fixture={k:deepcopy(v) for k,v in selection_before.items() if k not in ('id','rejected')}
    fixture.update(in_plan=[],manual_codes=[],boards=fixture['boards']+['验收专用旧板块'])
    unified_live.save(fixture)
    selection_before=unified_live.latest()
# Use the archived draft's own valid confirmation window, independent of wall-clock date.
from datetime import datetime
class ReplayClock(datetime):
    @classmethod
    def now(cls,tz=None):
        value=datetime.strptime(str(selection_before['day'])+'090000','%Y%m%d%H%M%S').replace(tzinfo=strong_pool.ZONE)
        return value.astimezone(tz) if tz else value.replace(tzinfo=None)
trial_plan_chat.datetime=ReplayClock
unified_live.datetime=ReplayClock
result=client.post('/api/chat',json=dict(message='帮我把001330加入明天的计划'))
assert result.status_code==202,result.json
manual=await_chat();assert manual['status']=='SUCCEEDED',manual
draft=unified_live.latest()
assert draft['day']==selection_before['day'] and draft['p_day']==selection_before['p_day']
row=next(r for r in unified_live.plan_rows(draft) if r['code']=='001330')
assert not row['selection_qualified']
if not row.get('buy_zone'):
    assert row['observe_only'] and 'rule_binding' not in row
state=client.get('/api/assistant/state');assert state.status_code==200,state.json
assert state.json['plan']['id']==draft['id']
assert state.json['plan_current'] and state.json['plan_readiness']['current'],state.json['plan_readiness']
assert client.post('/api/assistant/plan/confirm',json=dict(id=draft['id'])).status_code==400
assert client.post('/api/assistant/plan/confirm',json=dict(id='outdated',confirmed=True)).status_code==409
assert client.post('/api/assistant/plan/confirm',json=dict(id=draft['id'],confirmed=True)).json['confirmed']
assert client.post('/api/assistant/plan/confirm',json=dict(id=draft['id'],confirmed=True)).json['confirmed']
if '--runtime-fixes' in sys.argv:
    assert selection_before['boards']!=strong_pool.strong_watch(), 'reported board mismatch not reproduced'
    assert draft['manual_only'] and draft['boards']==strong_pool.strong_watch()
    assert len(draft['rows'])==1 and draft['in_plan']==['001330']
    assert row['buy_zone'] and not row['observe_only'],row
    assert row['rule_binding']['zones'][0]['reference_map_version']=='CONFIRMED_HISTORY_CHART_V3'
    assert (trial_chat_tasks.STATE/'background_tasks/chat.json').exists()
    assert len(list(workflow.root().glob('confirmed_'+draft['id']+'.json')))==1
if row['observe_only']:assert '001330' not in unified_live.live_targets(draft['day'])
else:
    target=unified_live.live_targets(draft['day'])['001330']
    assert target['rule_binding']['zones']==row['rule_binding']['zones']
calls=[]
def fake_complete(cfg,messages,**kwargs):
    calls.append(kwargs.get('purpose'))
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(dict(commentary='程序事实已核对，未知项保持未知。'))))])
workflow.complete=fake_complete
workflow.JOB.update(running=False,error=None,draft=None)
result=workflow.review_start(server.get_cfg(),selection_before['day'] if selection_before['day']<=20261201 else 20261201)
assert result['running']
for _ in range(200):
    with workflow.LOCK:job=dict(workflow.JOB)
    if not job['running']:break
    time.sleep(.05)
assert not job['running'] and not job['error'] and job['draft'],job.get('error')
assert calls==['review'],calls
facts=job['draft']['facts'];json.dumps(facts,allow_nan=False)
from unittest.mock import patch
from agent.brain import Brain,load_system_prompt
from full import agent_workbench
agent_workbench.STATE=work/'agent_facts'
import deepseek_api
assert '三选二' not in load_system_prompt(server.get_cfg()) and 'ATR观察区' not in load_system_prompt(server.get_cfg())
with patch.object(deepseek_api,'complete',side_effect=AssertionError('paid completion forbidden in acceptance')):
    real_brain=Brain(fresh=True)
    golden_reply=real_brain.chat('002275的黄金分割位')
    assert 'V4' not in golden_reply and '图表参考版本' in golden_reply,golden_reply
    assert '002275' in golden_reply
    slash=server.handle_slash('/quote 002275',server.get_cfg())
    assert not slash.get('error') and '图表参考版本' in slash['text'] and 'V4' not in slash['text']
    assert server.handle_slash('/watch',server.get_cfg()).get('error')
    assert server.handle_slash('/pos',server.get_cfg()).get('error')
result=dict(ok=True,session_read_seconds=round(read_seconds,4),chat_result_archived_once=True,
            current_agent_contract=True,golden_uses_current_facts_without_paid_call=True,
            manual_plan=dict(code='001330',p_day=draft['p_day'],day=draft['day'],observe_only=row['observe_only'],
                             selection_qualified=False,confirmation_in_isolated_records=True,
                             confirmation_idempotent=True,unsafe_confirmation_rejected=True,
                             current_boards_used=draft['boards']==strong_pool.strong_watch(),
                             rebased_empty_draft=draft.get('manual_only',False),
                             monitor_binding_checked=True,
                             zone=row.get('buy_zone')),
            review=dict(day=facts['day'],candidates=facts['candidate_count'],valid_daily=facts['summary']['valid_daily_rows'],
                        serialized=True,stored=True,model='SIMULATED'),paid_calls=0,real_messages=0)
(report/'runtime_acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
