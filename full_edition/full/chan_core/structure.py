"""Vendored project research primitives; provenance in sources.json."""

def included(a, b):
    return (a['low']<=b['low'] and a['high']>=b['high']) or (b['low']<=a['low'] and b['high']>=a['high'])


def exact_side(triple):
    left, mid, right = triple
    if all(mid[k]>max(left[k],right[k]) for k in ('high','low')):
        return 'TOP'
    if all(mid[k]<min(left[k],right[k]) for k in ('high','low')):
        return 'BOTTOM'
    return None


def merge_ranges(a, b, upward):
    prefer = (lambda x,y: y>x) if upward else (lambda x,y: y<x)
    merged = dict(a,end_at=b['end_at'], raw_n=a['raw_n']+b['raw_n'])
    for field in ('low','high'):
        if prefer(a[field],b[field]):
            merged[field] = b[field]
            merged[field+'_at'] = b[field+'_at']
    return merged


def pen_status(left, right, units):
    distance = right['index']-left['index']
    if left['side']==right['side']:
        return 'SAME_SIDE'
    if distance<=2:
        return 'SHARED_FRACTAL_UNIT'
    if distance==3:
        return 'NO_INDEPENDENT_UNIT'
    low,high = (left,right) if left['side']=='BOTTOM' else (right,left)
    between = units[left['index']:right['index']+1]
    if (high['price']<=low['price'] or min(b['low'] for b in between)<low['price'] or
            max(b['high'] for b in between)>high['price']):
        return 'ENDPOINTS_NOT_EXTREMAL'
    return 'GEOMETRIC_PEN'


def start_displaced(left, right, units):
    between = units[left['index']:right['index']+1]
    if left['side']=='BOTTOM':
        return min(u['low'] for u in between)<left['price']
    return max(u['high'] for u in between)>left['price']


def intersection(ranges):
    return max(r['low'] for r in ranges),min(r['high'] for r in ranges)


class Drawing:
    def __init__(self):
        self.units = []
        self.points = []
        self.settled_pens = []
        self.direction = None
        self.leading_unresolved = 0
        self.last_at = None
        self.earlier_candidate = None
        self.chain = 0
        self.chain_pens_start = 0

    def _mark(self, right):
        if right<2:
            return None
        side = exact_side(self.units[right-2:right+1])
        if side is None:
            return None
        mid = self.units[right-1]
        field = 'high' if side=='TOP' else 'low'
        source = mid[field+'_at']
        return dict(side=side,index=right-1,price=mid[field],extreme_at=source,merged_end_at=mid['end_at'])

    @staticmethod
    def _pen(left, right):
        return dict(start_at=left['extreme_at'],end_at=right['extreme_at'],start_price=left['price'],end_price=right['price'],
                    low=min(left['price'],right['price']),high=max(left['price'],right['price']))

    def _use_mark(self, mark):
        if not self.points:
            self.points.append(mark)
            return 'FIRST_ENDPOINT'
        old = self.points[-1]
        status = pen_status(old,mark,self.units)
        if status=='SAME_SIDE':
            direction = 1 if mark['side']=='TOP' else -1
            if (mark['price']-old['price'])*direction>0:
                if len(self.points)>1 and pen_status(self.points[-2],mark,self.units)!='GEOMETRIC_PEN':
                    if start_displaced(self.points[-2],mark,self.units):
                        return self._reseed(mark)
                    return 'TAIL_EXTENSION_UNVERIFIED'
                self.points[-1] = mark
                return 'TAIL_EXTENDED'
            return 'SAME_SIDE_KEPT'
        if status!='GEOMETRIC_PEN':
            if status=='ENDPOINTS_NOT_EXTREMAL' and start_displaced(old,mark,self.units):
                return self._reseed(mark)
            return status
        if len(self.points)>=2:
            self.settled_pens.append(dict(self._pen(self.points[-2],old),end_fractal_known_at=old['confirmed_at'],
                                          settled_at=mark['confirmed_at']))
        self.points.append(mark)
        return status

    def _reseed(self, mark):
        self.points = [mark]
        self.chain += 1
        self.chain_pens_start = len(self.settled_pens)
        return 'UNRESOLVED_ANCHOR_BROKEN'

    def push(self, bar):
        ts = bar['ts']
        if self.last_at is not None and ts<=self.last_at:
            raise ValueError('NON_MONOTONIC_INPUT')
        if not 0<bar['low']<=bar['high']<float('inf'):
            raise ValueError('INVALID_PRICE_RANGE')
        self.last_at = ts
        unit = dict(low=bar['low'],high=bar['high'],low_at=ts,high_at=ts,start_at=ts,end_at=ts,raw_n=1)
        confirmed = status = None
        if self.units and included(self.units[-1],unit):
            if self.direction is None:
                self.leading_unresolved += 1
                self.units[-1] = unit
            else:
                self.units[-1] = merge_ranges(self.units[-1],unit,self.direction)
        else:
            if self.units:
                self.direction = unit['high']>self.units[-1]['high']
                confirmed = self._mark(len(self.units)-1)
                if confirmed:
                    confirmed.update(candidate_at=self.earlier_candidate['candidate_at'],confirmed_at=ts)
                    status = self._use_mark(confirmed)
            self.units.append(unit)

        candidate = self._mark(len(self.units)-1)
        if candidate:
            match = self.earlier_candidate and all(candidate[k]==self.earlier_candidate[k]
                                                   for k in ('side','index','extreme_at','price'))
            candidate['candidate_at'] = self.earlier_candidate['candidate_at'] if match else ts
        self.earlier_candidate = candidate

        pen = dict(self._pen(*self.points[-2:]),drawable_at=self.points[-1]['confirmed_at']) if len(self.points)>=2 else None
        segment_seed = None
        if len(self.settled_pens)-self.chain_pens_start>=3:
            starting_pens = self.settled_pens[self.chain_pens_start:self.chain_pens_start+3]
            lower,upper = intersection(starting_pens)
            if lower<=upper:
                segment_seed = dict(state='THREE_PEN_SEED_ONLY',lower=lower,upper=upper,
                                    known_at=starting_pens[2]['settled_at'])
        return dict(as_of=ts, latest_unit=self.units[-1], leading_unresolved=self.leading_unresolved,
                    candidate_fractal=candidate, confirmed_fractal=confirmed, pen_decision=status,
                    drawable_tail_pen=pen, last_settled_pen=self.settled_pens[-1] if self.settled_pens else None,
                    settled_pen_n=len(self.settled_pens), chain=self.chain, segment_seed=segment_seed,
                    segment_status='AWAITING_REVIEWED_FEATURE_SEQUENCE',center_status='AWAITING_REVIEWED_MOVEMENTS')


