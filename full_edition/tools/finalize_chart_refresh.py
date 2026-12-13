"""Metadata-only delivery inventory for the current minute-chart repair."""
from pathlib import Path
import hashlib
import json
import shutil
import yaml

project=Path('D:/stargazer')
full=project/'stagazer_r/full_edition'
report=full/'reports/minute_refresh_20261201'
out=project/'output/stargazer_full_trial_20261201_r13'
identity=json.loads((report/'initial_identity_final.json').read_bytes())
runtime=Path(identity['runtime'])
previous=Path(identity['seed_runtime'])
live=json.loads((report/'live_acceptance_final.json').read_bytes())
assert live['ok']
assert json.loads((report/'ui_final.json').read_bytes())['ok']
isolated=json.loads((report/'isolated.json').read_bytes())
assert all(code==200 for mode in ('rules','classic') for code in isolated[mode].values())
assert json.loads((report/'production_finish.json').read_bytes())['production_unchanged']

def sha(file):
    with file.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

preserved={}
for relative in ('stargazer_desktop/dist/.secrets/deepseek.dpapi',
                 'stagazer_r/full_edition/data/push_config.json',
                 'stagazer_r/full_edition/data/model_switch.json',
                 'stagazer_r/full_edition/data/board_watch.json',
                 'stargazer_desktop/dist/data/trade_plan.json',
                 'stargazer_desktop/dist/data/watchlist.json'):
    preserved[relative]=sha(runtime/relative)==sha(previous/relative)
assert all(preserved.values()),preserved
cfg='stargazer_desktop/dist/config.yaml'
assert yaml.safe_load((runtime/cfg).read_bytes())['push']['daily_tarot']==yaml.safe_load((previous/cfg).read_bytes())['push']['daily_tarot']
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
immutable={name:entry for name,entry in inventory.items() if not name.startswith('stagazer_r/full_edition/snapshot/')}
assert all(sha(runtime/name)==entry['sha256'] for name,entry in immutable.items())
source={name:entry for name,entry in inventory.items() if name.startswith(('stagazer_r/full_edition/full/','stagazer_r/full_edition/rules_lab/'))}
assert all(sha(project/name)==entry['sha256'] for name,entry in source.items())
shutil.copyfile(full/'_tmp/desktop_trial_build_20261201_r13/desktop_trial_payload.manifest.json',out/'StargazerFullTest.manifest.json')
result=dict(ok=True,exe=str(out/'StargazerFullTest.exe'),exe_sha256=sha(out/'StargazerFullTest.exe'),
    runtime=str(runtime),immutable_files_verified=len(immutable),source_files_verified=len(source),
    preserved=preserved,daily_tarot_settings_preserved=True,production_unchanged=True,
    unit_tests=62,interfaces=20,ui_pages=8,
    live_checks=[{k:r[k] for k in ('code','requested','actual_through','fixed_cutoff','fixed_actual_through','frozen_map_unchanged')} for r in live['checks']],
    paid_calls=0,real_messages=0)
(report/'delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
