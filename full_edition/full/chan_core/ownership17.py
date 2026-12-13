"""Vendored project research primitives; provenance in sources.json."""

from .features import direction, feature, has_gap, standardize
from .structure import exact_side, included, intersection
UNRESOLVED_OWNERSHIP = {"WAIT_OPPOSING_END_ORDER", "GAP_OWNERSHIP_UNRESOLVED", "OLD_FEATURE_OWNERSHIP_UNRESOLVED", "CROSS_BOUNDARY_OWNERSHIP_UNRESOLVED", "WAIT_REVERSE_FRACTAL", "REVERSE_FEATURE_DIRECTION_UNRESOLVED"}
def seed(pens):
    return len(pens) >= 3 and intersection(pens[:3])[0] < intersection(pens[:3])[1]
def first_fractal(units, side):
    return next((units[i:i+3] for i in range(len(units)-2) if exact_side(units[i:i+3]) == side), None)




from .structure import exact_side, included


def normalizations(raw):
    standard = standardize(raw)
    if standard is not None:
        return {'known':standard}
    return {'initial_up':standardize(raw,initial_up=True),
            'initial_down':standardize(raw,initial_up=False)}


def check_turn(pens, turn):
    up = direction(pens[0])
    sign = 1 if up else -1
    following = pens[turn:]
    first = following[0]
    boundary = first['start_price']
    if sign*(boundary-pens[0]['start_price'])<=0:
        return dict(state='INVALID_SEGMENT_DIRECTION')
    resumed = next((p['settled_at'] for p in following[1:]
                    if sign*(p['end_price']-boundary)>0),None)
    breached = next((p['settled_at'] for p in following[2:]
                     if sign*(p['end_price']-first['end_price'])<0),None)
    left_raw = [feature(p) for p in pens[1:turn:2]]
    right_raw = [feature(p) for p in following[::2]]
    reverse_raw = [feature(p) for p in following[1::2]]

    def evaluate(left):
        edge = left[-1]
        first_break = (boundary>edge['high'] and first['end_price']<edge['low'] if up
                       else boundary<edge['low'] and first['end_price']>edge['high'])
        details = dict(left=edge,first_break=first_break)
        if first_break:
            if breached is not None and (resumed is None or breached<resumed) and seed(following):
                return dict(details,state='PROVEN',rule='L71_FIRST_OPPOSING_END_BROKEN',proof_at=breached)
            return dict(details,state='WAIT_OPPOSING_END_ORDER')

        # The hypothetical turn separates the old and provisional sequences.
        # Do not merge elements across that boundary to manufacture a fractal.
        if included(edge,right_raw[0]):
            return dict(details,state='CROSS_BOUNDARY_OWNERSHIP_UNRESOLVED')
        right = standardize(right_raw,initial_up=right_raw[0]['high']>edge['high'])
        triple = [edge,*right[:2]]
        side = 'TOP' if up else 'BOTTOM'
        extreme = 'high_at' if up else 'low_at'
        if len(triple)<3 or triple[1][extreme]!=first['start_at'] or exact_side(triple)!=side:
            return dict(details,state='WAIT_ORIGINAL_FRACTAL')
        gap = has_gap(*triple[:2])
        details.update(gap=gap,raw_gap=has_gap(left_raw[-1],right_raw[0]),original_triple=triple)
        proof = triple[-1]['known_at']
        if not gap and (resumed is None or proof<resumed):
            return dict(details,state='PROVEN',rule='L67_NO_GAP_FRACTAL',proof_at=proof)
        if not gap:
            return dict(details,state='WAIT_ORIGINAL_FRACTAL')
        reversals = {k:first_fractal(v,'BOTTOM' if up else 'TOP')
                     for k,v in normalizations(reverse_raw).items()}
        clocks = {max(proof,r[-1]['known_at']) if r else None for r in reversals.values()}
        if len(clocks)==1 and None not in clocks:
            reverse_at = clocks.pop()
            if resumed is None or reverse_at<=resumed:
                return dict(details,state='PROVEN',rule='L67_GAP_REVERSE_FRACTAL',proof_at=reverse_at,
                            reverse_triples=reversals)
        return dict(details,state='WAIT_REVERSE_FRACTAL',reverse_triples=reversals)

    paths = {key:evaluate(left) for key,left in normalizations(left_raw).items()}
    signatures = {(v['state'],v.get('rule'),v.get('proof_at')) for v in paths.values()}
    evidence = dict(standard_paths=paths,first_counter=right_raw[0],raw_left=left_raw[-1])
    if len(signatures)==1:
        state,rule,proof = signatures.pop()
        if state=='PROVEN':
            return dict(evidence,state=state,rule=rule,proof_at=proof)
        if resumed is None:
            return dict(evidence,state=state)
    elif resumed is None or any(v['state']=='PROVEN' for v in paths.values()):
        return dict(evidence,state='LEADING_CONTAINMENT_CHANGES_TURN')
    return dict(evidence,state='OLD_DIRECTION_RESUMED',known_at=resumed)


PENDING = UNRESOLVED_OWNERSHIP | {'LEADING_CONTAINMENT_CHANGES_TURN'}


def walk(pens):
    """Publish only unique turns, keeping the time evidence of decisions still open."""
    if not pens:
        return [],[],[]
    start = 0
    unassigned = 0
    published = []
    journal = []
    checks = {}
    for stop,pen in enumerate(pens,1):
        clock = pen['settled_at']
        checks = {}
        status = 'WAIT_THREE_OVERLAPPING_PENS'
        # The first observable pen may be inside a move. Advance past each
        # rejected three-pen start only before a linked segment is committed.
        while not published and stop-start>=3 and not seed(pens[start:stop]):
            start += 1
            unassigned += 1
        while seed(pens[start:stop]):
            available = pens[start:stop]
            checks = {i:check_turn(available,i) for i in range(3,len(available),2)}
            passing = [i for i,v in checks.items() if v['state']=='PROVEN']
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
            published.append(dict(start_at=body[0]['start_at'],end_at=body[-1]['end_at'],
                                  direction='UP' if direction(body[0]) else 'DOWN',
                                  pen_start_ats=[p['start_at'] for p in body],confirmed_at=clock,
                                  evidence=checks[choice]))
            start += choice
            checks = {}
        journal.append(dict(as_of=clock,tail_start_at=pens[start]['start_at'],state=status,
                            candidates={pens[start+i]['start_at']:c['state'] for i,c in checks.items()},
                            published=len(published),unassigned_prefix_count=unassigned))
    return published,journal,{pens[start+i]['start_at']:c for i,c in checks.items()}