def reviewed_feature_turn(features, reverse, direction, cutoff):
    """Check the two lesson 67 cases on reviewed, already standardized ranges."""
    def valid(part, name):
        return all(f.get('reviewed') and f['series']==name and f['start_at']<f['end_at']<=f['known_at'] and
                   f['low']<=f['high'] for f in part) and all(a['end_at']<=b['start_at'] for a,b in zip(part,part[1:]))

    if len(features)!=3 or any(f['known_at']>cutoff for f in features):
        return 'WAIT_ORIGINAL_FEATURE_FRACTAL'
    if direction not in ('UP','DOWN') or not valid(features,'original'):
        return 'FEATURE_SEQUENCE_UNVERIFIED'
    side = 'TOP' if direction=='UP' else 'BOTTOM'
    if exact_side(features)!=side:
        return 'NO_MATCHING_FEATURE_FRACTAL'
    lower,upper = intersection(features[:2])
    if lower<=upper:
        return 'REVIEWED_TURN_NO_GAP'
    if len(reverse)!=3 or any(f['known_at']>cutoff for f in reverse):
        return 'WAIT_REVERSE_FEATURE_FRACTAL'
    if not valid(reverse,'reverse'):
        return 'FEATURE_SEQUENCE_UNVERIFIED'
    opposite = 'BOTTOM' if side=='TOP' else 'TOP'
    return 'REVIEWED_TURN_WITH_GAP' if exact_side(reverse)==opposite else 'REVERSE_FRACTAL_NOT_MATCHED'


def first_break_order(start, end, later_prices):
    """Lesson 71 annotated branch after the first opposite pen breaks the old segment."""
    sign = 1 if end>start else -1
    for price in later_prices:
        if sign*(price-end)>0:
            return 'FIRST_END_BROKEN'
        if sign*(price-start)<0:
            return 'FIRST_START_BROKEN'
    return 'NEITHER_END_BROKEN'


def reviewed_center(movements, cutoff):
    if len(movements)!=3:
        return dict(state='WAIT_REVIEWED_MOVEMENTS')
    first = movements[0]
    if (not first.get('level') or any(not m.get('reviewed') or not m.get('complete') or m['level']!=first['level'] or
                                      not m['start_at']<m['end_at']<=m['known_at']<=cutoff or m['low']>m['high']
                                      for m in movements) or
            any(a['end_at']!=b['start_at'] for a,b in zip(movements,movements[1:]))):
        return dict(state='WAIT_REVIEWED_MOVEMENTS')
    lower,upper = intersection(movements)
    state = 'REVIEWED_CENTER' if lower<upper else ('BOUNDARY_TOUCH_ONLY' if lower==upper else 'NO_CENTER_OVERLAP')
    return dict(state=state,zd=lower,zg=upper,known_at=max(m['known_at'] for m in movements))
