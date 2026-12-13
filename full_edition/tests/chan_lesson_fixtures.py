"""Manual tracing of full schematic trajectories. Ordinals are not market time."""


def point_series(coords):
    return [dict(start_at=i,end_at=i+1,settled_at=i+1,start_price=a,end_price=b,
                 low=min(a,b),high=max(a,b),chain=0,island=0)
            for i,(a,b) in enumerate(zip(coords,coords[1:]))]


# One entry per polyline vertex, ordered left to right. Pixel reads are from 3x
# lesson 71 for legibility. The separate vertical guides and labels are omitted.
# Upper-right p6 is normalized just below p4 in accordance with its caption.
L71_TOP_LEFT = [352,288,333,209,240,166,247,186,219,188,272]
L71_TOP_RIGHT = [352,280,314,211,245,153,246,192,219,196,207,59]
L71_BOTTOM_LEFT = [995,893,936,791,829,696,766,735,809,649,726,683,766]
L71_BOTTOM_RIGHT = [979,899,929,813,854,722,778,754,828,734,756,659,809]

# Heights are reconstructed from the ends of '/' and '\\' runs. Both printed
# diagrams tie rebound peaks p5 and p7. The correction varies only p7.
L81_FIGURE_1 = [0,4,1,10,6,9,5,9,6,11]
L81_FIGURE_2 = [0,4,1,9,6,8,4,8,6,10]


def lower_rebound(prices, delta):
    result = prices.copy()
    result[7] = prices[5]-delta
    return result


def fixture_cases():
    corrected = [-y for y in L71_BOTTOM_RIGHT]
    corrected[9] = corrected[7]-1
    cases = [
        ('71_upper_left',[-y for y in L71_TOP_LEFT],[5],2),
        ('71_upper_right',[-y for y in L71_TOP_RIGHT],[],1),
        ('71_lower_left',[-y for y in L71_BOTTOM_LEFT],[],1),
        ('71_lower_right_erratum_uncorrected',[-y for y in L71_BOTTOM_RIGHT],[],1),
        ('71_lower_right_erratum_corrected',corrected,[5,8],3),
    ]
    for name, prices in (('81_figure_1',L81_FIGURE_1),('81_figure_2',L81_FIGURE_2)):
        for relation, delta, ends, pieces in (('p5_gt_p7',1,[3,6],3),('p5_eq_p7',0,[],1),('p5_lt_p7',-1,[],1)):
            cases.append((f'{name}_{relation}',lower_rebound(prices,delta),ends,pieces))
    return cases
