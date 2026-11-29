from collections import Counter, defaultdict
from math import fsum

from ..settings import HIGH_FIRST, TARGET_MAX, EXPOSURE_LIMIT
from .contracts import Readout


def slot_occupancy_observed_risk(value):
    return value if HIGH_FIRST else TARGET_MAX - value


def balance_spillover_sheet(spillover_sheet, spillover_sheet_capacity):
    statuses = [row.status for row in spillover_sheet.rows]
    admitted = tuple(row.propose_spillover_sheet_line for row in spillover_sheet.spillover_sheet_selected())
    if any(state not in ('held', 'scheduled', 'queued') for state in statuses):
        raise ValueError('invalid_decision_status')
    spent = spillover_sheet_capacity.total - spillover_sheet.remaining
    if spent != sum(job.compartment_units for job in admitted) or not 0 <= spent <= spillover_sheet_capacity.total:
        raise ValueError('dispatch_capacity_mismatch')
    zone = Counter(job.locker_bank for job in admitted)
    spillover_sheet_consumed = []
    for index, opening in enumerate(spillover_sheet_capacity.spillover_sheet_channels):
        ending = spillover_sheet.spillover_sheet_unused_channels[index]
        expected = opening - ending - spillover_sheet.spillover_sheet_protected_units[index]
        debit = sum(job.spillover_sheet_resource_units[index] for job in admitted)
        if ending < 0 or debit != expected:
            raise ValueError(f'channel_balance_mismatch:{index}')
        spillover_sheet_consumed.append(debit)
    if zone and zone.most_common(1)[0][1] > spillover_sheet_capacity.area_limit:
        raise ValueError('area_cap_mismatch')
    return {'counts': dict(scheduled=statuses.count('scheduled'), held=statuses.count('held'), queued=statuses.count('queued')),
            'capacity': spillover_sheet_capacity.total, 'spent': spent, 'unused': spillover_sheet.remaining,
            'channels_used': tuple(spillover_sheet_consumed), 'channels_remaining': spillover_sheet.spillover_sheet_unused_channels,
            'reserved': spillover_sheet.spillover_sheet_protected_units, 'opening': spillover_sheet_capacity.spillover_sheet_channels}


def settle_spillover_sheet(schedule, pickup_confirmation_outcomes):
    by_cohort = defaultdict(list)
    for issued in schedule.rows:
        request = issued.propose_spillover_sheet_line
        try:
            adverse_outcome = slot_occupancy_observed_risk(pickup_confirmation_outcomes[request.key])
        except KeyError as missing:
            raise ValueError('outcome_not_matched') from missing
        by_cohort[request.pickup_class].append((issued.status, adverse_outcome, request.pickup_rank))
    stats = {}
    uncovered = Counter()
    captured = []
    for category, items in by_cohort.items():
        high = [(state, value * weight) for state, value, weight in items if value >= EXPOSURE_LIMIT]
        served = [weighted for state, weighted in high if state == 'scheduled']
        uncovered.update(state for state, _ in high if state != 'scheduled')
        captured.extend(served)
        stats[category] = {'observed': len(items), 'high_risk': len(high), 'caught': len(served)}
    exposure_count = sum(rollup['high_risk'] for rollup in stats.values())
    return Readout(len(schedule.spillover_sheet_selected()), exposure_count, uncovered.total(), uncovered['held'],
                   round(fsum(captured), 4), stats)


def spillover_sheet_totals(spillover_sheet):
    districts = {}
    for row in spillover_sheet.rows:
        ticket = row.propose_spillover_sheet_line
        item = districts.setdefault(ticket.locker_bank, {'scheduled': 0, 'held': 0, 'queued': 0, 'unserved_priority': 0.0,
                                                 'spent': 0, 'channel_use': [0] * len(ticket.spillover_sheet_resource_units)})
        item[row.status] += 1
        if row.status == 'scheduled':
            item['spent'] += ticket.compartment_units
            for index, cost in enumerate(ticket.spillover_sheet_resource_units):
                item['channel_use'][index] += cost
        elif row.status == 'queued':
            item['unserved_priority'] += ticket.spillover_sheet_priority
    for item in districts.values():
        item['unserved_priority'] = round(item['unserved_priority'], 4)
    return dict(sorted(districts.items()))
