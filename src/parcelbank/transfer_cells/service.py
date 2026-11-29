from collections import Counter
from itertools import zip_longest

from .contracts import SpilloverSheet, SpilloverSheetCapacity, SpilloverSheetLine, SpilloverSheetCandidate
from .domain import spillover_sheet_eligibility, prioritize, spillover_sheet_protected_units
from ..settings import COHORTS, MAX_AREA_SHARES


def propose_spillover_sheet_line(compartment_scan, compartment_check, scan_revision_frozen_at, slot_occupancy_baseline=None, manual_reason=None):
    remaining = (compartment_scan.swap_closes - scan_revision_frozen_at).total_seconds() / 3600
    spillover_sheet_resource_units, local_hold, rule, multiplier = spillover_sheet_eligibility(compartment_scan, remaining)
    spillover_sheet_protective_hold = ('custody_locked' if compartment_scan.customer_hold else 'missing_clearance' if not compartment_scan.dispatch_approved
                       else 'missed_window' if remaining <= 0 else manual_reason if manual_reason
                       else 'requires_evidence' if compartment_check.requires_review
                       else local_hold)
    effect = compartment_check.action_risk if slot_occupancy_baseline is None else slot_occupancy_baseline
    spillover_sheet_priority = prioritize(compartment_scan, remaining, spillover_sheet_resource_units, effect, multiplier)
    return SpilloverSheetCandidate(compartment_scan.key, compartment_scan.locker_bank, compartment_scan.pickup_class, spillover_sheet_resource_units, compartment_scan.compartment_units, spillover_sheet_priority,
                  spillover_sheet_protective_hold, rule, round(remaining, 2), compartment_scan.pickup_rank)


def prepare_spillover_sheet(spillover_sheet_candidates, spillover_sheet_capacity: SpilloverSheetCapacity):
    available = list(spillover_sheet_capacity.spillover_sheet_channels)
    reserve = tuple(spillover_sheet_protected_units(spillover_sheet_capacity))
    if len(reserve) != len(available) or any(amount > balance for balance, amount in zip(available, reserve)):
        raise ValueError('invalid_reservation')
    available = [balance - amount for balance, amount in zip(available, reserve, strict=True)]
    remaining = spillover_sheet_capacity.total
    area_used = Counter()
    cohort_used = Counter()
    output = []
    seen = set()
    ordered = sorted(spillover_sheet_candidates, key=lambda item: (-item.spillover_sheet_priority, item.spillover_sheet_hours_left, item.key))
    for item in ordered:
        if item.key in seen:
            raise ValueError('duplicate_dispatch_key')
        seen.add(item.key)
        group_limit = len(ordered) if item.pickup_class not in COHORTS else MAX_AREA_SHARES.get(item.pickup_class, len(ordered))
        if item.spillover_sheet_hold_reason:
            row = SpilloverSheetLine(item, 'held', item.spillover_sheet_hold_reason)
        elif item.compartment_units > remaining:
            row = SpilloverSheetLine(item, 'queued', 'budget_exhausted')
        elif cohort_used[item.pickup_class] >= group_limit:
            row = SpilloverSheetLine(item, 'queued', 'cohort_limit')
        elif area_used[item.locker_bank] >= spillover_sheet_capacity.area_limit:
            row = SpilloverSheetLine(item, 'queued', 'area_limit')
        else:
            conflict = next((i for i, (cost, balance) in enumerate(zip_longest(item.spillover_sheet_resource_units, available, fillvalue=-1)) if cost > balance), None)
            if conflict is not None:
                row = SpilloverSheetLine(item, 'queued', f'channel_exhausted:{conflict}')
            else:
                remaining -= item.compartment_units
                available = [balance - cost for balance, cost in zip(available, item.spillover_sheet_resource_units, strict=True)]
                cohort_used[item.pickup_class] += 1
                area_used[item.locker_bank] += 1
                row = SpilloverSheetLine(item, 'scheduled', 'assigned')
        output.append(row)
    return SpilloverSheet(tuple(output), remaining, tuple(available), reserve)


def scenario(spillover_sheet_candidates, regular: SpilloverSheetCapacity, amended: SpilloverSheetCapacity):
    original, proposed = prepare_spillover_sheet(spillover_sheet_candidates, regular), prepare_spillover_sheet(spillover_sheet_candidates, amended)
    slot_occupancy_baseline = {row.propose_spillover_sheet_line.key: row for row in original.rows}
    moved = []
    for row in proposed.rows:
        before = slot_occupancy_baseline[row.propose_spillover_sheet_line.key]
        if (before.status, before.reason) == (row.status, row.reason):
            continue
        moved.append({'key': row.propose_spillover_sheet_line.key, 'area': row.propose_spillover_sheet_line.locker_bank,
                      'was': before.status, 'now': row.status, 'before_reason': before.reason,
                      'new_reason': row.reason, 'demand': row.propose_spillover_sheet_line.compartment_units})
    return {
        'initial': regular.total, 'proposed': amended.total, 'changes': moved,
        'before_scheduled': len(original.spillover_sheet_selected()), 'after_scheduled': len(proposed.spillover_sheet_selected()),
        'in': [row['key'] for row in moved if row['now'] == 'scheduled' and row['was'] != 'scheduled'],
        'out': [row['key'] for row in moved if row['now'] != 'scheduled' and row['was'] == 'scheduled'],
    }


def spillover_sheet_unmet(spillover_sheet_candidates, spillover_sheet):
    accepted = {row.propose_spillover_sheet_line.key: row for row in spillover_sheet.rows}
    findings = []
    for item in sorted(spillover_sheet_candidates, key=lambda ticket: (-ticket.spillover_sheet_priority, ticket.key)):
        if accepted[item.key].status == 'scheduled':
            continue
        for nearby in spillover_sheet_candidates:
            if nearby.key == item.key or nearby.locker_bank != item.locker_bank or accepted[nearby.key].status != 'scheduled':
                continue
            if nearby.spillover_sheet_priority > item.spillover_sheet_priority and item.spillover_sheet_resource_units[2] < nearby.spillover_sheet_resource_units[2]:
                findings.append({'blocked': item.key, 'used': nearby.key, 'area': nearby.locker_bank,
                                 'priority_gap': round(nearby.spillover_sheet_priority - item.spillover_sheet_priority, 4),
                                 'channel_gap': [used - blocked for used, blocked in zip(nearby.spillover_sheet_resource_units, item.spillover_sheet_resource_units)]})
                break
    return findings[:20]
