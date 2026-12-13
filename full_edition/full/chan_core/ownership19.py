"""Vendored project research primitives; provenance in sources.json."""

from .ownership18 import PENDING, check_turn, direction, followup, interval_reader, seed, walk_base


from .structure import exact_side


def gap_ownership(available,passing,checks,clock):
    """Use an independently confirmed opposing segment to delimit gap evidence."""
    if len(passing)<2:
        return None
    turn,*competitors = passing
    local = checks[turn]
    if local.get('rule')!='L67_GAP_REVERSE_FRACTAL':
        return None
    original_up = direction(available[0])
    extreme = 'low' if original_up else 'high'
    expected = 'BOTTOM' if original_up else 'TOP'
    reverse = [triplet for branch in local['standard_paths'].values()
               for triplet in branch['reverse_triples'].values()]
    if not reverse or any(exact_side(r)!=expected or max(x['known_at'] for x in r)>clock for r in reverse):
        return None
    endpoints = {(r[1][extreme+'_at'],r[1][extreme]) for r in reverse}
    if len(endpoints)!=1:
        return None
    child_end,price = endpoints.pop()
    first_counter = available[turn]
    start = first_counter['start_at']
    if any(not start<available[k]['start_at']<child_end for k in competitors):
        return None
    child_move,_,_ = walk_base(available[turn:])
    if not child_move:
        return None
    child = child_move[0]
    if ((child['start_at'],child['end_at'])!=(start,child_end)
            or child['direction']!=('DOWN' if original_up else 'UP') or child['confirmed_at']>clock):
        return None
    end = next(p for p in available[turn:] if p['end_at']==child_end)
    if end['end_price']!=price:
        return None
    return dict(rule='L67_GAP_REVERSE_OWNERSHIP',boundary_at=start,
                known_at=max(local['proof_at'],child['confirmed_at']),
                reverse_endpoint=child_end,reverse_endpoint_price=price,independent_child=child,
                excluded=[dict(start_at=available[k]['start_at'],rule=checks[k]['rule'],
                               proof_at=checks[k]['proof_at']) for k in competitors])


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
            excluded = {}
            for i,review in checks.items():
                if review.get('rule')!='L78_LINKED_CHILD_HELD_FIRST_COUNTER_ORIGIN':
                    continue
                for k,other in checks.items():
                    if i<k and available[k]['start_at']<=review['child']['end_at'] and other['state']=='PROVEN':
                        excluded[k] = i
            passing = [i for i,v in checks.items() if v['state']=='PROVEN' and i not in excluded]
            status = 'WAIT_TURN_EVIDENCE'
            if not passing:
                break
            choice = passing[0]
            gap = gap_ownership(available,passing,checks,clock) if len(passing)>1 else None
            if len(passing)>1 and not gap:
                status = 'COMPETING_TURNS'
                break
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
            if gap:
                segment['ownership'] = gap
                audits[segment['end_at']] = dict(evidence=verdict,confirmed_at=clock,ownership=gap)
            published.append(segment)
            start += choice
            checks = {}
        journal.append(dict(as_of=clock,tail_start_at=pens[start]['start_at'],state=status,
                            candidates={pens[start+i]['start_at']:c['state'] for i,c in checks.items()},
                            published=len(published),unassigned_prefix_count=unassigned))
    return published,journal,audits
