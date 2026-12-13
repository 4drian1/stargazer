"""Remove only isolated acceptance records, then restore inherited view preferences."""
from pathlib import Path
import json
import shutil
import sys
import re

runtime=Path(sys.argv[1]).resolve()
seed=Path(sys.argv[2]).resolve()
report=Path(sys.argv[3]).resolve()
assert re.fullmatch(r'[a-f0-9]{16}',runtime.name) and runtime.parent.parent.name=='stargazer_full_trial_20261211_r61'
assert seed.is_dir() and seed!=runtime
assert runtime.is_relative_to(Path('D:/stargazer/output').resolve())
removed=[]


def checked(path):
    assert not path.is_symlink() and not path.is_junction(),str(path)
    assert path.resolve().is_relative_to(runtime) and path.resolve()!=runtime,str(path)
    return path


def restore(relative):
    target=checked(runtime/relative)
    if target.exists():
        for file in target.rglob('*'):
            checked(file)
        shutil.rmtree(target)
    origin=seed/relative
    if origin.is_dir():
        shutil.copytree(origin,target)


# All pre-existing conversations must still have their original bytes.
relative=Path('stargazer_desktop/dist/data/assistant')
original=seed/relative
current=runtime/relative
for file in original.rglob('*'):
    if file.is_file():
        assert (current/file.relative_to(original)).read_bytes()==file.read_bytes(),str(file)
for file in current.rglob('*'):
    if file.is_file() and not (original/file.relative_to(current)).exists():
        assert file.name.startswith('chat_session_') and file.suffix=='.jsonl',str(file)
        assert all(json.loads(line).get('role')=='system' for line in file.read_text('utf-8').splitlines() if line.strip()),str(file)
        removed.append(str(file.relative_to(runtime)))
        checked(file).unlink()

for name in ('chart_views','chart_annotations','chat_sessions','status_reports','background_tasks','agent_evidence','agent_artifacts'):
    restore(Path('stagazer_r/full_edition/run/state')/name)

folder=runtime/'stagazer_r/full_edition/reports'
for pattern in ('cohort_*.json','factor_*.json','mining_*.json'):
    for file in folder.glob(pattern):
        origin=seed/file.relative_to(runtime)
        if origin.exists():
            shutil.copy2(origin,file)
        else:
            removed.append(str(file.relative_to(runtime)));checked(file).unlink()
for relative in ('_acceptance','stagazer_r/full_edition/_tmp'):
    target=checked(runtime/relative)
    if target.exists():
        for file in target.rglob('*'):checked(file)
        shutil.rmtree(target)

value=dict(ok=True,original_conversations_preserved=True,inherited_view_preferences_restored=True,
           acceptance_sessions_removed=len(removed),paid_calls=0,real_messages=0)
(report/'cleanup.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(value))
