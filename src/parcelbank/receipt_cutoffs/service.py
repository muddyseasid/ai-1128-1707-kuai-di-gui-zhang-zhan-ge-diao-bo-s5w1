from collections import Counter
from datetime import timedelta

from .contracts import CompartmentScanWindowedPopulation, CompartmentScanEvidence, ScanRevisionWindow
from .vintages import index_compartment_scans, compartment_scan_first_arrival, match_pickup_confirmation, pickup_confirmation_index, compartment_scan_available_at
from ..settings import HISTORIC_SNAPSHOT_HOURS


def reconstruct_compartment_scan_history(compartment_scans, pickup_confirmations, scan_revision_window: ScanRevisionWindow):
    historic = []
    compartment_check_holdout = []
    live = []
    excluded = Counter()
    evidence = pickup_confirmation_index(pickup_confirmations)
    for key, versions in sorted(index_compartment_scans(compartment_scans).items()):
        original = compartment_scan_first_arrival(versions)
        if len({row.load_period for row in versions}) > 1:
            excluded['mixed_phase_revision'] += 1
            continue
        if original.load_period == 'current':
            row = compartment_scan_available_at(versions, scan_revision_window.scan_revision_frozen_at)
            if row is None:
                excluded['future_ticket'] += 1
            else:
                live.append(row)
            continue
        if original.first_scan_at >= scan_revision_window.compartment_check_holdout_end:
            excluded['outside_backcheck'] += 1
            continue
        slot_occupancy_fitting = original.first_scan_at < scan_revision_window.slot_occupancy_fit_end
        if not slot_occupancy_fitting and original.first_scan_at < scan_revision_window.compartment_check_holdout_start:
            excluded['embargo'] += 1
            continue
        label_cutoff = scan_revision_window.slot_occupancy_fit_end if slot_occupancy_fitting else scan_revision_window.compartment_check_holdout_end
        at_dispatch = min(label_cutoff, original.first_scan_at + timedelta(hours=HISTORIC_SNAPSHOT_HOURS))
        record = compartment_scan_available_at(versions, at_dispatch)
        if record is None:
            excluded['snapshot_absent'] += 1
            continue
        pickup_confirmation_evidence, reason = match_pickup_confirmation(record, evidence, label_cutoff)
        if pickup_confirmation_evidence is None:
            excluded[reason] += 1
            continue
        (historic if slot_occupancy_fitting else compartment_check_holdout).append(CompartmentScanEvidence(record, pickup_confirmation_evidence))
    sequence = lambda item: (item.compartment_scan.first_scan_at, item.compartment_scan.key)
    return CompartmentScanWindowedPopulation(tuple(sorted(historic, key=sequence)), tuple(sorted(compartment_check_holdout, key=sequence)), tuple(live), dict(excluded), scan_revision_window)


def trace_scan_revision(compartment_scan_population: CompartmentScanWindowedPopulation, key: str):
    for role, items in [('training', compartment_scan_population.slot_occupancy_training), ('holdout', compartment_scan_population.compartment_check_holdout)]:
        for pair in items:
            if pair.compartment_scan.key == key:
                return {
                    'role': role, 'revision': pair.compartment_scan.scanner_revision,
                    'snapshot_received': pair.compartment_scan.route_received.isoformat(),
                    'receipt_received': pair.pickup_confirmation.route_received.isoformat(),
                    'known_target': pair.target,
                }
    for item in compartment_scan_population.active_compartment_scans:
        if item.key == key:
            return {'role': 'current', 'revision': item.scanner_revision, 'snapshot_received': item.route_received.isoformat()}
    return None


def compartment_scan_offered_versions(compartment_scan_population, compartment_scans, key):
    spillover_sheet_selected = trace_scan_revision(compartment_scan_population, key)
    events = []
    for row in sorted((r for r in compartment_scans if r.key == key), key=lambda item: (item.route_received, item.scanner_revision)):
        if row.route_received > compartment_scan_population.scan_revision_window.scan_revision_frozen_at:
            continue
        events.append({'revision': row.scanner_revision, 'received_at': row.route_received.isoformat(),
                       'observed_at': row.first_scan_at.isoformat(), 'locked': row.customer_hold,
                       'selected': spillover_sheet_selected is not None and spillover_sheet_selected['revision'] == row.scanner_revision})
    return events


def compartment_scan_dispatch_history(compartment_scan_population, compartment_scans, locker_bank, limit=18):
    if limit < 1 or limit > 50:
        raise ValueError('invalid_history_limit')
    candidates = sorted((row for row in compartment_scans if row.load_period == 'history' and row.locker_bank == locker_bank),
                        key=lambda row: row.first_scan_at, reverse=True)
    rows = []
    for row in candidates[:limit]:
        known = next((pair for pair in (*compartment_scan_population.slot_occupancy_training, *compartment_scan_population.compartment_check_holdout) if pair.compartment_scan.key == row.key), None)
        rows.append({'key': row.key, 'observed_at': row.first_scan_at.isoformat(),
                     'revision': row.scanner_revision, 'status': 'matured' if known else 'waiting_evidence',
                     'cohort': row.pickup_class, 'impact': row.pickup_rank})
    return {'area': locker_bank, 'rows': rows}


def compare_scan_revisions(first, second):
    if first.key != second.key:
        raise ValueError('different_work_orders')
    if second.scanner_revision <= first.scanner_revision:
        raise ValueError('revision_not_forward')
    def tracked(ticket):
        return {'area': ticket.locker_bank, 'cohort': ticket.pickup_class, 'demand': ticket.compartment_units, 'impact': ticket.pickup_rank,
                'locked': ticket.customer_hold, 'clearance': ticket.dispatch_approved, 'phase': ticket.load_period}
    prior, later = tracked(first), tracked(second)
    differences = [{'field': field, 'before': initial, 'after': later[field]}
                   for field, initial in prior.items() if initial != later[field]]
    if first.values != second.values:
        differences.append({'field': 'readings', 'before': len(first.values), 'after': len(second.values)})
    created, compartment_scan_received = second.first_scan_at - first.first_scan_at, second.route_received - first.route_received
    return {'key': first.key, 'from': first.scanner_revision, 'to': second.scanner_revision, 'changes': differences,
            'observed_gap_hours': round(created.total_seconds() / 3600, 6),
            'received_gap_hours': round(compartment_scan_received.total_seconds() / 3600, 6),
            'corrects_after_entry': compartment_scan_received > created}
