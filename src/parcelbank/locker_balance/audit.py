from collections import defaultdict
from math import fsum


def spillover_sheet_channel_summary(spillover_sheet):
    opening = spillover_sheet.spillover_sheet_unused_channels
    if len(opening) != 3:
        raise ValueError('unexpected_channel_count')
    accepted = spillover_sheet.spillover_sheet_selected()
    used = [sum(row.propose_spillover_sheet_line.spillover_sheet_resource_units[index] for row in accepted) for index in range(3)]
    result = []
    for index, name in enumerate(('primary', 'secondary', 'transport')):
        left = opening[index]
        result.append({'channel': name, 'used': used[index], 'reserved': spillover_sheet.spillover_sheet_protected_units[index],
                       'remaining': left, 'opening': used[index] + left + spillover_sheet.spillover_sheet_protected_units[index]})
    return result


def order_key(spillover_sheet_priority, hours, key):
    if hours < 0:
        raise ValueError('negative_dispatch_window')
    return (-spillover_sheet_priority, hours, key)


def slot_occupancy_exposure_by_group(rows, pickup_confirmation_outcomes):
    groups = defaultdict(list)
    for row in rows:
        if row.propose_spillover_sheet_line.key not in pickup_confirmation_outcomes:
            raise ValueError('outcome_not_matched')
        groups[row.propose_spillover_sheet_line.pickup_class].append((row.status, pickup_confirmation_outcomes[row.propose_spillover_sheet_line.key], row.propose_spillover_sheet_line.pickup_rank))
    result = {}
    for name, values in groups.items():
        total = len(values)
        accepted = sum(status == 'scheduled' for status, _, _ in values)
        weighted = fsum(risk * pickup_rank for status, risk, pickup_rank in values if status == 'scheduled')
        result[name] = {'orders': total, 'accepted': accepted,
                        'share': round(accepted / total, 5),
                        'weighted_risk': round(weighted, 3)}
    return result


def decision_lag(first_available, released_at):
    if released_at < first_available:
        raise ValueError('release_before_availability')
    return round((released_at - first_available).total_seconds() / 3600, 4)
