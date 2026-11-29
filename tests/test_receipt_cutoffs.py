from dataclasses import replace
from datetime import timedelta

import pytest

from parcelbank.locker_scans.contracts import PickupConfirmation
from parcelbank.locker_scans.service import load_compartment_scan_packet
from parcelbank.receipt_cutoffs.contracts import ScanRevisionWindow
from parcelbank.receipt_cutoffs.service import reconstruct_compartment_scan_history
from parcelbank.workflow import ROOT


def test_trap_41_future_revision_is_not_visible(spillover_sheet_desk, visible):
    # TRAP-41
    later = replace(visible, scanner_revision=visible.scanner_revision + 1, route_received=spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at + timedelta(seconds=1))
    result = reconstruct_compartment_scan_history([visible, later], [], spillover_sheet_desk.scan_revision_window)
    assert result.active_compartment_scans == (visible,)
    now = replace(later, route_received=spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at)
    result = reconstruct_compartment_scan_history([visible, now], [], spillover_sheet_desk.scan_revision_window)
    assert result.active_compartment_scans == (now,)


def test_trap_42_training_label_at_cutoff_is_mature(spillover_sheet_desk):
    # TRAP-42
    sample = spillover_sheet_desk.compartment_scan_population.slot_occupancy_training[2]
    edge = replace(sample.pickup_confirmation, route_received=spillover_sheet_desk.scan_revision_window.slot_occupancy_fit_end)
    future = replace(edge, route_received=edge.route_received + timedelta(microseconds=1))
    visible = reconstruct_compartment_scan_history([sample.compartment_scan], [edge], spillover_sheet_desk.scan_revision_window)
    excluded = reconstruct_compartment_scan_history([sample.compartment_scan], [future], spillover_sheet_desk.scan_revision_window)
    assert visible.slot_occupancy_training[0].pickup_confirmation == edge
    assert not excluded.slot_occupancy_training
    assert excluded.excluded == {'late_receipt': 1}


def test_training_and_holdout_partition_disjoint(spillover_sheet_desk):
    pickup_class = spillover_sheet_desk.compartment_scan_population
    assert not {p.compartment_scan.key for p in pickup_class.slot_occupancy_training} & {p.compartment_scan.key for p in pickup_class.compartment_check_holdout}
    assert max(p.compartment_scan.first_scan_at for p in pickup_class.slot_occupancy_training) < spillover_sheet_desk.scan_revision_window.slot_occupancy_fit_end
    assert min(p.compartment_scan.first_scan_at for p in pickup_class.compartment_check_holdout) >= spillover_sheet_desk.scan_revision_window.compartment_check_holdout_start
    for pair in pickup_class.slot_occupancy_training:
        assert pair.pickup_confirmation.route_received <= spillover_sheet_desk.scan_revision_window.slot_occupancy_fit_end
        assert pair.pickup_confirmation.pickup_confirmation_confirmed_at > pair.compartment_scan.first_scan_at


def test_trap_23_embargo_membership_is_half_open(spillover_sheet_desk, visible):
    # TRAP-23
    embargo = spillover_sheet_desk.scan_revision_window.slot_occupancy_fit_end
    historical = replace(visible, load_period='history', first_scan_at=embargo, route_received=embargo)
    result = reconstruct_compartment_scan_history([historical], [], spillover_sheet_desk.scan_revision_window)
    assert result.excluded == {'embargo': 1}
    next_phase = replace(historical, first_scan_at=spillover_sheet_desk.scan_revision_window.compartment_check_holdout_start,
                         route_received=spillover_sheet_desk.scan_revision_window.compartment_check_holdout_start)
    assert reconstruct_compartment_scan_history([next_phase], [], spillover_sheet_desk.scan_revision_window).excluded == {'no_receipt': 1}


