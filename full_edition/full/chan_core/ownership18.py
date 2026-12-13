"""Vendored project research primitives; provenance in sources.json."""

from bisect import bisect_left, bisect_right


from .ownership17 import PENDING, check_turn, direction, seed, walk as walk_base


def interval_reader(bars):
    times = sorted(bars)

    def interval(start,end,first,last=None):
        i = bisect_right(times,start)
        j = bisect_right(times,end) if last is None else bisect_left(times,end)
        values = [bars[t] for t in times[i:j]]
        endpoints = (first,) if last is None else (first,last)
        return [min([*endpoints,*(b['low'] for b in values)]),
                max([*endpoints,*(b['high'] for b in values)])]

    return interval


def followup(pens,turn,local,previous,interval):
    """Strict case only. Equality and incomplete child-segment evidence stay open."""
    first = pens[turn]
    hypotheses = local.get('standard_paths',{}).values()
    if (not previous or previous['end_at']!=pens[0]['start_at']
            or previous['direction']==('UP' if direction(pens[0]) else 'DOWN')
            or not hypotheses or not all(x['first_break'] for x in hypotheses)
            or not seed(pens[turn:]) or len(pens)-turn<7):
        return None
    child_pens = pens[turn+1:]
    child,_,_ = walk_base(child_pens)
    if not child or child[0]['start_at']!=first['end_at']:
        return None
    child = child[0]
    if child['direction']!=('UP' if direction(pens[0]) else 'DOWN'):
        return None
    end = next(p for p in child_pens if p['end_at']==child['end_at'])
    known = max(previous['confirmed_at'],child['confirmed_at'],first['settled_at'])
    if known>pens[-1]['settled_at']:
        return None
    low,high = interval(child['start_at'],child['end_at'],first['end_price'],end['end_price'])
    origin = first['start_price']
    up = direction(first)
    edge = low if up else high
    if (edge<=origin if up else edge>=origin):
        return None
    # Check the actual price path through the witness clock. The first pen's
    # starting candle may contain prices from the old segment.
    interim = interval(first['start_at'],known,origin)
    if (interim[0]<origin if up else interim[1]>origin):
        return None
    return dict(state='PROVEN',rule='L78_LINKED_CHILD_HELD_FIRST_COUNTER_ORIGIN',proof_at=known,
                previous=dict(start_at=previous['start_at'],end_at=previous['end_at'],
                              confirmed_at=previous['confirmed_at']),
                first_counter=first,child=child,child_range=[low,high],origin=origin,
                visible_range=interim,base_evidence=local)


def walk(pens,interval):
    if not pens:
        return [],[],{}
    start = unassigned = 0
    published,journal = [],[]
    audits = {}
    for stop,pen in enumerate(pens,1):
        clock = pen['settled_at']
        checks = {}
        status = 'WAIT_THREE_OVERLAPPING_PENS'
        while not published and stop-start>=3 and not seed(pens[start:stop]):
            start += 1
            unassigned += 1
        while seed(pens[start:stop]):
            available = pens[start:stop]
            checks = {i:check_turn(available,i) for i in range(3,len(available),2)}
            for i,local in tuple(checks.items()):
                review = followup(available,i,local,published[-1] if published else None,interval)
                if review and (local['state']!='PROVEN' or review['proof_at']<=local['proof_at']):
                    checks[i] = review
            # A local hypothesis inside the already proven counter-branch
            # cannot assign the same pens to the preceding segment as well.
            excluded = {}
            for i,review in checks.items():
                if review.get('rule')!='L78_LINKED_CHILD_HELD_FIRST_COUNTER_ORIGIN':
                    continue
                for k,other in checks.items():
                    if i<k and available[k]['start_at']<=review['child']['end_at'] and other['state']=='PROVEN':
                        excluded[k] = i
            passing = [i for i,v in checks.items() if v['state']=='PROVEN' and i not in excluded]
            status = 'WAIT_TURN_EVIDENCE'
            if len(passing)>1:
                status = 'COMPETING_TURNS'
                break
            if not passing:
                break
            choice = passing[0]
            if any(checks[i]['state'] in PENDING for i in checks if i<choice):
                status = 'EARLIER_TURN_UNRESOLVED'
                break
            if not seed(available[choice:]):
                status = 'OPPOSING_SEED_UNVERIFIED'
                break
            body = available[:choice]
            verdict = checks[choice]
            segment = dict(start_at=body[0]['start_at'],end_at=body[-1]['end_at'],
                           direction='UP' if direction(body[0]) else 'DOWN',
                           pen_start_ats=[p['start_at'] for p in body],confirmed_at=clock,evidence=verdict)
            if verdict.get('rule')=='L78_LINKED_CHILD_HELD_FIRST_COUNTER_ORIGIN':
                audits[segment['end_at']] = dict(evidence=verdict,confirmed_at=clock,
                                                incompatible_turns=[available[i]['start_at']
                                                                    for i,owner in excluded.items() if owner==choice])
            published.append(segment)
            start += choice
            checks = {}
        journal.append(dict(as_of=clock,tail_start_at=pens[start]['start_at'],state=status,
                            candidates={pens[start+i]['start_at']:c['state'] for i,c in checks.items()},
                            published=len(published),unassigned_prefix_count=unassigned))
    return published,journal,audits
