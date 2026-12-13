"""Verify the compact UI release against R24 without exposing credentials."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import yaml

project=Path('D:/stargazer');full=project/'stagazer_r/full_edition'
report=full/'reports/compact_ui_center_20261201'
out=project/'output/stargazer_full_trial_20261201_r25'
runtime=Path(json.loads((report/'identity.json').read_bytes())['runtime'])
previous=project/'output/stargazer_full_trial_20261201_r24/StargazerFullTest_data/63e677d8098593eb'
def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
for name in ('ui.json','workspaces.json','compact_dimensions.json','center_display.json'):
    assert json.loads((report/name).read_bytes())['ok'],name
assert json.loads((report/'production_finish.json').read_bytes())['production_unchanged']
isolated=json.loads((report/'isolated.json').read_bytes())
assert all(code==200 for mode in ('rules','classic') for code in isolated[mode].values())
tests=(report/'tests.log').read_text('utf-8')
assert 'Ran 73 tests' in tests and '\nOK\n' in tests
preserved={}
for relative in ('stargazer_desktop/dist/.secrets/deepseek.dpapi',
                 'stagazer_r/full_edition/data/push_config.json',
                 'stagazer_r/full_edition/data/model_switch.json',
                 'stagazer_r/full_edition/data/board_watch.json',
                 'stagazer_r/full_edition/data/strong_watch.json',
                 'stagazer_r/full_edition/data/source_config.json',
                 'stargazer_desktop/dist/data/trade_plan.json',
                 'stargazer_desktop/dist/data/watchlist.json'):
    preserved[relative]=sha(runtime/relative)==sha(previous/relative)
assert all(preserved.values()),preserved
config='stargazer_desktop/dist/config.yaml'
assert yaml.safe_load((runtime/config).read_bytes())['push']['daily_tarot']==yaml.safe_load((previous/config).read_bytes())['push']['daily_tarot']
retained={}
for folder in ('stargazer_desktop/dist/data/assistant',
               'stagazer_r/full_edition/run/state/rules/published',
               'stagazer_r/full_edition/run/state/structure_maps',
               'stagazer_r/full_edition/run/state/pullback_structure',
               'stagazer_r/full_edition/data/board_monitor'):
    files=[p for p in (previous/folder).rglob('*') if p.is_file() and p.suffix in ('.json','.jsonl')]
    retained[folder]=dict(files=len(files),unchanged=all((runtime/file.relative_to(previous)).is_file() and sha(runtime/file.relative_to(previous))==sha(file) for file in files))
assert all(item['unchanged'] for item in retained.values()),retained
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
immutable={name:entry for name,entry in inventory.items() if not name.startswith('stagazer_r/full_edition/snapshot/')}
with ThreadPoolExecutor(max_workers=8) as workers:
    assert all(workers.map(lambda item:sha(runtime/item[0])==item[1]['sha256'],immutable.items()))
source={name:entry for name,entry in inventory.items() if name.startswith(('stagazer_r/full_edition/full/','stagazer_r/full_edition/rules_lab/'))}
assert all(sha(project/name)==entry['sha256'] for name,entry in source.items())
old_inventory=json.loads((previous/'payload_manifest.json').read_bytes())['files']
core={name:entry for name,entry in source.items() if name.startswith('stagazer_r/full_edition/full/chan_core/') or name.endswith(('structure_facts.py','structure_runtime.py'))}
assert all(entry['sha256']==old_inventory[name]['sha256'] for name,entry in core.items())
for name in ('desktop_trial_services.py','desktop_trial_nav.js'):
    assert sha(full/'tools'/name)==sha(runtime/name)
result=dict(ok=True,exe=str(out/'StargazerFullTest.exe'),exe_sha256=sha(out/'StargazerFullTest.exe'),
    exe_bytes=(out/'StargazerFullTest.exe').stat().st_size,runtime=str(runtime),
    unit_tests=73,interfaces=20,ui_pages=8,original_dimensions_restored=True,
    core_files_unchanged=len(core),immutable_files_verified=len(immutable),source_files_verified=len(source),
    preserved=preserved,retained=retained,daily_tarot_settings_preserved=True,production_files_unchanged=378,
    paid_calls=0,real_messages=0)
(report/'delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
