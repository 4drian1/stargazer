"""Cross-build notification claims. Ambiguous sends are never automatically retried."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3


def database():
    from rules_lab.paths import STATE
    root=Path(os.environ.get('STARGAZER_TRIAL_SHARED_STATE') or STATE/'notification_state')
    root.mkdir(parents=True,exist_ok=True)
    return root/'notifications.sqlite'


@contextmanager
def connection():
    db=sqlite3.connect(database(),timeout=10)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, status TEXT, updated TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS owners (task TEXT PRIMARY KEY, owner TEXT)')
        yield db
        db.commit()
    finally:
        db.close()


def claim(identifier, at, *, retry_failed=False):
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT status FROM deliveries WHERE id=?',(identifier,)).fetchone()
        if row and not (retry_failed and row[0]=='FAILED'):
            return False
        db.execute('INSERT OR REPLACE INTO deliveries VALUES(?,?,?)',(identifier,'SENDING',str(at)))
        return True


def finish(identifier, status, at):
    with connection() as db:
        db.execute('UPDATE deliveries SET status=?,updated=? WHERE id=?',(status,str(at),identifier))


def status(identifier):
    with connection() as db:
        row=db.execute('SELECT status FROM deliveries WHERE id=?',(identifier,)).fetchone()
    return row[0] if row else None


def seed(identifier, state, at):
    with connection() as db:
        db.execute('INSERT OR IGNORE INTO deliveries VALUES(?,?,?)',(identifier,state,str(at)))


def set_daily_owner(owner):
    with connection() as db:
        db.execute('INSERT OR REPLACE INTO owners VALUES(?,?)',('daily_tarot',owner))


def is_daily_owner(owner):
    with connection() as db:
        row=db.execute('SELECT owner FROM owners WHERE task=?',('daily_tarot',)).fetchone()
    return row is None or row[0]==owner


def rule_key(event,key,field,day):
    import hashlib,json
    binding=event.get('binding_sha') or hashlib.sha256(json.dumps(
        {k:event.get(k) for k in ('kind','code','lower','upper','source','boards')},sort_keys=True).encode()).hexdigest()
    return 'rule:'+str(day)+':'+binding+':'+key+':'+field


def import_receipts(full, production):
    import json
    for file in (full/'data/board_monitor').glob('*.json'):
        doc=json.loads(file.read_bytes())
        for key,event in doc.get('alerts',{}).items():
            for field in ('delivery','supplement'):
                state=event.get(field)
                if state and state not in ('PENDING','QUEUED'):
                    identifier=rule_key(event,key,field,file.stem[:4]+'-'+file.stem[4:6]+'-'+file.stem[6:8])
                    seed(identifier,'UNKNOWN' if state=='SENDING' else state,str(event.get('at')))
    for file in (production/'push_receipts_v1.jsonl',production/'data/push_receipts_v1.jsonl'):
        if not file.exists():
            continue
        for line in file.read_text(encoding='utf-8').splitlines():
            try:
                row=json.loads(line)
            except ValueError:
                continue
            daily=row.get('key')=='daily_tarot' or (row.get('key')=='dingtalk' and str(row.get('title','')).startswith('今日塔罗 · '))
            if daily and row.get('wechat_enabled') and (row.get('ok') or row.get('delivery')=='UNKNOWN'):
                seed('daily_tarot:'+str(row['time'])[:10],'SENT' if row.get('ok') else 'UNKNOWN',row['time'])
