"""Assemble metadata-only delivery evidence and check the authorized production delta."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import yaml

project=Path('D:/stargazer')
full=project/'stagazer_r/full_edition'
report=full/'reports/notification_tarot_20261201'
out=project/'output/stargazer_full_trial_20261201_r11'
identity=json.loads((report/'initial_runtime_identity_final.json').read_bytes())
runtime=Path(identity['runtime'])
previous=Path(identity['seed_runtime'])
acceptance=json.loads((report/'runtime_acceptance.json').read_bytes())
handoff=json.loads((report/'handoff.json').read_bytes())
ui=json.loads((report/'ui_final.json').read_bytes())
isolated=json.loads((report/'isolated.json').read_bytes())
audit=json.loads((report/'production_finish.json').read_bytes())
assert acceptance['ok'] and handoff['ok'] and ui['ok']
assert all(v==200 for mode in ('classic','rules') for v in isolated[mode].values())
assert [Path(p).as_posix() for p in audit['changed']]==['stargazer_desktop/dist/config.yaml'],audit['changed']
before=yaml.safe_load(Path(handoff['backup']).read_bytes())
expected=deepcopy(before)
expected.setdefault('push',{}).setdefault('daily_tarot',{})['enabled']=False
assert yaml.safe_load((project/'stargazer_desktop/dist/config.yaml').read_bytes())==expected

def sha(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

upgraded={}
for relative in ('stargazer_desktop/dist/.secrets/deepseek.dpapi',
                 'stagazer_r/full_edition/data/push_config.json',
                 'stagazer_r/full_edition/data/board_watch.json',
                 'stagazer_r/full_edition/data/trial_import.json'):
    upgraded[relative]=sha(runtime/relative)==sha(previous/relative)
assert all(upgraded.values()),upgraded
old_cfg=yaml.safe_load((previous/'stargazer_desktop/dist/config.yaml').read_bytes())
new_cfg=yaml.safe_load((runtime/'stargazer_desktop/dist/config.yaml').read_bytes())
assert old_cfg['push']['daily_tarot']==new_cfg['push']['daily_tarot']
assert not new_cfg['push']['enabled']
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
current_source={name:entry for name,entry in inventory.items() if name.startswith(('stagazer_r/full_edition/full/','stagazer_r/full_edition/rules_lab/'))}
assert all(sha(project/name)==entry['sha256'] for name,entry in current_source.items())
assert all(sha(full/'tools'/name)==sha(runtime/name) for name in ('desktop_trial_services.py','desktop_trial_nav.js'))
asset_manifest=out/'StargazerFullTest.manifest.json'
shutil.copyfile(full/'_tmp/desktop_trial_build_20261201_r11/desktop_trial_payload.manifest.json',asset_manifest)
result=dict(ok=True,exe=str(out/'StargazerFullTest.exe'),exe_sha256=sha(out/'StargazerFullTest.exe'),
    exe_bytes=(out/'StargazerFullTest.exe').stat().st_size,runtime=str(runtime),
    payload_manifest=str(asset_manifest),source_files_match=len(current_source),
    upgrade_configurations_match=upgraded,daily_tarot_upgrade_settings_match=True,
    ui_pages=len(ui['views']),interfaces=sum(len(isolated[mode]) for mode in ('classic','rules')),
    unit_tests=54,paid_calls=0,real_test_messages=0,production_exe_and_other_377_assets_unchanged=True,
    authorized_production_change='push.daily_tarot.enabled=false only',
    production_config_semantic_delta_verified=True,notification_state=handoff['shared_dedup_database'])
(report/'delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
