def segment_inputs(pens, completed):
    by_start = {p['start_at']:p for p in pens}
    movements = []
    for segment in completed:
        member_pens = [by_start[i] for i in segment['pen_start_ats']]
        prices = [member_pens[0]['start_price'],*(p['end_price'] for p in member_pens)]
        assert (len(member_pens)>=3 and member_pens[0]['start_at']==segment['start_at'] and
                member_pens[-1]['end_at']==segment['end_at'] and
                max(p['settled_at'] for p in member_pens)<=segment['confirmed_at'])
        movements.append(dict(segment,unit='SETTLED_SEGMENT',level='MINIMUM_CENTER_COMPONENT',
                              reviewed=True,complete=True,chain=member_pens[0]['chain'],island=member_pens[0]['island'],
                              low=min(prices),high=max(prices),known_at=segment['confirmed_at'],
                              start_price=prices[0],end_price=prices[-1]))
    return movements

def audit_source_ranges(movements, bars):
    rows = []
    raw_movements = []
    for s in movements:
        start,end = s['start_at'],s['end_at']
        field_at_start = 'low' if s['direction']=='UP' else 'high'
        field_at_end = 'high' if s['direction']=='UP' else 'low'
        assert bars[start][field_at_start]==s['start_price']
        assert bars[end][field_at_end]==s['end_price']
        between = [b for t,b in bars.items() if start<t<end]
        endpoints = [(s['start_price'],start),(s['end_price'],end)]
        raw_low,raw_low_at = min(endpoints+[(b['low'],b['ts']) for b in between])
        raw_high,raw_high_at = min(endpoints+[(b['high'],b['ts']) for b in between],key=lambda pair:(-pair[0],pair[1]))
        assert raw_low<=s['low']<=s['high']<=raw_high
        raw_movements.append(dict(s,low=raw_low,high=raw_high))
        rows.append(dict(start_at=start,end_at=end,locked_at=s['known_at'],
                         pen_range=[s['low'],s['high']],raw_range=[raw_low,raw_high],
                         raw_low_at=raw_low_at,raw_high_at=raw_high_at,
                         directional_endpoints=sorted([s['start_price'],s['end_price']]),evidence=s['evidence']))
    return raw_movements,rows

def range_details(segments, pens, bars):
    return audit_source_ranges(segment_inputs(pens, segments), bars)
