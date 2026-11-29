from dataclasses import replace

import pytest

from parcelbank.dwell_neighbors.service import estimate_compartment_scan
from parcelbank.locker_replay.service import replay_spillover_sheet, review_slot_occupancy
from parcelbank.locker_replay.validation import slot_occupancy_calibration_bins, slot_occupancy_error_band, loss
from parcelbank.settings import CLASSIFIER, QUANTILE, TARGET_MAX


def test_trap_44_empty_reliability_bins_have_no_fake_zero(spillover_sheet_desk):
    # TRAP-44
    calibration = slot_occupancy_calibration_bins([])
    assert len(calibration) == 5
    assert all(item['size'] == 0 for item in calibration)
    assert all(item['predicted'] is None and item['observed'] is None for item in calibration)
    assert sum(item['size'] for item in spillover_sheet_desk.compartment_check_report.reliability) == len(spillover_sheet_desk.compartment_scan_population.compartment_check_holdout)


def test_sample_too_small_for_release_quality(spillover_sheet_desk, visible):
    tiny = replay_spillover_sheet(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout[:2])
    assert not tiny.usable
    assert tiny.reason == 'holdout_too_small'
    assert tiny.overall.count == 2
    compartment_check = review_slot_occupancy(visible, estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, visible), tiny)
    assert compartment_check.fallback
    assert 0 <= compartment_check.lower <= compartment_check.chosen <= compartment_check.upper <= TARGET_MAX


def test_trap_43_unknown_cohort_cannot_be_automatically_dispatched(spillover_sheet_desk, visible):
    # TRAP-43
    unknown = replace(visible, pickup_class='迁入待验')
    slot_occupancy = estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, unknown)
    result = review_slot_occupancy(unknown, slot_occupancy, spillover_sheet_desk.compartment_check_report)
    assert result.requires_review
    assert result.fallback == 'unknown_or_sparse_cohort'
    assert result.chosen == slot_occupancy.slot_occupancy_baseline


def test_two_missing_signals_route_to_manual_review(spillover_sheet_desk, spillover_sheet_eligible):
    compartment_scan = replace(spillover_sheet_eligible, values=(None, None, spillover_sheet_eligible.values[-1]))
    slot_occupancy = estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, compartment_scan)
    evidence = review_slot_occupancy(compartment_scan, slot_occupancy, spillover_sheet_desk.compartment_check_report)
    assert evidence.fallback == 'insufficient_readings'
    assert evidence.requires_review is True


def test_report_compares_against_the_same_holdout(spillover_sheet_desk):
    backtest = spillover_sheet_desk.compartment_check_report
    assert sum(group.count for group in backtest.groups.values()) == backtest.overall.count
    assert backtest.overall.slot_occupancy_error >= 0
    assert backtest.overall.slot_occupancy_baseline_error > 0
    assert backtest.usable
    assert backtest.overall.slot_occupancy_error < backtest.overall.slot_occupancy_baseline_error


def test_non_symmetric_quantile_loss_or_symmetric_baseline():
    under, over = loss(1.0, .5), loss(.5, 1.0)
    if QUANTILE is None:
        assert under == over == (.25 if CLASSIFIER else .5)
    else:
        assert under == pytest.approx(.425)
        assert over == pytest.approx(.075)


def test_uncertainty_band_uses_order_statistic():
    assert slot_occupancy_error_band([]) is None
    assert slot_occupancy_error_band([7, 1, 4, 2], .5) == 4
    assert slot_occupancy_error_band([.2], .9) == .2


def test_extreme_probabilities_land_in_last_bin(spillover_sheet_desk, visible):
    predicted = replace(estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, visible), value=TARGET_MAX)
    bins = slot_occupancy_calibration_bins([(TARGET_MAX, predicted)])
    assert bins[-1]['size'] == 1
    assert bins[-1]['observed'] == TARGET_MAX
    assert bins[-1]['predicted'] == TARGET_MAX


def test_replace_gate_names_each_blocker_instead_of_boole(spillover_sheet_desk):
    from parcelbank.locker_replay.service import locker_transfer_log_eligibility
    assert not locker_transfer_log_eligibility(spillover_sheet_desk.compartment_check_report)['blocked']
    weak = replace(spillover_sheet_desk.compartment_check_report, overall=replace(spillover_sheet_desk.compartment_check_report.overall, slot_occupancy_error=spillover_sheet_desk.compartment_check_report.overall.slot_occupancy_baseline_error + 1))
    gate = locker_transfer_log_eligibility(weak)
    assert gate['blocked'] and 'model_worse_than_historical_baseline' in gate['reasons']
    assert gate['count'] == weak.overall.count
    assert gate['model_loss'] == weak.overall.slot_occupancy_error
    assert gate['baseline_loss'] == weak.overall.slot_occupancy_baseline_error
