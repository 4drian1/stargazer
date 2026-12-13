"""Index risk events from frozen strong pressure and completed fractal evidence."""
from datetime import datetime
from threading import RLock

from full.structure_facts import INDEX
from rules_lab.paths import STATE, atomic_write_json, canonical_sha, read_json

LOCK = RLock()
STORE = STATE/'index_structure_events'


def risk_events(view):
    cutoff = view['cutoff']
    bands = view.get('positions', {}).get('bands', [])
    previous = view['map'].get('previous_close')
    if not previous:
        return []
    events = []
    for period, marks in [('5',view['structure']['fractals']), ('15',view['periods']['15'].get('fractals', []))]:
        for mark in marks:
            if (mark['side'] != 'TOP' or mark['known_at'] > cutoff
                    or mark['known_at']//1000000 != cutoff//1000000):
                continue
            # The actual frozen pressure zone is the proximity definition;
            # there is no extra, unapproved percent-distance threshold.
            pressure = next((b for b in bands if b['lower'] <= mark['price'] <= b['upper'] and b['upper'] >= view['price']), None)
            if not pressure:
                continue
            ident = canonical_sha(dict(code=view['code'], period=period, endpoint=mark['extreme_at'],
                                       map=view['map']['sha256']))
            events.append(dict(id=ident, code=view['code'], name=view['code'], kind='STRUCTURE_INDEX_RISK',
                at=str(mark['known_at']), endpoint_at=mark['extreme_at'], period=period,
                pressure=pressure, price=view['price'], quote=dict(price=view['price'], prev=previous, time=str(mark['known_at'])),
                note='黄金压力区已收盘顶分型，结构风险提示；非正式第三类卖点。',
                facts_sha=view['sha256'], binding_sha=view['map']['sha256'], lower=pressure['lower'],
                upper=pressure['upper'], boards=[], source='对应指数结构', priority='结构风险',
                indicator_status='NOT_REQUIRED', attempts=0, next_band=None, rule_ref='CARRY_FILTER',
                delivery='PENDING', green=view['price']<previous, in_band=True))
    return events


def tick(now, reader=None):
    from full.structure_runtime import snapshot
    from full import board_monitor
    if not board_monitor._session(now):
        return
    cutoff = int(now.strftime('%Y%m%d%H%M%S'))
    for code in INDEX:
        try:
            view = reader(code,cutoff) if reader else snapshot(code,cutoff,refresh=True)
            events = risk_events(view)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        with LOCK:
            path = STORE/(code+'.json')
            book = read_json(path) if path.exists() else dict(events={})
            unseen = [e for e in events if e['id'] not in book['events']]
            if not unseen:
                continue
            for event in unseen:
                known = datetime.strptime(event['at'], '%Y%m%d%H%M%S').replace(tzinfo=now.tzinfo)
                if (now-known).total_seconds() > 120:
                    event['delivery'] = 'LOCAL_ONLY'
                book['events'][event['id']] = event
            atomic_write_json(path, book)
        with board_monitor.LOCK:
            path = board_monitor._file(now)
            doc = board_monitor.pool._read(path)
            doc.setdefault('alerts', {}).update({e['id']:e for e in unseen})
            atomic_write_json(path, doc)
