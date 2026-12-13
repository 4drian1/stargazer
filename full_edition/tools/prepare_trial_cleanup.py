"""Prepare verified deletion targets and retain distinct user records from old trials.

This tool never deletes. A separate PowerShell pass validates and removes targets.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import sys

release=Path(sys.argv[1]).resolve();runtime=Path(sys.argv[2]).resolve();report=Path(sys.argv[3]).resolve()
project=Path('D:/stargazer').resolve();output=project/'output';full=project/'stagazer_r/full_edition'
assert release.parent==output and re.fullmatch(r'stargazer_full_trial_\d{8}_r\d+',release.name)
assert runtime.is_relative_to(release) and (runtime/'.complete').exists()
assert json.loads((report/'delivery.json').read_bytes())['ok']
roots=[output,full/'_tmp',project/'stagazer_r/full_edition_tmp']
targets=[]
for root in roots:
    if not root.is_dir():continue
    for path in root.iterdir():
        if path==release or not path.is_dir():continue
        allowed=(root==output and re.fullmatch(r'stargazer_full_trial(?:_\d{8}(?:_r\d+)?)?',path.name)) or (root!=output and path.name.startswith('desktop_trial_build'))
        if allowed:
            assert path.resolve().parent==root.resolve() and not path.is_symlink() and not path.is_junction()
            targets.append(path)

def safe_files(folder):
    if not folder.is_dir():return
    assert not folder.is_symlink() and not folder.is_junction(),str(folder)
    for base,dirs,files in os.walk(folder,followlinks=False):
        for name in dirs:
            path=Path(base)/name
            assert not path.is_symlink() and not path.is_junction(),str(path)
        for name in files:
            path=Path(base)/name
            assert not path.is_symlink() and path.resolve().is_relative_to(folder.resolve()),str(path)
            yield path

def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def records(base):
    classic=base/'stargazer_desktop/dist'
    for name in ('config.yaml','.secrets/deepseek.dpapi'):
        file=classic/name
        if file.is_file():yield file
    for folder in ('data/assistant','data/local_records','data/pentacles_demo'):
        for file in safe_files(classic/folder):
            if file.suffix.lower() in ('.json','.jsonl','.sqlite','.sqlite3','.db','.png','.svg','.md','.txt') or file.name.endswith(('-wal','-shm')):yield file
    for file in (classic/'data').glob('*.json'):yield file
    edition=base/'stagazer_r/full_edition'
    for file in safe_files(edition/'data'):
        if file.suffix.lower() in ('.json','.jsonl'):yield file
    for folder in ('rules','live_selection','chart_annotations','chart_views','research_proposals','agent_artifacts','agent_evidence','agent_runs','chat_sessions','status_reports','agent_research','agent_batches','background_tasks'):
        for file in safe_files(edition/'run/state'/folder):
            if file.suffix.lower() in ('.json','.jsonl','.sqlite','.sqlite3','.db','.svg','.png','.md','.parquet') or file.name.endswith(('-wal','-shm')):yield file
    for pattern in ('cohort_*.json','factor_*.json','mining_*.json'):
        yield from (edition/'reports').glob(pattern)

archive=release/'旧版记录保留';blobs=archive/'records';blobs.mkdir(parents=True,exist_ok=True)
current={}
retained=[];copied=0;total=0
previous_archives=[]
for candidate in targets:
    # Build intermediates contain isolated QA fixtures, not user-managed runtime data.
    if candidate.parent!=output:continue
    prior=candidate/'旧版记录保留'
    if prior.is_dir():
        original=list(safe_files(prior))
        destination=archive/'previous'/candidate.name
        shutil.copytree(prior,destination,dirs_exist_ok=True)
        for file in original:
            assert digest(file)==digest(destination/file.relative_to(prior)),str(file)
        previous_archives.append(str(destination))
    data=candidate/'StargazerFullTest_data'
    bases=[data]+[p for p in data.glob('*') if p.is_dir() and re.fullmatch('[a-f0-9]{16}',p.name)]
    for base in bases:
        if not (base/'stargazer_desktop/dist').is_dir():continue
        for file in records(base):
            sha=digest(file)
            if sha in current:
                saved=current[sha]
            else:
                saved=blobs/sha
                if not saved.exists():
                    shutil.copy2(file,saved);copied+=1
                assert digest(saved)==sha
                current[sha]=saved
            retained.append(dict(original=str(file.relative_to(project)),saved=str(saved.relative_to(release)),
                                 bytes=file.stat().st_size,sha256=sha,mtime_ns=file.stat().st_mtime_ns))
deleted_bytes=0
for folder in targets:
    for file in safe_files(folder):deleted_bytes+=file.stat().st_size
(archive/'索引.json').write_text(json.dumps(retained,ensure_ascii=False,indent=2),encoding='utf8')
(archive/'说明.txt').write_text('旧版中未与最新版重复的计划、对话、配置、标注和研究记录按内容指纹保存。索引记录原路径、保存位置与校验值，便于按需找回。凭证保持原本加密内容，不在界面回显。\n',encoding='utf8')
for row in retained:
    file=release/row['saved'];assert file.is_file() and digest(file)==row['sha256']
value=dict(ok=True,release=str(release),runtime=str(runtime),targets=[str(p.resolve()) for p in targets],
           bytes_to_remove=deleted_bytes,distinct_records_saved=copied,records_verified=len(retained),
           archive=str(archive),previous_record_archives=previous_archives,free_before=shutil.disk_usage(project).free)
(report/'cleanup_plan.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in value.items() if k!='targets'},ensure_ascii=False))
