from collections import Counter
from dataclasses import replace

import pytest

from parcelbank.transfer_cells.service import prepare_spillover_sheet, propose_spillover_sheet_line
from parcelbank.locker_balance.accounting import slot_occupancy_observed_risk, balance_spillover_sheet, settle_spillover_sheet
from parcelbank.locker_balance.service import compare, spillover_sheet_replay_batches
from parcelbank.settings import DEFAULT_BUDGET, EXPOSURE_LIMIT, HIGH_FIRST, TARGET_MAX


def actual_plan(spillover_sheet_desk, budget):
    spillover_sheet_capacity = spillover_sheet_desk.spillover_sheet_capacity(budget)
    choices = [propose_spillover_sheet_line(compartment_scan, spillover_sheet_desk.forecasts[key], spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at) for key, compartment_scan in spillover_sheet_desk.active_compartment_scans.items()]
    return prepare_spillover_sheet(choices, spillover_sheet_capacity), spillover_sheet_capacity


@pytest.mark.parametrize('available', [0, 1, 4, DEFAULT_BUDGET, 55, 150])
def test_conservation_and_channel_balances(spillover_sheet_desk, available):
    sheet, budget = actual_plan(spillover_sheet_desk, available)
    audit = balance_spillover_sheet(sheet, budget)
    counts = Counter(item.status for item in sheet.rows)
    assert audit['counts'] == {key: counts[key] for key in ('scheduled', 'held', 'queued')}
    assert audit['spent'] + audit['unused'] == available
    assert all(x + y + z == n for x, y, z, n in zip(audit['channels_used'], audit['channels_remaining'], audit['reserved'], audit['opening']))


def test_manual_overbooking_cannot_reconcile(spillover_sheet_desk):
    schedule, spillover_sheet_capacity = actual_plan(spillover_sheet_desk, DEFAULT_BUDGET)
    bad = replace(schedule, remaining=schedule.remaining + 1)
    with pytest.raises(ValueError, match='dispatch_capacity_mismatch'):
        balance_spillover_sheet(bad, spillover_sheet_capacity)


def test_channel_debit_mismatch_is_identified(spillover_sheet_desk):
    schedule, cap = actual_plan(spillover_sheet_desk, DEFAULT_BUDGET)
    modified = replace(schedule, spillover_sheet_unused_channels=(schedule.spillover_sheet_unused_channels[0] + 1, *schedule.spillover_sheet_unused_channels[1:]))
    with pytest.raises(ValueError, match='channel_balance_mismatch:0'):
        balance_spillover_sheet(modified, cap)


def test_loss_orientation_matches_business_meaning():
    assert slot_occupancy_observed_risk(0) == (0 if HIGH_FIRST else TARGET_MAX)
    assert slot_occupancy_observed_risk(TARGET_MAX) == (TARGET_MAX if HIGH_FIRST else 0)


def test_zero_budget_has_no_realized_priority_value(spillover_sheet_desk):
    spillover_sheet_comparison = compare(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_check_report, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout, spillover_sheet_desk.spillover_sheet_capacity(0))
    assert spillover_sheet_comparison.slot_occupancy_model.value == spillover_sheet_comparison.slot_occupancy_baseline.value == 0
    assert spillover_sheet_comparison.slot_occupancy_model.missed == spillover_sheet_comparison.slot_occupancy_model.exposed
    assert spillover_sheet_comparison.gained == spillover_sheet_comparison.lost == ()


def test_replay_never_compares_different_work_orders(spillover_sheet_desk):
    days = list(spillover_sheet_replay_batches(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_check_report, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout, spillover_sheet_desk.spillover_sheet_capacity(4)))
    assert len(days) > 1
    for spillover_sheet_candidate, prior, outcome in days:
        assert {row.propose_spillover_sheet_line.key for row in spillover_sheet_candidate.rows} == {row.propose_spillover_sheet_line.key for row in prior.rows} == set(outcome)
        assert settle_spillover_sheet(spillover_sheet_candidate, outcome).exposed == settle_spillover_sheet(prior, outcome).exposed


def test_unpaired_actual_does_not_silently_become_zero(spillover_sheet_desk):
    sheet, _ = actual_plan(spillover_sheet_desk, DEFAULT_BUDGET)
    with pytest.raises(ValueError, match='outcome_not_matched'):
        settle_spillover_sheet(sheet, {})


