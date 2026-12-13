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
full=runtime/'stagazer_r/full_edition'
work=full/'_tmp'/('selection_chain_'+uuid4().hex);work.mkdir(parents=True)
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
sys.path[:0]=[str(full),str(runtime/'stargazer_desktop'),str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1'),str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
import paths
paths.APP_DIR=str(classic);paths.FROZEN=True
import server
from full import unified_live as live,strong_pool as pool,webapp,board_monitor as monitor,structure_runtime,notification_journal as journal
from full import pullback_state as strategy
from full.chart_price_map import execution_zones
from full.vipdoc_reader import calendar_days
from rules_lab import rules
from rules_lab.paths import atomic_write_json,read_json

shutil.copytree(full/'run/state/rules',work/'state/rules')
pool.STORE=work/'pool';pool.STORE.mkdir()
shutil.copyfile(full/'data/strong_watch.json',pool.STORE/'strong_watch.json')
live.STORE=work/'live_selection'
live.ROOT=classic.parents[1]/'stagazer_r/full_edition';live.ROOT.mkdir(parents=True)
structure_runtime.STORE=work/'state/structure_maps'
original_plan=(classic/'data/trade_plan.json').read_bytes()
now=datetime.strptime(str(webapp.snapshot_manifest()['daily_through'])+'160000','%Y%m%d%H%M%S').replace(tzinfo=pool.ZONE)

def verify_daily(day):
    assert webapp.snapshot_manifest()['daily_through']>=day,'QA requires an already available same-day snapshot'

with patch.object(webapp,'model_switch',return_value=(None,dict(selection=False))):
    selected=live.generate(verify_daily,now)
assert selected['in_plan'] and len(selected['in_plan'])<=10,selected
assert (classic/'data/trade_plan.json').read_bytes()==original_plan,'selection must not confirm a plan'
saved=live.latest();assert saved['id']==selected['id']
assert saved['rules']['events']['golden_map_version']=='CONFIRMED_HISTORY_CHART_V2'
for row in saved['rows']:
    assert row['zones']==execution_zones(row['code'],saved['p_day'])
    assert all(z['independent_groups']>=2 and z['upper']<row['reference_close'] for z in row['zones'])

# Exercise zero-result and failed local scoring without losing the existing formal plan.
with patch.object(webapp,'model_switch',return_value=(None,dict(selection=True))),patch.object(pool,'prepare'):
    zero=live.generate(verify_daily,now,score=lambda *a:{})
    assert zero['in_plan']==[] and live.readiness(zero)
    before_failure=live.latest()['id']
    try:
        live.generate(verify_daily,now,score=Mock(side_effect=ValueError('SIMULATED_MODEL_FAILURE')))
    except ValueError:pass
    else:raise AssertionError('scoring failure must fail')
    assert live.latest()['id']==before_failure
assert (classic/'data/trade_plan.json').read_bytes()==original_plan
live.save({k:v for k,v in selected.items() if k not in ('id','rejected')})

# Install actual classic confirmation endpoint against scratch records.
spec=importlib.util.spec_from_file_location('chain_services',runtime/'desktop_trial_services.py')
services=importlib.util.module_from_spec(spec);spec.loader.exec_module(services)
services.ROOT=runtime;services.FULL=full;services.DESKTOP=runtime/'stargazer_desktop';services.PROD_RUNTIME=classic
services.install_extensions(server)
client=server.app.test_client()
assert client.post('/api/assistant/plan/confirm',json=dict(id=selected['id'])).status_code==400
assert client.post('/api/assistant/plan/confirm',json=dict(id='stale',confirmed=True)).status_code==409
class BeforeDeadline(datetime):
    @classmethod
    def now(cls,tz=None):
        value=datetime.strptime(str(selected['day'])+'090000','%Y%m%d%H%M%S').replace(tzinfo=pool.ZONE)
        return value.astimezone(tz) if tz else value.replace(tzinfo=None)
with patch.object(live,'datetime',BeforeDeadline):
    confirmation=client.post('/api/assistant/plan/confirm',json=dict(id=selected['id'],confirmed=True))
assert confirmation.json['confirmed'],confirmation.json
formal=(classic/'data/trade_plan.json').read_bytes()
assert client.post('/api/assistant/plan/confirm',json=dict(id=selected['id'],confirmed=True)).json['confirmed']
assert (classic/'data/trade_plan.json').read_bytes()==formal
targets=live.live_targets(selected['day'])
assert all(code in targets for code in selected['in_plan'])
assert len(list((classic/'data/assistant').glob('confirmed_'+selected['id']+'.json')))==1

# Advance real rule state to an observation, then exercise the actual outbox sender.
day=selected['day'];at=datetime.strptime(str(day)+'101500','%Y%m%d%H%M%S').replace(tzinfo=pool.ZONE)
code=selected['in_plan'][0];target=targets[code];zone=target['rule_binding']['zones'][0]
base=zone['upper']/0.95
qualification=dict(low=base*.5,low_at=selected['p_day']*1000000+100000,known_at=selected['p_day']*1000000+110000)
tape=[]
for clock,price in [(100000,base*.96),(100500,base*.951),(101000,base*.952),(101500,zone['upper'])]:
    ts=day*1000000+clock
    facts=dict(code=code,sha256=str(ts),rule_ref=selected['rule_ref'],previous_close=base,zones=target['rule_binding']['zones'],qualification=qualification,historical_low=base*.1,market='SZSE',rule_allowed=True)
    if clock==101500:facts['bottom']=dict(price=base*.94,extreme_at=day*1000000+101000,known_at=ts)
    tape.append((dict(ts=ts,open=price,high=price+.01,low=price-.01,close=price,complete=True),facts))
view=dict(minute_bars=[b for b,f in tape])
def fact_reader(row,quote,checked):
    return view,strategy.advance(code,tape)
quote=dict(time=str(day*1000000+101500),price=zone['upper'],prev=base)
sender=Mock(return_value=dict(ok=True))
activation=at.replace(hour=9,minute=30)
read=pool._read
with patch('full.vipdoc_reader.calendar_days',return_value=calendar_days()),patch.object(live,'live_targets',side_effect=lambda d:{code:target} if d==day else {}),patch.object(structure_runtime,'signal_facts',side_effect=fact_reader),patch.object(monitor,'DELIVERY_FROM',activation),patch.object(monitor,'push_config',return_value=dict(channel='dingtalk',dingtalk_webhook='SIMULATED',notifications_from=activation.isoformat())),patch.object(monitor,'send_summary',sender),patch.object(pool,'_read',side_effect=lambda p:{} if Path(p).name=='trial_import.json' else read(p)):
    monitor.unified_tick(at,lambda codes:{code:quote})
    monitor.unified_tick(at,lambda codes:{code:quote})
    queued=read(monitor._file(at))['alerts'];assert len(queued)==1,queued
    assert monitor.deliver_once(at,unified=True)
    assert not monitor.deliver_once(at,unified=True)
    assert sender.call_count==1
    sent=read(monitor._file(at))['alerts'];assert next(iter(sent.values()))['delivery']=='SENT'
    key,event=next(iter(sent.items()))
    assert strategy.STORE.joinpath(code+'.json').exists()
    assert read_json(strategy.STORE/(code+'.json'))['events'][key]['delivery']=='SENT'
    # A copied pending receipt in a replacement runtime must not produce a second send.
    copied=deepcopy(event);copied['delivery']='PENDING'
    atomic_write_json(monitor._file(at),dict(alerts={key:copied}))
    assert not monitor.deliver_once(at,unified=True)
    assert sender.call_count==1
    assert read(monitor._file(at))['alerts'][key]['delivery']=='DUPLICATE_SUPPRESSED'

result=dict(ok=True,selection=dict(p_day=selected['p_day'],day=day,rule=selected['rule_ref'],candidate_count=len(selected['rows']),selected_count=len(selected['in_plan']),raw_strong_zones_checked=True),
    saved_draft_read_back=True,zero_model_result_has_no_confirmable_plan=True,model_failure_preserves_previous_draft=True,
    selection_does_not_confirm=True,confirmation_requires_human=True,confirmation_idempotent=True,
    confirmed_bindings_match=True,real_state_machine_to_outbox=True,mock_deliveries=sender.call_count,
    repeated_tick_deduplicated=True,restart_upgrade_deduplicated=True,paid_calls=0,real_messages=0)
if '--local-model' in sys.argv:
    from collections import Counter
    scratch_root=live.ROOT
    try:
        live.ROOT=full
        scored=live._tarot_scores(selected['rows'],selected['p_day'],work/'local_model')
        assert set(scored)=={r['code'] for r in selected['rows']}
        leaders=live.partition(deepcopy(selected['rows']),scored)
        result['local_model']=dict(actual_frozen_inference=True,rows=len(scored),selected_count=len(leaders),
            outcomes=dict(Counter(r.get('reason') or r.get('arm') or 'UNKNOWN' for r in scored.values())))
    finally:
        live.ROOT=scratch_root
(report/'selection_chain.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=False))
