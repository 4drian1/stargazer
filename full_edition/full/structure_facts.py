"""Closed-bar structural facts shared by chart, alerts and explanation snapshots."""
from collections import defaultdict
from functools import lru_cache
import math

from full.chan_core.drawing import CausalDrawing
from full.chan_core.ownership19 import interval_reader, walk
from full.chan_core.ranges import range_details
from full.chan_core.centers import centers_on

VERSION = 'STRUCTURE_20261130_V1'
REFERENCE_ORIGIN = 20261001  # Reviewed R/F0 replay's initialization boundary, not a trading threshold.
INDEX = dict(SSE='sh999999', SZSE='sz399001', CYB='sz399006', STAR50='sh000688')


def market_for(code):
    return 'STAR50' if code.startswith('68') else 'CYB' if code.startswith('30') else (
        'SSE' if code.startswith('60') else 'SZSE' if code.startswith('00') else None)


def valid_bar(bar):
    values = [bar.get(k) for k in ('open', 'high', 'low', 'close')]
    return (all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in values)
            and bar['low'] <= min(bar['open'], bar['close']) <= max(bar['open'], bar['close']) <= bar['high'])


def grid(day, period=5):
    return [day*1000000 + (m//60)*10000 + (m%60)*100
            for start, end in ((570, 690), (780, 900)) for m in range(start+period, end+1, period)]


def aggregate(bars, period, cutoff):
    """Only complete intraday buckets; never bridge lunch, gaps or incomplete bars."""
    by_at = {}
    duplicates = set()
    for b in bars:
        if b['ts'] > cutoff or b.get('complete') is False or not valid_bar(b):
            continue
        if b['ts'] in by_at:
            duplicates.add(b['ts'])
        by_at[b['ts']] = b
    out = []
    for day in sorted({t//1000000 for t in by_at}):
        base = grid(day)
        for stop in grid(day, period):
            times = base[max(0, base.index(stop)-period//5+1):base.index(stop)+1]
            if len(times) != period//5 or any(t not in by_at or t in duplicates for t in times):
                continue
            part = [by_at[t] for t in times]
            out.append(dict(ts=stop, open=part[0]['open'], close=part[-1]['close'],
                            high=max(b['high'] for b in part), low=min(b['low'] for b in part),
                            volume=sum(b.get('volume',b.get('raw_volume',0)) for b in part) if all(b.get('volume',b.get('raw_volume',0)) is not None for b in part) else None,
                            amount=sum(b.get('amount',0) for b in part) if all(b.get('amount',0) is not None for b in part) else None,complete=True))
    return out


@lru_cache(maxsize=4)
def _calendar_index(calendar):
    days=sorted(set(calendar))
    return days,{day:i for i,day in enumerate(days)}


def daily_gaps(rows, calendar):
    days,indices=_calendar_index(tuple(calendar))
    gaps=[]
    for left,right in zip(rows,rows[1:]):
        a,b=left.get('date',left.get('ts',0)//1000000),right.get('date',right.get('ts',0)//1000000)
        if a in indices and b in indices and indices[b]>indices[a]+1:
            missing=days[indices[a]+1:indices[b]]
            gaps.append(dict(previous=a,next=b,missing_days=len(missing),first_missing=missing[0],last_missing=missing[-1]))
    return gaps


def draw(bars, cutoff, period=5, calendar=()):
    """Keep first-visible marks immutable, and sealed marks separately identifiable."""
    clock = CausalDrawing()
    marks, sealed, tails, resets = {}, {}, [], []
    chains, tape = defaultdict(list), {}
    last = None
    island = 0
    daily_breaks={g['next']:g for g in daily_gaps([b for b in bars if b['ts']<=cutoff and b.get('complete') is not False],calendar)} if not period else {}
    for raw in bars:
        if raw['ts'] > cutoff or raw.get('complete') is False:
            continue
        b = dict(raw)
        at = b['ts']
        if last is not None and at <= last:
            raise ValueError('STRUCTURE_NON_MONOTONIC_OR_DUPLICATE')
        gap = not valid_bar(b)
        if not period and at//1000000 in daily_breaks:
            gap=True
        if period and last:
            day, prev = at//1000000, last//1000000
            if day == prev:
                expected = grid(day, period)
                gap |= last not in expected or at not in expected or expected.index(at) != expected.index(last)+1
            elif calendar:
                gap |= (prev not in calendar or day not in calendar or calendar.index(day) != calendar.index(prev)+1
                        or last%1000000 != 150000 or at%1000000 != 93000+period*100)
        if gap:
            clock = CausalDrawing()
            island += 1
            tails=[]
            resets.append(dict(at=at, reason='DAILY_CALENDAR_GAP' if not period and at//1000000 in daily_breaks else 'MISSING_OR_INVALID_BAR',
                               **(daily_breaks.get(at//1000000,{}) if not period else {})))
        last = at
        if not valid_bar(b):
            continue
        old_chain=clock.chain
        step = clock.push(b)
        if clock.chain!=old_chain:
            tails=[]
        tape[at] = b
        mark = step.get('candidate_fractal')
        if mark:
            key = (island, mark['side'], mark['extreme_at'])
            if key not in marks:
                marks[key] = dict(mark, known_at=mark['candidate_at'], island=island,
                                  visibility='RIGHT_BAR_CLOSED', sealed_at=None)
        mark = step.get('confirmed_fractal')
        if mark:
            key = (island, mark['side'], mark['extreme_at'])
            sealed[key] = mark['confirmed_at']
        pen = step.get('last_settled_pen')
        if pen and pen['settled_at'] == at:
            chains[(island, clock.chain)].append(dict(pen, island=island, chain=clock.chain))
        tail = step.get('drawable_tail_pen')
        if tail:
            tails = [dict(tail, confirmed=False, known_at=tail['drawable_at'])]
    moves, centers, pending, pending_segments = [], [], [], []
    for key, pens in chains.items():
        turns, journal, _ = walk(pens, interval_reader(tape))
        movements, _ = range_details(turns, pens, tape)
        book = centers_on(movements, cutoff)
        moves.extend(dict(m, chain_key=list(key), confirmed=True) for m in movements)
        for event in book['events']:
            if event['kind'] != 'CENTER_FORMED':
                continue
            center = dict(event['center'], chain_key=list(key), number=event['number'])
            center['extension_ended_at'] = next((e['known_at'] for e in book['events']
                if e['kind'] == 'EXTENSION_BROKEN' and e.get('center_number') == event['number']), None)
            center['display_end_at']=max([center['end_at']]+[e['segment_end'] for e in book['events']
                if e['kind'] in ('EXTENSION','EXTENSION_EDGE') and e.get('center_number')==event['number']])
            centers.append(center)
        if journal:
            pending.append(dict(chain_key=list(key), **journal[-1]))
            if list(key)==[island,clock.chain]:
                from full.chan_core.ownership19 import seed
                rest=[p for p in pens if p['start_at']>=journal[-1]['tail_start_at']]
                if rest and seed(rest):
                    start=rest[0]
                    points=[(p['end_price'],p['end_at']) for p in rest]
                    rising=start['end_price']>start['start_price']
                    price,end=(max(points) if rising else min(points))
                    if end>start['start_at']:
                        pending_segments.append(dict(start_at=start['start_at'],end_at=end,
                            start_price=start['start_price'],end_price=price,known_at=journal[-1]['as_of'],
                            confirmed=False,status=journal[-1]['state'],chain_key=list(key),
                            scope='UNCONFIRMED_SEGMENT_PREVIEW_NOT_A_CENTER_COMPONENT'))
    return dict(version=VERSION, cutoff=cutoff, period=period,
                fractals=[dict(v, sealed_at=sealed.get(k)) for k, v in marks.items()],
                pens=[dict(p, known_at=p['settled_at'], confirmed=True) for ps in chains.values() for p in ps],
                pending_pens=tails, segments=moves, pending_segments=pending_segments, centers=sorted(centers, key=lambda c:c['known_at']),
                pending=pending, resets=resets, last_at=last,
                current_chain=[island, clock.chain], status='KNOWN' if tape else 'MISSING')


def daily_qualification(rows, cutoff, calendar=()):
    complete = [dict(r, ts=r['date']*1000000+150000) for r in rows
                if r['date']*1000000+150000 <= cutoff and r.get('complete') is not False]
    gaps=daily_gaps(complete,calendar)
    if gaps:
        complete=[r for r in complete if r['date']>=gaps[-1]['next']]
    view = draw(complete, cutoff, period=0,calendar=calendar)
    strict = [m for m in view['fractals'] if m['side'] == 'BOTTOM']
    candidates = []
    for left, mid, right in zip(complete, complete[1:], complete[2:]):
        if mid['low'] < left['low'] and right['close'] > mid['close']:
            low = min((left, mid, right), key=lambda r:r['low'])
            candidates.append(dict(kind='HELD_LOW_RECOVERY' if right['low'] >= mid['low'] else 'NEW_LOW_RECOVERY',
                                   low=low['low'], low_at=low['ts'], known_at=right['ts'], candidate=True))
    choices = [dict(kind='STRICT', low=m['price'], low_at=m['extreme_at'], known_at=m['known_at'],
                    candidate=False) for m in strict] + candidates
    qualification = max(choices, key=lambda q:(q['known_at'], not q['candidate']), default=None)
    history = complete[-60:]
    return dict(qualification=qualification, historical_low=min(r['low'] for r in history) if len(history)==60 else None,
                daily_gaps=gaps,
                historical_window=60, historical_count=len(history),
                historical_from=history[0]['date'] if history else None,
                historical_through=history[-1]['date'] if history else None)


def ma250(rows, cutoff, calendar=()):
    past = [r for r in rows if r['date']*1000000+150000 <= cutoff and r.get('complete') is not False]
    gaps=daily_gaps(past[-250:],calendar)
    valid = len(past) >= 250 and all(valid_bar(r) for r in past[-250:]) and not gaps
    return dict(period=250, status='KNOWN' if valid else 'DAILY_CALENDAR_GAP' if gaps else 'INSUFFICIENT_COMPLETE_DAILY_BARS',
                count=min(250, len(past)), value=sum(r['close'] for r in past[-250:])/250 if valid else None,
                through=past[-1]['date'] if past else None, resonance_tolerance=None)


def structural_reference(daily, bars, structure, cutoff, calendar=()):
    """Carry R across higher small bottoms; rebuild only after an actual breach."""
    marks = {m['known_at']:m for m in structure['fractals'] if m['side']=='BOTTOM'}
    root = None
    seeded_day = None
    for bar in bars:
        at = bar['ts']
        if at > cutoff:
            break
        if at//1000000 < REFERENCE_ORIGIN:
            continue
        if root is None and seeded_day != at//1000000:
            seeded_day = at//1000000
            q = daily_qualification(daily, seeded_day*1000000-1,calendar)['qualification']
            if q:
                root = dict(low=q['low'], extreme_at=q['low_at'], known_at=q['known_at'],
                            source='PREEXISTING_DAILY_QUALIFICATION', broken_at=None,
                            initialization_day=REFERENCE_ORIGIN)
        if not root:
            continue
        if root['broken_at'] is None and bar['low'] < root['low']-1e-7:
            root = dict(root, broken_at=at)
        mark = marks.get(at)
        if root['broken_at'] and mark and mark['extreme_at'] >= root['broken_at']:
            root = dict(low=mark['price'], extreme_at=mark['extreme_at'], known_at=at,
                        source='VISIBLE_MINUTE_STRUCTURE_BOTTOM', broken_at=None,
                        initialization_day=REFERENCE_ORIGIN)
    return root


def independent_groups(sources):
    components = []
    for s in sources:
        endpoints = set(s.get('wave') or (s['low_day'], s['high_day']))
        overlaps = [c for c in components if c & endpoints]
        for c in overlaps:
            endpoints |= c
            components.remove(c)
        components.append(endpoints)
    return len(components)


def strong_positions(bands, price):
    strong = [dict(b, independent_groups=independent_groups(b.get('sources') or [])) for b in bands]
    strong = [b for b in strong if b['independent_groups'] >= 2]
    return dict(support=max((b for b in strong if b['upper'] < price), key=lambda b:b['upper'], default=None),
                pressure=min((b for b in strong if b['lower'] > price), key=lambda b:b['lower'], default=None),
                inside=[b for b in strong if b['lower'] <= price <= b['upper']], bands=strong)


def reference_state(center, price, previous_price=None, active=False):
    if not center:
        return dict(status='STRUCTURE_PENDING', distance=None, historical_reference=True)
    lo, hi = center['zd'], center['zg']
    inside = lo <= price <= hi
    returned = inside and previous_price is not None and not lo <= previous_price <= hi
    status = ('RETURNED_TO_REFERENCE' if returned else 'ACTIVE_CENTER_OSCILLATION' if inside and active
              else 'IN_HISTORICAL_REFERENCE' if inside else 'ATTEMPTING_REBOUND'
              if price < lo and previous_price is not None and price > previous_price
              else 'BELOW_REFERENCE' if price < lo else 'ABOVE_REFERENCE')
    return dict(status=status, distance=0 if inside else price/(lo if price < lo else hi)-1,
                historical_reference=not active, structure_risk=price < lo,
                center=center, failed_rebound=False)