def test_held_high_value_is_visible_and_never_counted_as_caught(spillover_sheet_desk):
    sheet, _ = actual_plan(spillover_sheet_desk, 0)
    pickup_confirmation_outcomes = {row.propose_spillover_sheet_line.key: (TARGET_MAX if HIGH_FIRST else 0) for row in sheet.rows}
    audit = settle_spillover_sheet(sheet, pickup_confirmation_outcomes)
    assert audit.held_exposure > 0
    assert audit.exposed == len(sheet.rows) == audit.missed
    assert audit.value == audit.spillover_sheet_selected == 0


def test_district_spend_reconciles_with_the_total_and_separates_waiting_exposure(spillover_sheet_desk):
    spillover_sheet = spillover_sheet_desk.spillover_sheet(4)
    totals = spillover_sheet['districts']
    assert sum(value['spent'] for value in totals.values()) == spillover_sheet['audit']['spent']
    assert sum(value['held'] for value in totals.values()) == spillover_sheet['audit']['counts']['held']
    assert sum(value['queued'] for value in totals.values()) == spillover_sheet['audit']['counts']['queued']
    assert any(value['unserved_priority'] > 0 for value in totals.values())
    for channel, spillover_sheet_consumed in enumerate(spillover_sheet['audit']['channels_used']):
        assert sum(value['channel_use'][channel] for value in totals.values()) == spillover_sheet_consumed


def test_budget_curve_is_monotonic_in_capacity_and_uses_same_order_population(spillover_sheet_desk):
    from parcelbank.locker_balance.service import spillover_sheet_budget_curve
    curve = spillover_sheet_budget_curve(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_check_report, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout, 25, 5)
    assert [row['budget'] for row in curve] == [0, 5, 10, 15, 20, 25]
    assert all(row['selected'] >= row['exposed'] - row['missed'] >= 0 for row in curve)
    with pytest.raises(ValueError, match='invalid_curve_range'):
        spillover_sheet_budget_curve(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_check_report, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout, 0, 5)


def test_channel_accounting_has_three_independent_ledgers(spillover_sheet_desk):
    from parcelbank.locker_balance.audit import spillover_sheet_channel_summary
    spillover_sheet = spillover_sheet_desk.spillover_sheet()
    compartment_check_report = spillover_sheet_desk.spillover_sheet_channel_audit()
    total = spillover_sheet_desk.spillover_sheet_capacity(spillover_sheet['budget'])
    assert {item['channel'] for item in compartment_check_report['channels']} == {'primary','secondary','transport'}
    assert all(item['used'] + item['remaining'] + item['reserved'] == item['opening'] for item in compartment_check_report['channels'])
    assert [item['opening'] for item in compartment_check_report['channels']] == list(total.spillover_sheet_channels)


def test_exposure_per_group_does_not_mix_observed_groups(spillover_sheet_desk):
    from parcelbank.locker_balance.audit import slot_occupancy_exposure_by_group
    from parcelbank.transfer_cells.service import prepare_spillover_sheet, propose_spillover_sheet_line
    choices = [propose_spillover_sheet_line(row, spillover_sheet_desk.forecasts[key], spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at) for key,row in list(spillover_sheet_desk.active_compartment_scans.items())[:18]]
    sheet = prepare_spillover_sheet(choices, spillover_sheet_desk.spillover_sheet_capacity(12))
    pickup_confirmation_outcomes = {row.propose_spillover_sheet_line.key: 1.0 for row in sheet.rows}
    compartment_check_report = slot_occupancy_exposure_by_group(sheet.rows, pickup_confirmation_outcomes)
    assert sum(item['orders'] for item in compartment_check_report.values()) == 18
    assert all(item['accepted'] <= item['orders'] for item in compartment_check_report.values())
    assert all(-1e-6 <= item['share'] <= 1 for item in compartment_check_report.values())
    assert sum(item['accepted'] for item in compartment_check_report.values()) == len(sheet.spillover_sheet_selected())


def test_negative_wait_window_or_release_before_availability_is_refused():
    from parcelbank.locker_balance.audit import decision_lag, order_key
    from datetime import datetime, timezone
    with pytest.raises(ValueError, match='negative_dispatch_window'):
        order_key(1, -1, 'bad')
    with pytest.raises(ValueError, match='release_before_availability'):
        decision_lag(datetime(2026,10,1,tzinfo=timezone.utc), datetime(2026,9,30,tzinfo=timezone.utc))
    assert order_key(2, 4, 'b') < order_key(1, 1, 'a')
