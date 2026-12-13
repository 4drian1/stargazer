"""Vendored project research primitives; provenance in sources.json."""

from .structure import exact_side, included, intersection


def direction(pen):
    return pen['end_price']>pen['start_price']


def feature(pen):
    up = direction(pen)
    return dict(low=pen['low'],high=pen['high'],known_at=pen['settled_at'],
                low_at=pen['start_at'] if up else pen['end_at'],
                high_at=pen['end_at'] if up else pen['start_at'],
                source_pens=[pen['start_at']], sealed_at=None)


def standardize(features, initial_up=None):
    """Normalize one hypothesized feature sequence and preserve extrema sources."""
    units = []
    upward = initial_up
    for item in features:
        current = dict(item)
        if units and included(units[-1],current):
            if upward is None:
                return None
            previous = units[-1]
            merged = dict(previous,known_at=current['known_at'],
                          source_pens=previous['source_pens']+current['source_pens'])
            for field in ('low','high'):
                value = current[field]
                old = previous[field]
                if (upward and value>old) or (not upward and value<old):
                    merged[field] = value
                    merged[field+'_at'] = current[field+'_at']
            units[-1] = merged
        else:
            if units:
                upward = current['high']>units[-1]['high']
                units[-1]['sealed_at'] = current['known_at']
            units.append(current)
    return units


def has_gap(left, right):
    lower,upper = intersection([left,right])
    return lower>upper


def reverse_proof(features, expected):
    standardized = standardize(features)
    if standardized is None:
        return dict(state='REVERSE_LEADING_CONTAINMENT_UNRESOLVED')
    for i in range(len(standardized)-2):
        triple = standardized[i:i+3]
        if exact_side(triple)!=expected:
            continue
        return dict(state='REVERSE_FRACTAL_SEALED' if triple[-1]['sealed_at'] is not None else 'REVERSE_FRACTAL_PENDING',
                    triple=triple,proof_at=triple[-1]['sealed_at'])
    return dict(state='WAIT_REVERSE_FRACTAL')


def candidate(pens, turn, cutoff):
    visible = []
    for pen in pens:
        if pen['settled_at']>cutoff:
            break
        visible.append(pen)
    if turn<3 or len(visible)<=turn:
        return dict(state='WAIT_LOCKED_TURN_PEN')
    chain_keys = {(p['island'],p['chain']) for p in visible}
    if (len(chain_keys)!=1 or
            any(not p['start_at']<p['end_at']<=p['settled_at'] or p['start_price']==p['end_price'] for p in visible) or
            any(a['end_at']!=b['start_at'] or a['end_price']!=b['start_price'] or
                a['settled_at']>b['settled_at'] or direction(a)==direction(b) for a,b in zip(visible,visible[1:]))):
        return dict(state='PEN_CHAIN_UNVERIFIED')
    lower,upper = intersection(visible[:3])
    old_up = direction(visible[0])
    if lower>=upper or direction(visible[turn])==old_up:
        return dict(state='NO_COMPATIBLE_THREE_PEN_SEED')

    left_raw = [feature(p) for p in visible[1:turn:2]]
    right_raw = [feature(p) for p in visible[turn::2]]
    boundary_at = visible[turn]['start_at']
    result = dict(boundary_at=boundary_at,old_direction='UP' if old_up else 'DOWN',
                  boundary_first_known_at=visible[turn]['settled_at'],formal_structure='AWAITING_REVIEW')
    left_units = standardize(left_raw)
    if left_units is None:
        return dict(result,state='OLD_LEADING_CONTAINMENT_UNRESOLVED')
    left = left_units[-1]
    if included(left_raw[-1],right_raw[0]) or included(left,right_raw[0]):
        return dict(result,state='CROSS_BOUNDARY_CONTAINMENT_UNRESOLVED')

    right = standardize(right_raw,initial_up=right_raw[0]['high']>left['high'])
    mid = right[0]
    field = 'high_at' if old_up else 'low_at'
    if mid[field]!=boundary_at:
        return dict(result,state='FEATURE_EXTREME_MOVED_OFF_BOUNDARY')
    raw_gap = has_gap(left_raw[-1],right_raw[0])
    standard_gap = has_gap(left,mid)
    result.update(gap=standard_gap,raw_gap=raw_gap,
                  first_second_pen_sources=[left['source_pens'],mid['source_pens']])
    if raw_gap!=standard_gap:
        return dict(result,state='GAP_CHANGES_WITH_NORMALIZATION')
    if len(right)<2:
        return dict(result,state='WAIT_RIGHT_FEATURE')
    triple = [left,mid,right[1]]
    result['original_triple'] = triple
    side = 'TOP' if old_up else 'BOTTOM'
    if exact_side(triple)!=side:
        return dict(result,state='ORIGINAL_FEATURE_FRACTAL_NOT_MATCHED')
    original_proof_at = right[1]['sealed_at']
    if original_proof_at is None:
        return dict(result,state='ORIGINAL_RIGHT_FEATURE_PENDING')
    result['original_proof_at'] = original_proof_at
    if not standard_gap:
        return dict(result,state='NO_GAP_FEATURE_EVIDENCE',proof_at=original_proof_at)
    reverse = reverse_proof([feature(p) for p in visible[turn+1::2]],'BOTTOM' if old_up else 'TOP')
    result['reverse'] = reverse
    if reverse['state']=='REVERSE_FRACTAL_SEALED':
        return dict(result,state='GAP_REVERSE_FEATURE_EVIDENCE',proof_at=max(original_proof_at,reverse['proof_at']))
    return dict(result,state=reverse['state'])
