"""User strategy events, distinct from certified Chan Theory buy points."""
from copy import deepcopy
from threading import RLock

from full.structure_facts import VERSION
from rules_lab.paths import STATE, atomic_write_json, canonical_sha, read_json

STORE = STATE / 'pullback_structure'
LOCK = RLock()


def step(state, bar, facts):
    """Advance once per complete 5m close using the same-cutoff fact snapshot."""
    s = deepcopy(state or {})
    at = bar['ts']
    if at <= s.get('last_at', 0) or bar.get('complete') is False:
        return s, []
    events = []
    q = facts.get('qualification')
    reference = facts['previous_close']
    price = bar['close']
    in_band = any(z['lower'] <= price <= z['upper'] for z in facts['zones'])
    green = price < reference
    mark = facts.get('bottom')
    fresh = mark and mark['known_at'] == at
    top = facts.get('top')
    day = at//1000000

    def emit(kind, **details):
        identity = dict(code=facts['code'], round=s['round'], kind=kind)
        event = dict(identity, id=canonical_sha(identity), at=at, endpoint_at=(mark or {}).get('extreme_at'),
                     version=VERSION, facts_sha=facts['sha256'], price=price, green=green, in_band=in_band,
                     rule_ref=facts['rule_ref'], R=deepcopy(s.get('R')), F0=deepcopy(s.get('F0')),
                     periods=deepcopy(facts.get('periods') or {}),
                     daily_qualification=deepcopy(q),
                     strategy_label='用户策略；非已认证缠论趋势背驰买点',
                     note='当前不在黄金带内' if not in_band else '当前在冻结黄金带内', **details)
        events.append(event)

    if facts.get('gap_before') and facts['gap_before'] > s.get('last_at', 0):
        if s.get('round'):
            emit('INVALIDATED', reason='MINUTE_GAP')
        s.update(F0=None, top=None, observed_at=None, round=None, decline_day=None,
                 buy_reported=False, status='WAIT_AFTER_MINUTE_GAP')

    if not q or q['known_at'] >= day*1000000+93000:
        s.update(last_at=at, status='WAIT_DAILY_QUALIFICATION')
        return s, events
    root = s.get('R')
    if root is None:
        s['R'] = deepcopy(facts.get('structural_reference')) or dict(
            low=q['low'], extreme_at=q['low_at'], known_at=q['known_at'], source='DAILY_QUALIFICATION')
        root = s['R']
    broken = root.get('broken_at')
    if not broken and bar['low'] < root['low']-1e-7:
        root['broken_at'] = at
        broken = at
    if ((s.get('F0') and bar['low'] < s['F0']['price']-1e-7)
            or (broken and not s.get('root_broken_handled'))):
        if s.get('round'):
            emit('INVALIDATED', reason='F0_BROKEN' if s.get('F0') and bar['low'] < s['F0']['price']-1e-7 else 'R_BROKEN')
        s.update(F0=None, top=None, status='WAIT_NEW_STRUCTURE', root_broken_handled=bool(broken),
                 invalidated_at=at, observed_at=at, round=None, buy_reported=False)
    if broken and fresh and mark['extreme_at'] >= broken:
        s['R'] = dict(low=mark['price'], extreme_at=mark['extreme_at'], known_at=at,
                      source='VISIBLE_MINUTE_BOTTOM')
        s['root_broken_handled'] = False
    # One initial decline per trading day; ordinary subsequent retests retain the round.
    if round(1-price/reference, 12) > .03 and s.get('decline_day') != day:
        s.update(decline_day=day, observed_at=at, round=f"{facts['code']}:{at}",
                 F0=None, top=None, buy_reported=False, historical_broken_at=None, status='OBSERVING')
    if not s.get('observed_at'):
        s.update(last_at=at, last_close=price, status='WAIT_INITIAL_DECLINE')
        return s, events
    historical = facts.get('historical_low')
    if historical is not None and bar['low'] < historical-1e-7:
        s.setdefault('historical_broken_at', at)
        if s['historical_broken_at'] is None:
            s['historical_broken_at'] = at
    if fresh and mark['extreme_at'] >= s['observed_at'] and green:
        if s.get('round') is None:
            s['round'] = f"{facts['code']}:{at}"
        if s.get('F0') is None and not s['R'].get('broken_at'):
            s.update(F0=deepcopy(mark), top=None, status='WAIT_REBOUND')
            if (not s.get('buy_reported') and s.get('historical_broken_at')
                    and mark['extreme_at'] >= s['historical_broken_at']):
                emit('FIRST_TRIAL', executable_in_band=in_band)
                s.update(buy_reported=True, status='FIRST_TRIAL_REPORTED')
            else:
                emit('OBSERVATION', message='可能形成买点，留意观察')
    f0 = s.get('F0')
    if f0 and top and top['known_at'] > f0['known_at'] and top['extreme_at'] >= f0['known_at']:
        s['top'] = deepcopy(top)
    rebound = s.get('top')
    if f0 and rebound and at > rebound['known_at'] and not s.get('buy_reported'):
        root_ok = not s['R'].get('broken_at') and bar['low'] >= max(f0['price'], s['R']['low'])-1e-7
        a = fresh and mark['extreme_at'] > rebound['extreme_at'] and mark['price'] >= max(f0['price'], s['R']['low'])-1e-7
        b = s.get('last_close') is not None and price < s['last_close']-1e-7
        if root_ok and green and in_band and facts.get('rule_allowed') is True and (a or b):
            emit('BUY_POINT', method='A' if a else 'B', executable_in_band=True)
            s.update(buy_reported=True, status='BUY_REPORTED')
    s.update(last_at=at, last_close=price, qualification_known_at=q['known_at'])
    return s, events


def advance(code, bars_and_facts):
    """State, immutable facts and event ledger commit together; replay never resends."""
    if len(code) != 6 or not code.isdigit():
        raise ValueError('STOCK_CODE')
    path = STORE / (code + '.json')
    with LOCK:
        book = read_json(path) if path.exists() else dict(state={}, events={}, facts={})
        emitted = []
        for bar, facts in bars_and_facts:
            state, events = step(book['state'], bar, facts)
            book['state'] = state
            for event in events:
                if event['id'] not in book['events']:
                    book['events'][event['id']] = dict(event, delivery='QUEUED')
                    book['facts'][facts['sha256']] = facts
                    emitted.append(book['events'][event['id']])
        atomic_write_json(path, book)
    return book, emitted
