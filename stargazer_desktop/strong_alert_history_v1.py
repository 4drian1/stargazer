"""Manual, reversible archival of closed strong-pool alert days."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from cross_process_lock_v1 import FileLock

_ACTIVE = {'PRE_SEND_RESERVED', 'SENDING', 'PROCESSING', 'PENDING', 'WAIT_REVERIFY', 'RECORDED'}


def _read(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def _digest(rows):
    return sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _archive_path(root, day):
    return root/'alert_history'/f'{day}.json'


def _load_archive(path):
    value = _read(path)
    if not value:
        return {}
    rows = value['rows']
    if value['day'] != int(path.stem) or value['sha256'] != _digest(rows):
        raise ValueError('STRONG_ALERT_HISTORY_HASH:' + path.name)
    return rows


def _consistent_merge(prior, rows):
    if any(key in prior and prior[key] != item for key, item in rows.items()):
        raise ValueError('STRONG_ALERT_HISTORY_CONFLICT')
    return {**prior, **rows}


def read(root, day=None):
    root = Path(root)
    # Snapshot active rows first. An archive published concurrently is merged by ID.
    active = _read(root/'alerts.json')
    if day is not None:
        rows = {key: item for key, item in active.items() if str(item.get('cutoff', ''))[:8] == str(day)}
        return _consistent_merge(_load_archive(_archive_path(root, day)), rows)
    result = {}
    for path in sorted((root/'alert_history').glob('????????.json')):
        result = _consistent_merge(result, _load_archive(path))
    return _consistent_merge(result, active)


def archive_day(root, day, now=None):
    from pentacles_monitor import atomic_json

    root = Path(root)
    day = int(day)
    datetime.strptime(str(day), '%Y%m%d')
    if day >= int((now or datetime.now()).strftime('%Y%m%d')):
        raise ValueError('STRONG_ALERT_HISTORY_CURRENT_DAY_PROTECTED')
    active_path = root/'alerts.json'
    target = _archive_path(root, day)
    with FileLock(active_path):
        active = _read(active_path)
        prior = _load_archive(target)
        rows = {key: item for key, item in active.items() if str(item.get('cutoff', ''))[:8] == str(day)}
        if any(item.get('delivery') in _ACTIVE or (item.get('supplement') or {}).get('status') in _ACTIVE
               for item in rows.values()):
            raise ValueError('STRONG_ALERT_HISTORY_DELIVERY_UNFINISHED')
        if not rows:
            return dict(day=day, archived=len(prior), moved=0, path=str(target) if prior else None)
        merged = _consistent_merge(prior, rows)
        atomic_json(target, dict(day=day, rows=merged, sha256=_digest(merged)))
        if _load_archive(target) != merged:
            raise ValueError('STRONG_ALERT_HISTORY_READBACK')
        atomic_json(active_path, {key: item for key, item in active.items() if key not in rows})
    return dict(day=day, archived=len(merged), moved=len(rows), path=str(target))


def main():
    import argparse
    from collections import Counter
    from strong_sector_watch_v1 import root

    parser = argparse.ArgumentParser(description='手动管理强势池提醒账本，归档保留原始回执')
    parser.add_argument('--archive-day', type=int, metavar='YYYYMMDD')
    args = parser.parse_args()
    folder = root()
    if args.archive_day:
        packet = archive_day(folder, args.archive_day)
    else:
        live = _read(folder/'alerts.json')
        packet = dict(active=str(folder/'alerts.json'),
                      by_day=Counter(str(item.get('cutoff', ''))[:8] for item in live.values()),
                      archives=[str(path) for path in sorted((folder/'alert_history').glob('????????.json'))])
    print(json.dumps(packet, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
