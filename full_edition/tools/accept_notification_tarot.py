"""Read-only delivery validation; credentials are tested locally without network calls."""
from pathlib import Path
import hashlib
import json
import os
import sys
import yaml

runtime=Path(sys.argv[1]).resolve()
report=Path(sys.argv[2]).resolve()
full=runtime/'stagazer_r/full_edition'
sys.path[:0]=[str(full),str(runtime/'stargazer_desktop'),str(runtime/'stargazer_ml/v5_hybrid/risk_r0_v1'),
               str(runtime/'stargazer_ml/v5_hybrid/green_common_profile')]
identity=json.loads((runtime.parent/'runtime_identity.json').read_bytes())
previous=Path(sys.argv[3]).resolve()
production=Path('D:/stargazer/stargazer_desktop/dist')

def sha(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

import paths
paths.APP_DIR=str(runtime/'stargazer_desktop/dist');paths.FROZEN=True
import deepseek_api
key=deepseek_api.get_key()
assert key.startswith('sk-') and len(key)>=20
del key
assert sha(deepseek_api.key_path())==sha(production/'.secrets/deepseek.dpapi')
from full.push_config import public_view,load
cfg=load()
prod=yaml.safe_load((production/'config.yaml').read_text(encoding='utf-8'))
assert cfg['channel']=='dingtalk'
assert cfg['dingtalk_webhook']==prod['push']['dingtalk_webhook']
assert cfg['dingtalk_secret']==prod['push']['dingtalk_secret']
view=public_view()
assert set(view)=={'channel','dingtalk_webhook_set','dingtalk_secret_set','pushplus_token_set'}
classic_cfg=yaml.safe_load((runtime/'stargazer_desktop/dist/config.yaml').read_text(encoding='utf-8'))
defaults=dict(enabled=True,time='09:00',use_llm=True,persona='klein')
assert defaults|classic_cfg['push']['daily_tarot']==defaults|prod['push'].get('daily_tarot',{})
assert not classic_cfg['push']['enabled']
plans_equal={}
for name in ('trade_plan.json','watchlist.json'):
    plans_equal[name]=sha(runtime/'stargazer_desktop/dist/data'/name)==sha(previous/'stargazer_desktop/dist/data'/name)
assert all(plans_equal.values()),plans_equal
published=full/'run/state/rules/published'
old_published=previous/'stagazer_r/full_edition/run/state/rules/published'
assert all(sha(file)==sha(published/file.name) for file in old_published.glob('*.json'))
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
mutable_prefix='stagazer_r/full_edition/snapshot/'
immutable={name:entry for name,entry in inventory.items() if not name.startswith(mutable_prefix)}
assert all(sha(runtime/name)==entry['sha256'] for name,entry in immutable.items())
assert not any('.secrets/' in name or name.endswith('/config.yaml') for name in inventory)
from full import daily_tarot_task,notification_journal
assert Path(daily_tarot_task.__file__).is_relative_to(runtime)
import daily_tarot_v1
assert sha(Path(daily_tarot_v1.__file__))==sha(Path('D:/stargazer/stargazer_desktop/daily_tarot_v1.py'))
from full.trial_migration import migrate
before={p:sha(p) for p in [deepseek_api.key_path(),full/'data/push_config.json',runtime/'stargazer_desktop/dist/config.yaml',full/'data/trial_import.json']}
migrate(runtime,previous,production,new_config=False)
assert all(sha(path)==digest for path,digest in before.items()),'Restart changed saved settings'
data=dict(ok=True,runtime=str(runtime),deepseek_dpapi_usable=True,unified_dingtalk_matches_existing=True,
          public_configuration_only_has_presence_flags=True,daily_tarot_settings=classic_cfg['push']['daily_tarot'],
          legacy_patrol_remains_disabled=True,plans_and_watchlist_equal=plans_equal,published_versions_unchanged=True,
          immutable_payload_files_verified=len(immutable),daily_tarot_module_unchanged=True,
          restart_settings_unchanged=True,paid_calls=0,real_messages=0)
report.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(data,ensure_ascii=False))
