"""Import authorized local settings once, without exposing credentials or sharing writable files."""
from datetime import datetime,timezone,timedelta
import json
from pathlib import Path
import shutil
import yaml


def copy_missing(source,target):
    if source.is_file() and not target.exists():
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)


def copy_database(source,target):
    if source.is_file() and not target.exists():
        import sqlite3
        from contextlib import closing
        target.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as origin, closing(sqlite3.connect(target)) as destination:
            origin.backup(destination)


def migrate(runtime, previous, production, *, new_config=False):
    full=runtime/'stagazer_r/full_edition'
    classic=runtime/'stargazer_desktop/dist'
    old_full=previous/'stagazer_r/full_edition' if previous else None
    old_classic=previous/'stargazer_desktop/dist' if previous else production
    marker=full/'data/trial_import.json'
    upgraded=bool(old_full and (old_full/'data/trial_import.json').exists())
    for base in (old_classic,production):
        copy_missing(base/'.secrets/deepseek.dpapi',classic/'.secrets/deepseek.dpapi')
    file=classic/'config.yaml'
    cfg=yaml.safe_load(file.read_text(encoding='utf-8')) or {}
    original=yaml.safe_load((production/'config.yaml').read_text(encoding='utf-8')) if (production/'config.yaml').exists() else {}
    source=yaml.safe_load((old_classic/'config.yaml').read_text(encoding='utf-8')) if upgraded else original
    push=cfg.setdefault('push',{})
    if not marker.exists() and (new_config or 'daily_tarot' not in push):
        push['daily_tarot']=dict((source.get('push') or {}).get('daily_tarot') or
                                dict(enabled=True,time='09:00',use_llm=True,persona='klein'))
    # The old patrol remains off. Only the new daily task and rule sender are wired.
    push['enabled']=False
    file.write_text(yaml.safe_dump(cfg,allow_unicode=True),encoding='utf-8')
    target=full/'data/push_config.json'
    if not target.exists():
        old=json.loads((old_full/'data/push_config.json').read_bytes()) if old_full and (old_full/'data/push_config.json').exists() else {}
        if upgraded or old.get('dingtalk_webhook') or old.get('pushplus_token'):
            value=old
        else:
            p=(original or {}).get('push') or {}
            value=dict(channel='dingtalk' if p.get('provider')=='dingtalk' and p.get('dingtalk_webhook') else 'none',
                       dingtalk_webhook=p.get('dingtalk_webhook',''),dingtalk_secret=p.get('dingtalk_secret',''))
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(value),encoding='utf-8')
    assistant_source=old_classic/'data/assistant'
    for pattern in ('*.json','*.jsonl'):
        for source_file in assistant_source.rglob(pattern):
            target_file=classic/'data/assistant'/source_file.relative_to(assistant_source)
            if not target_file.exists():
                target_file.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(source_file,target_file)
    if old_full:
        for pattern in ('factor_*.json','mining_*.json'):
            for source_file in (old_full/'reports').glob(pattern):
                copy_missing(source_file,full/'reports'/source_file.name)
        for source_file in (old_classic/'data/background_tasks').glob('*.json'):
            copy_missing(source_file,full/'run/state/background_tasks'/source_file.name)
        for source_file in (old_classic/'data/pentacles_demo/journal/plans').glob('*.json'):
            copy_missing(source_file,classic/'data/pentacles_demo/journal/plans'/source_file.name)
        for name in ('strong_pool.json','board_watch.json'):
            copy_missing(old_full/'data'/name,full/'data'/name)
        old_manifest=old_full/'snapshot/snapshot_manifest.json'
        target_manifest=full/'snapshot/snapshot_manifest.json'
        if new_config and old_manifest.exists() and target_manifest.exists():
            import hashlib
            old=json.loads(old_manifest.read_bytes())
            current=json.loads(target_manifest.read_bytes())
            if old.get('daily_through',0)>current.get('daily_through',0):
                body={k:v for k,v in old.items() if k!='snapshot_fingerprint'}
                assert hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()==old['snapshot_fingerprint']
                for name,want in old['data_sha256'].items():
                    source_file=old_full/'snapshot'/name
                    with source_file.open('rb') as stream:
                        assert hashlib.file_digest(stream,'sha256').hexdigest()==want
                    target_file=full/'snapshot'/name
                    with target_file.open('rb') as stream:
                        matches=hashlib.file_digest(stream,'sha256').hexdigest()==want
                    if not matches:
                        shutil.copyfile(source_file,target_file)
                shutil.copyfile(old_manifest,target_manifest)
        for relative in ('data/board_monitor','run/state/background_tasks','run/state/pullback_structure','run/state/index_structure_events','run/state/structure_maps','run/state/chart_price_maps','run/state/chart_annotations','run/state/research_proposals','run/state/agent_evidence','run/state/chart_views'):
            for source_file in (old_full/relative).rglob('*.json'):
                copy_missing(source_file,full/relative/source_file.relative_to(old_full/relative))
        for relative in ('run/state/agent_research','run/state/agent_batches','run/state/agent_artifacts','run/state/agent_runs'):
            for source_file in (old_full/relative).rglob('*'):
                target_file=full/relative/source_file.relative_to(old_full/relative)
                if source_file.suffix=='.sqlite':
                    copy_database(source_file,target_file)
                elif source_file.suffix in ('.json','.svg'):
                    copy_missing(source_file,target_file)
        for folder in ('chat_sessions','status_reports'):
            for source_file in (old_full/'run/state'/folder).glob('*'):
                target_file=full/'run/state'/folder/source_file.name
                if source_file.suffix=='.sqlite':
                    copy_database(source_file,target_file)
                elif source_file.suffix=='.json':
                    copy_missing(source_file,target_file)
        for pattern in ('cohort_*.json','factor_*.json','mining_*.json'):
            for source_file in (old_full/'reports').glob(pattern):
                copy_missing(source_file,full/'reports'/source_file.name)
    if not marker.exists():
        activation=(json.loads((old_full/'data/trial_import.json').read_bytes()).get('notifications_from') if upgraded else None)
        marker.write_text(json.dumps(dict(version=1,notifications_from=activation or datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'))),encoding='utf-8')
    history_marker=full/'data/tdx_history_import.json'
    if old_full:
        copy_missing(old_full/'data/tdx_history_import.json',history_marker)
    if not history_marker.exists():
        source_file=full/'data/source_config.json'
        doc=json.loads(source_file.read_bytes()) if source_file.exists() else {}
        result=dict(imported=False)
        historical=production.parents[1]/'market_data/vipdoc'
        if doc.get('source','tdx')=='tdx' and doc.get('tdx_path') and not doc.get('tdx_history_path') and historical.is_dir() and historical.resolve()!=Path(doc['tdx_path']).resolve():
            import sys
            sys.path.insert(0,str(full))
            from full.providers.tdx import TDXProvider
            candidate=TDXProvider(dict(doc,tdx_history_path=str(historical)))
            try:
                extra=False
                for code in ('SZSE','SSE','002275'):
                    current=candidate._daily_rows(candidate.root(),code,600,99999999)
                    combined=candidate.daily_rows(code,600,99999999)
                    if not current or not combined:raise ValueError('HISTORY_SAMPLE_MISSING')
                    extra=extra or combined[0]['date']<current[0]['date']
                if extra:
                    doc['tdx_history_path']=str(historical)
                    from rules_lab.paths import atomic_write_json
                    atomic_write_json(source_file,doc)
                    result=dict(imported=True,history_root=str(historical),scope='VALIDATED_DAILY_HISTORY_ONLY')
            except (OSError,ValueError,ImportError) as exc:
                result['error']=str(exc)
        history_marker.write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
    return dict(deepseek_configured=(classic/'.secrets/deepseek.dpapi').exists(),
                channel=json.loads(target.read_bytes()).get('channel'))


if __name__=='__main__':
    import sys
    print(json.dumps(migrate(Path(sys.argv[1]),Path(sys.argv[2]) if sys.argv[2] else None,
                             Path(sys.argv[3]),new_config=sys.argv[4]=='1')))
