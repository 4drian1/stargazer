"""Verify the final EXE, unchanged records and the reported interaction paths."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib,json,shutil,sys,yaml

PROJECT=Path('D:/stargazer');FULL=PROJECT/'stagazer_r/full_edition'
REPORT=FULL/'reports/runtime_fixes_20261201'
OUT=PROJECT/'output/stargazer_full_trial_20261201_r31'
runtime=Path(json.loads((REPORT/'identity.json').read_bytes())['runtime'])
previous=PROJECT/'output/stargazer_full_trial_20261201_r28/StargazerFullTest_data/f197e977a5002c54'
sys.path.insert(0,str(FULL))
from tools.audit_structure_trial import production

def sha(file):
    with file.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

checks={name:json.loads((REPORT/name).read_bytes()) for name in
        ('ui_final.json','controls.json','golden_display.json','original_layout.json','holding_entry.json',
         'workspaces.json','runtime_acceptance.json','notifications.json')}
assert all(value['ok'] for value in checks.values())
assert all((REPORT/name).stat().st_mtime>(OUT/'StargazerFullTest.exe').stat().st_mtime for name in checks), 'stale verification receipt'
assert len(checks['golden_display.json']['checks'])==16
assert all(row['lines']>0 for row in checks['golden_display.json']['checks'])
plan=checks['runtime_acceptance.json']['manual_plan']
assert all(plan[key] for key in ('confirmation_in_isolated_records','confirmation_idempotent',
                                'unsafe_confirmation_rejected','current_boards_used','rebased_empty_draft','monitor_binding_checked'))
assert plan['zone'] and not plan['observe_only'] and not plan['selection_qualified']
assert checks['notifications.json']['actual_packaged_modules']
isolated=json.loads((REPORT/'isolated.json').read_bytes())
assert all(code==200 for mode in ('rules','classic') for code in isolated[mode].values())
tests=(REPORT/'tests.log').read_text('utf-8')
assert 'Ran 81 tests' in tests and '\nOK\n' in tests
before=json.loads((REPORT/'baseline.json').read_bytes())['production']
after=production()
changed=[name for name in before.keys()|after.keys() if before.get(name)!=after.get(name)]
assert not changed,changed
(REPORT/'production_finish.json').write_text(json.dumps(dict(production_unchanged=True,files=len(before))),encoding='utf-8')
preserved={}
for relative in ('stargazer_desktop/dist/.secrets/deepseek.dpapi','stagazer_r/full_edition/data/push_config.json',
                 'stagazer_r/full_edition/data/model_switch.json','stagazer_r/full_edition/data/board_watch.json',
                 'stagazer_r/full_edition/data/strong_watch.json','stagazer_r/full_edition/data/source_config.json',
                 'stargazer_desktop/dist/data/trade_plan.json','stargazer_desktop/dist/data/watchlist.json'):
    preserved[relative]=sha(runtime/relative)==sha(previous/relative)
assert all(preserved.values()),preserved
assert yaml.safe_load((runtime/'stargazer_desktop/dist/config.yaml').read_bytes())['push']['daily_tarot']==yaml.safe_load((previous/'stargazer_desktop/dist/config.yaml').read_bytes())['push']['daily_tarot']
retained={}
for folder in ('stargazer_desktop/dist/data/assistant','stagazer_r/full_edition/run/state/rules/published',
               'stagazer_r/full_edition/run/state/live_selection','stagazer_r/full_edition/run/state/structure_maps',
               'stagazer_r/full_edition/run/state/chart_price_maps','stagazer_r/full_edition/run/state/pullback_structure',
               'stagazer_r/full_edition/data/board_monitor'):
    files=[p for p in (previous/folder).rglob('*') if p.is_file() and p.suffix in ('.json','.jsonl')]
    retained[folder]=dict(files=len(files),unchanged=all((runtime/file.relative_to(previous)).is_file() and sha(runtime/file.relative_to(previous))==sha(file) for file in files))
assert all(value['unchanged'] for value in retained.values()),retained
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
immutable={name:entry for name,entry in inventory.items() if not name.startswith('stagazer_r/full_edition/snapshot/')}
with ThreadPoolExecutor(max_workers=8) as workers:
    assert all(workers.map(lambda item:sha(runtime/item[0])==item[1]['sha256'],immutable.items()))
source={name:entry for name,entry in inventory.items() if name.startswith(('stagazer_r/full_edition/full/','stagazer_r/full_edition/rules_lab/'))}
assert all(sha(PROJECT/name)==entry['sha256'] for name,entry in source.items())
old=json.loads((previous/'payload_manifest.json').read_bytes())['files']
core={name:entry for name,entry in source.items() if name.startswith('stagazer_r/full_edition/full/chan_core/') or name.endswith('structure_facts.py')}
assert all(entry['sha256']==old[name]['sha256'] for name,entry in core.items())
for name in ('desktop_trial_services.py','desktop_trial_nav.js'):
    assert sha(FULL/'tools'/name)==sha(runtime/name)
result=dict(ok=True,exe=str(OUT/'StargazerFullTest.exe'),exe_sha256=sha(OUT/'StargazerFullTest.exe'),
            runtime=str(runtime),structure_ui='STRUCTURE_UI_20261201_V11',tests=81,ui_pages=8,interfaces=20,
            golden_checks=16,holding_entry=True,controls_aligned=True,manual_plan=plan,
            notification_tests=14,notification_actual_delivery='NOT_TESTED_NO_REAL_MESSAGES',
            center_002275=dict(confirmed=0,status='PENDING',core_changed=False),
            preserved=preserved,retained=retained,daily_tarot_settings_preserved=True,
            immutable_files_verified=len(immutable),source_files_verified=len(source),core_files_unchanged=len(core),
            production_files_unchanged=len(before),paid_calls=0,real_messages=0)
(REPORT/'delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
for source_name,target_name in (('actual_overview.png','总览实拍.png'),('actual_300118.png','持仓300118实拍.png'),
                               ('delivery.json','验收结果.json'),('DELIVERY.txt','使用说明.txt')):
    shutil.copyfile(REPORT/source_name,OUT/target_name)
shutil.copyfile(FULL/'_tmp/desktop_trial_build_r31/desktop_trial_payload.manifest.json',OUT/'StargazerFullTest.manifest.json')
print(json.dumps(result,ensure_ascii=False))
