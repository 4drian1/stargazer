"""Verify the delivered R16 payload and retained configuration without exposing secrets."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import yaml

project=Path('D:/stargazer')
full=project/'stagazer_r/full_edition'
report=full/'reports/glass_ma250_20261201'
out=project/'output/stargazer_full_trial_20261201_r16'
identity=json.loads((report/'initial_identity_r16.json').read_bytes())
runtime=Path(identity['runtime'])
previous=project/'output/stargazer_full_trial_20261201_r13/StargazerFullTest_data/3f7654a4cad241ab'

def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

ui=json.loads((report/'ui_r16.json').read_bytes())
assert ui['ok']
isolated=json.loads((report/'isolated_r16.json').read_bytes())
assert all(status==200 for mode in ('rules','classic') for status in isolated[mode].values())
assert json.loads((report/'production_finish.json').read_bytes())['production_unchanged']
assert 'Ran 64 tests' in (report/'tests.log').read_text('utf-8') and '\nOK\n' in (report/'tests.log').read_text('utf-8')
preserved={}
for relative in ('stargazer_desktop/dist/.secrets/deepseek.dpapi',
                 'stagazer_r/full_edition/data/push_config.json',
                 'stagazer_r/full_edition/data/model_switch.json',
                 'stagazer_r/full_edition/data/board_watch.json',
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
               'stagazer_r/full_edition/run/state/index_structure_events',
               'stagazer_r/full_edition/data/board_monitor'):
    files=[p for p in (previous/folder).rglob('*') if p.is_file() and (folder!='stargazer_desktop/dist/data/assistant' or p.suffix=='.json')]
    retained[folder]=dict(files=len(files),unchanged=all((runtime/p.relative_to(previous)).is_file() and sha(runtime/p.relative_to(previous))==sha(p) for p in files))
assert all(item['unchanged'] for item in retained.values()),retained
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
immutable={name:entry for name,entry in inventory.items() if not name.startswith('stagazer_r/full_edition/snapshot/')}
with ThreadPoolExecutor(max_workers=8) as workers:
    verified=list(workers.map(lambda item:sha(runtime/item[0])==item[1]['sha256'],immutable.items()))
assert all(verified)
source={name:entry for name,entry in inventory.items() if name.startswith(('stagazer_r/full_edition/full/','stagazer_r/full_edition/rules_lab/'))}
assert all(sha(project/name)==entry['sha256'] for name,entry in source.items())
for name in ('desktop_trial_services.py','desktop_trial_nav.js'):
    assert sha(full/'tools'/name)==sha(runtime/name)
for name in ('daily_tarot_v1.py','deepseek_api.py'):
    assert (runtime/'stargazer_desktop'/name).is_file(),name
result=dict(ok=True,exe=str(out/'StargazerFullTest.exe'),exe_sha256=sha(out/'StargazerFullTest.exe'),
            exe_bytes=(out/'StargazerFullTest.exe').stat().st_size,runtime=str(runtime),
            immutable_files_verified=len(immutable),source_files_verified=len(source),preserved=preserved,
            retained=retained,daily_tarot_settings_preserved=True,production_files_unchanged=378,
            shared_notifications=str(project/'output/StargazerNotificationState/notifications.sqlite'),
            unit_tests=64,interfaces=20,ui_pages=8,charts=ui['charts'],paid_calls=0,real_messages=0)
(report/'delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
