"""Preserve the user's updated trial snapshot in the already isolated delivery directory."""
from pathlib import Path
import hashlib
import json
import shutil

PROJECT=Path('D:/stargazer')
FULL=PROJECT/'stagazer_r/full_edition'
REPORT=FULL/'reports/refinements_20261130'
OUT=PROJECT/'output/stargazer_full_trial_20261130_r9'
identity=json.loads((OUT/'StargazerFullTest_data/runtime_identity.json').read_bytes())
runtime=Path(identity['runtime'])
target=runtime/'stagazer_r/full_edition'
original=PROJECT/'output/stargazer_full_trial_20261130_r5/StargazerFullTest_data/8945c06abbc99984'
source=original/'stagazer_r/full_edition'

def sha(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

manifest=json.loads((source/'snapshot/snapshot_manifest.json').read_bytes())
for name,want in manifest['data_sha256'].items():
    assert sha(source/'snapshot'/name)==want,name
fingerprint=hashlib.sha256(json.dumps({k:v for k,v in manifest.items() if k!='snapshot_fingerprint'},
    sort_keys=True,ensure_ascii=False).encode()).hexdigest()
assert fingerprint==manifest['snapshot_fingerprint']
copied=[]
for file in (source/'snapshot').iterdir():
    if not file.is_file():
        continue
    dest=target/'snapshot'/file.name
    if not dest.is_file() or sha(dest)!=sha(file):
        staged=dest.with_suffix(dest.suffix+'.seed-tmp')
        shutil.copyfile(file,staged)
        staged.replace(dest)
        copied.append(str(dest.relative_to(runtime)))
pool=json.loads((source/'data/strong_pool.json').read_bytes())
assert pool['data_date']==manifest['daily_through']==20261130
shutil.copyfile(source/'data/strong_pool.json',target/'data/strong_pool.json')
for name,want in manifest['data_sha256'].items():
    assert sha(target/'snapshot'/name)==want,name
checks={}
for relative in ('data/source_config.json','data/model_switch.json','data/strong_watch.json',
                 'run/state/live_selection/latest.json'):
    checks[relative]=sha(source/relative)==sha(target/relative)
assert all(checks.values()),checks
for file in (source/'run/state/live_selection').glob('*.json'):
    assert sha(file)==sha(target/'run/state/live_selection'/file.name),file.name
for name in ('trade_plan.json','watchlist.json'):
    old=original/'stargazer_desktop/dist/data'/name
    new=runtime/'stargazer_desktop/dist/data'/name
    assert sha(old)==sha(new),name
inventory=json.loads((runtime/'payload_manifest.json').read_bytes())['files']
immutable={n:v for n,v in inventory.items() if not n.startswith('stagazer_r/full_edition/snapshot/')}
assert all(sha(runtime/n)==v['sha256'] for n,v in immutable.items())
source_matches={}
for name,entry in immutable.items():
    if name.startswith('stagazer_r/full_edition/full/') or name.startswith('stagazer_r/full_edition/rules_lab/'):
        local=PROJECT/name
        source_matches[name]=sha(local)==entry['sha256']
assert all(source_matches.values())
asset_manifest=OUT/'StargazerFullTest.manifest.json'
shutil.copyfile(FULL/'_tmp/desktop_trial_build_20261130_r9/desktop_trial_payload.manifest.json',asset_manifest)
result=dict(exe=str(OUT/'StargazerFullTest.exe'),exe_sha256=sha(OUT/'StargazerFullTest.exe'),
    bytes=(OUT/'StargazerFullTest.exe').stat().st_size,runtime=str(runtime),
    updated_snapshot_source=str(source/'snapshot'),updated_snapshot_through=manifest['daily_through'],
    copied_snapshot_files=copied,snapshot_fingerprint=manifest['snapshot_fingerprint'],
    snapshot_data_hashes_verified=True,strong_pool_day=pool['data_date'],
    source_matches=len(source_matches),immutable_payload_files_verified=len(immutable),
    saved_preferences_match=checks,plans_and_watchlist_preserved=True,
    product_source_unchanged=True)
(REPORT/'delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
