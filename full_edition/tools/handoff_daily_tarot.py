"""Authorized one-setting handoff. No AI generation, network request, or test message."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import hashlib
import json
import os
from pathlib import Path
import sys
import yaml

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
production=Path('D:/stargazer/stargazer_desktop/dist')
full=runtime/'stagazer_r/full_edition'
sys.path.insert(0,str(full))
shared=Path('D:/stargazer/output/StargazerNotificationState')
os.environ['STARGAZER_TRIAL_SHARED_STATE']=str(shared)
candidate=runtime/'stargazer_desktop/dist/config.yaml'
new=yaml.safe_load(candidate.read_text(encoding='utf-8'))
channel=json.loads((full/'data/push_config.json').read_bytes())
assert channel.get('channel')=='dingtalk' and channel.get('dingtalk_webhook')
assert (runtime/'stargazer_desktop/dist/.secrets/deepseek.dpapi').exists()
file=production/'config.yaml'
before=file.read_bytes()
original=yaml.safe_load(before)
expected=deepcopy(original)
settings=expected.setdefault('push',{}).setdefault('daily_tarot',{})
now=datetime.now(timezone(timedelta(hours=8)))
if settings.get('enabled',True) and now.strftime('%H:%M')==settings.get('time','09:00'):
    raise SystemExit('Handoff deferred: the legacy scheduled minute is in progress; no configuration was changed')
backup=shared/'backups'/('production_config_'+now.strftime('%Y%m%d_%H%M%S')+'.yaml')
backup.parent.mkdir(parents=True,exist_ok=True)
backup.write_bytes(before)
settings['enabled']=False
staged=file.with_suffix('.tarot-handoff.tmp')
staged.write_text(yaml.safe_dump(expected,allow_unicode=True,sort_keys=False),encoding='utf-8')
assert file.read_bytes()==before,'Production settings changed during handoff; original was not replaced'
staged.replace(file)
after=yaml.safe_load(file.read_text(encoding='utf-8'))
assert after==expected
from full.notification_journal import import_receipts,set_daily_owner
import_receipts(full,production)
set_daily_owner(str(candidate))
result=dict(ok=True,owner=str(runtime),production_daily_tarot_enabled=False,
            candidate_daily_tarot=new['push']['daily_tarot'],production_other_settings_unchanged=True,
            backup=str(backup),production_config_before_sha256=hashlib.sha256(before).hexdigest(),
            production_config_after_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
            shared_dedup_database=str(shared/'notifications.sqlite'),paid_calls=0,real_messages=0)
report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
