"""Choose nearby authentic gold zones for display, independently of trigger rules."""
import math


def nearby_observation_zones(positions, reference):
    def finite(value):
        return type(value) in (int,float) and math.isfinite(value)

    if not finite(reference) or reference <= 0:
        return []
    choices = []
    active = []
    for band in positions:
        lower, upper = band.get('lower'), band.get('upper')
        node = band.get('node_lower', lower)
        if all(finite(value) for value in (lower, upper, node)) and 0 < lower <= node <= upper:
            if lower <= reference <= upper:
                active.append((node, lower, upper))
            if upper <= reference and node < reference:
                choices.append((node, lower, upper))
    nearby = [item for item in choices if reference * .95 <= item[0]]
    if nearby:
        first = min(nearby, key=lambda item: (abs(item[0] / reference - .975), -item[0]))
    elif active:
        return [min(active, key=lambda item: (abs(item[0] - reference), item[2]-item[1], -item[0]))]
    else:
        return []
    lower_choices = [item for item in choices if first[0] * .97 <= item[0] <= first[0] * .98]
    return [first] + ([min(lower_choices, key=lambda item: abs(item[0] / first[0] - .975))] if lower_choices else [])