def test_conflicting_outcomes_not_picked_by_input_order(spillover_sheet_desk):
    pair = spillover_sheet_desk.compartment_scan_population.slot_occupancy_training[4]
    a, b = pair.pickup_confirmation, replace(pair.pickup_confirmation, value=pair.pickup_confirmation.value + 1)
    x = reconstruct_compartment_scan_history([pair.compartment_scan], [a, b], spillover_sheet_desk.scan_revision_window)
    y = reconstruct_compartment_scan_history([pair.compartment_scan], [b, a], spillover_sheet_desk.scan_revision_window)
    assert not x.slot_occupancy_training and not y.slot_occupancy_training
    assert x.excluded == y.excluded == {'conflicting_receipts': 1}


def test_no_cross_phase_revision_can_promote_a_work_order(spillover_sheet_desk, visible):
    wrong_phase = replace(visible, scanner_revision=2, load_period='history')
    result = reconstruct_compartment_scan_history([visible, wrong_phase], [], spillover_sheet_desk.scan_revision_window)
    assert not result.active_compartment_scans
    assert result.excluded == {'mixed_phase_revision': 1}


def test_point_in_time_evidence_does_not_read_the_reinspection(spillover_sheet_desk):
    compartment_scan_intake, pickup_confirmations, _ = load_compartment_scan_packet(ROOT / 'sample_data')
    pair = next(row for row in spillover_sheet_desk.compartment_scan_population.slot_occupancy_training if any(r.key == row.compartment_scan.key and r.scanner_revision == 2 for r in compartment_scan_intake.records))
    active_compartment_scans = spillover_sheet_desk.detail(pair.compartment_scan.key)['evidence']
    assert active_compartment_scans['revision'] == 1
    assert active_compartment_scans['known_target'] == pair.pickup_confirmation.value
    assert active_compartment_scans['role'] == 'training'


def test_naive_or_inverted_window_refused(spillover_sheet_desk):
    scan_revision_window = spillover_sheet_desk.scan_revision_window
    with pytest.raises(ValueError, match='window_order'):
        ScanRevisionWindow(scan_revision_window.compartment_check_holdout_end, scan_revision_window.compartment_check_holdout_start, scan_revision_window.scan_revision_frozen_at, 5)
    with pytest.raises(ValueError, match='window_timezone_required'):
        replace(scan_revision_window, scan_revision_frozen_at=scan_revision_window.scan_revision_frozen_at.replace(tzinfo=None))


def test_area_history_excludes_future_and_unlabelled_orders(spillover_sheet_desk):
    from parcelbank.receipt_cutoffs.service import compartment_scan_dispatch_history
    locker_bank = next(iter(sorted({row.locker_bank for row in spillover_sheet_desk.active_compartment_scans.values()})))
    before = compartment_scan_dispatch_history(spillover_sheet_desk.compartment_scan_population, spillover_sheet_desk.compartment_scan_intake.records, locker_bank)
    assert before['area'] == locker_bank
    assert before['rows']
    for row in before['rows']:
        assert row['observed_at'] < spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at.isoformat()
        assert row['status'] in {'matured', 'waiting_evidence'}
    with pytest.raises(ValueError, match='invalid_history_limit'):
        compartment_scan_dispatch_history(spillover_sheet_desk.compartment_scan_population, spillover_sheet_desk.compartment_scan_intake.records, locker_bank, 0)


def test_revision_diff_does_not_invent_an_unseen_revision(spillover_sheet_desk):
    from parcelbank.receipt_cutoffs.service import compare_scan_revisions
    second = next(row for row in spillover_sheet_desk.compartment_scan_intake.records if row.scanner_revision>1)
    first = next(row for row in spillover_sheet_desk.compartment_scan_intake.records if row.key==second.key and row.scanner_revision==1)
    result = compare_scan_revisions(first, second)
    assert result['key'] == first.key
    assert result['to'] > result['from']
    assert any(item['field']=='impact' for item in result['changes'])
    assert result['received_gap_hours'] == pytest.approx((second.route_received-first.route_received).total_seconds()/3600)
    with pytest.raises(ValueError, match='revision_not_forward'):
        compare_scan_revisions(second, first)
    with pytest.raises(ValueError, match='different_work_orders'):
        other = next(row for row in spillover_sheet_desk.compartment_scan_intake.records if row.key!=first.key and row.scanner_revision==1)
        compare_scan_revisions(first, replace(other, scanner_revision=2))
