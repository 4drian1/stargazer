"""Vendored project research primitives; provenance in sources.json."""

from math import isfinite


def formation(triple):
    a,b,c = triple
    ranges = [[m['low'],m['high']] for m in triple]
    core = [max(lo for lo,_ in ranges),min(hi for _,hi in ranges)]
    z_core = [max(a['low'],c['low']),min(a['high'],c['high'])]
    high_turn = a['direction']=='UP'
    first_field,second_field = ('high','low') if high_turn else ('low','high')
    joins = [
        dict(edge=first_field,at=a['end_at'],price=a['end_price'],sides=[a[first_field],b[first_field]]),
        dict(edge=second_field,at=b['end_at'],price=b['end_price'],sides=[b[second_field],c[second_field]]),
    ]
    state = ('NO_OVERLAP' if core[0]>core[1] else 'BOUNDARY_TOUCH_ONLY' if core[0]==core[1]
             else 'Z_FORMULA_CONFLICT' if core!=z_core else 'CENTER')
    return dict(state=state,zd=core[0],zg=core[1],z_core=z_core,joins=joins,
                dd=min(a['low'],c['low']),gg=max(a['high'],c['high']),known_at=c['known_at'],
                start_at=a['start_at'],end_at=c['end_at'],formation_direction=a['direction'],
                segments=[m['start_at'] for m in triple],z_segments=[a['start_at'],c['start_at']],
                ranges=ranges,level='MINIMUM_SEGMENT_CENTER')


def relation(prev,new):
    """Lesson 20 classification and the actual intersection of the known envelopes."""
    assert prev['level']==new['level'] and prev['end_at']<=new['start_at']
    lo,hi = max(prev['dd'],new['dd']),min(prev['gg'],new['gg'])
    if new['zg']<prev['zd']:
        side = 'DOWN'
    elif new['zd']>prev['zg']:
        side = 'UP'
    else:
        return dict(state='CORE_CONTACT_OWNERSHIP_REVIEW',side=None,peripheral_contact=[lo,hi])
    state = 'SAME_LEVEL_SEPARATE' if lo>hi else 'EXPANSION_EDGE_CONTACT' if lo==hi else 'EXPANSION_OVERLAP'
    return dict(state=state,side=side,peripheral_contact=None if lo>hi else [lo,hi])


def centers_on(movements, cutoff):
    previous = None
    visible = []
    for m in movements:
        if m['known_at']>cutoff:
            break
        if (not m['complete'] or not m['reviewed'] or m['unit']!='SETTLED_SEGMENT'
                or not isfinite(m['low']) or not isfinite(m['high']) or m['low']>=m['high']
                or m['end_at']>m['known_at']):
            raise ValueError('Unreviewed movement')
        if previous and (previous['end_at']!=m['start_at'] or previous['end_price']!=m['start_price']
                         or previous['known_at']>m['known_at'] or previous['direction']==m['direction']
                         or any(previous[k]!=m[k] for k in ('chain','island','level'))):
            raise ValueError('Discontinuous movement chain')
        visible.append(m)
        previous = m

    events = []
    closed = []
    active = None
    next_start = 0
    departing = None
    last_relation = None
    state = 'WAIT_FIRST_CENTER'
    for i,seg in enumerate(visible):
        if active is None:
            if i-2<next_start:
                continue
            candidate = formation(visible[i-2:i+1])
            if candidate['state'] in ('NO_OVERLAP','BOUNDARY_TOUCH_ONLY'):
                if candidate['state']=='BOUNDARY_TOUCH_ONLY':
                    events.append(dict(kind='FORMATION_EDGE_ONLY',**candidate))
                continue
            if candidate['state']=='Z_FORMULA_CONFLICT':
                events.append(dict(kind='FORMATION_INTERVAL_REVIEW',**candidate))
                state = 'FORMATION_INTERVAL_REVIEW'
                break
            if closed:
                comparison = relation(closed[-1],candidate)
                if comparison['state']=='CORE_CONTACT_OWNERSHIP_REVIEW':
                    events.append(dict(kind='NEXT_CENTER_OWNERSHIP_REVIEW',known_at=seg['known_at'],
                                       comparison=comparison,candidate=candidate))
                    state = 'NEXT_CENTER_OWNERSHIP_REVIEW'
                    break
            active = candidate
            last_z = i
            last_relation = None
            state = 'CENTER_ACTIVE'
            events.append(dict(kind='CENTER_FORMED',known_at=seg['known_at'],number=len(closed)+1,
                               center=dict(active)))
        else:
            lo,hi = seg['low'],seg['high']
            zd,zg = active['zd'],active['zg']
            span = dict(known_at=seg['known_at'],segment_start=seg['start_at'],segment_end=seg['end_at'],
                        bounds=[lo,hi],center_number=len(closed)+1)
            if departing:
                distance = lo-zg if departing=='UP' else zd-hi
                retest = 'OUTSIDE' if distance>0 else 'EDGE' if distance==0 else 'INTO_CORE'
                events.append(dict(kind='FIRST_RETEST',side=departing,result=retest,**span))
                departing = None
            if zd<=seg['start_price']<=zg:
                if seg['direction']=='UP' and seg['end_price']>zg:
                    departing = 'UP'
                elif seg['direction']=='DOWN' and seg['end_price']<zd:
                    departing = 'DOWN'
                if departing:
                    events.append(dict(kind='DEPARTURE',side=departing,**span))
            if seg['direction']==active['formation_direction']:
                if hi<zd or lo>zg:
                    connector = visible[last_z+1]
                    events.append(dict(kind='EXTENSION_BROKEN',side='UP' if lo>zg else 'DOWN',
                                       connector=[connector['start_at'],connector['end_at']],**span))
                    closed.append(active)
                    active = None
                    # Keep the completed connector between the two centers
                    # out of both sets of Z segments.
                    next_start = last_z+2
                    departing = None
                    state = 'WAIT_NEXT_CENTER'
                    continue
                last_z = i
                active['end_at'] = seg['end_at']
                active['z_segments'] = [*active['z_segments'],seg['start_at']]
                active['dd'],active['gg'] = min(active['dd'],lo),max(active['gg'],hi)
                events.append(dict(kind='EXTENSION_EDGE' if hi==zd or lo==zg else 'EXTENSION',
                                   dd=active['dd'],gg=active['gg'],**span))
        if closed:
            comparison = relation(closed[-1],active)
            if comparison!=last_relation:
                events.append(dict(kind='PERIPHERAL_RELATION',known_at=seg['known_at'],
                                   numbers=[len(closed),len(closed)+1],previous_dd_gg=[closed[-1]['dd'],closed[-1]['gg']],
                                   next_dd_gg=[active['dd'],active['gg']],comparison=comparison))
                last_relation = comparison
    return dict(state=state,events=events,closed=closed,active=active,awaiting_retest=departing)
