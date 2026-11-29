from dataclasses import replace
from datetime import timedelta

import pytest

from parcelbank.transfer_cells.contracts import SpilloverSheetCapacity, SpilloverSheetCandidate
from parcelbank.transfer_cells.domain import spillover_sheet_eligibility, spillover_sheet_protected_units
from parcelbank.transfer_cells.service import prepare_spillover_sheet, propose_spillover_sheet_line
from parcelbank.settings import CHANNEL_LIMITS


def job(key, locker_bank='东区', spillover_sheet_priority=4, cost=(1, 1, 1), compartment_units=1, gate=None):
    return SpilloverSheetCandidate(key, locker_bank, 'fixture-group', cost, compartment_units, spillover_sheet_priority, gate, '验证申请', 8, 2)


def test_protected_receipts_hold_even_under_large_budget(spillover_sheet_desk):
    spillover_sheet = spillover_sheet_desk.spillover_sheet(150)
    decisions = {item['key']: item for item in spillover_sheet['rows']}
    protected = [row for row in spillover_sheet_desk.active_compartment_scans.values() if row.customer_hold]
    assert protected
    for row in protected:
        assert decisions[row.key]['status'] == 'held'
        assert decisions[row.key]['reason'] == 'custody_locked'


def test_zero_budget_only_queues_eligible_rows(spillover_sheet_desk):
    document = spillover_sheet_desk.spillover_sheet(0)
    assert document['audit']['spent'] == 0
    assert document['audit']['counts']['scheduled'] == 0
    assert document['audit']['counts']['held'] > 0
    assert document['audit']['counts']['queued'] > 0
    assert all(row['reason'] == 'budget_exhausted' for row in document['rows'] if row['status'] == 'queued')


def test_shared_area_quota_prevents_same_area_from_occupying_every_slot():
    rows = [job('C', locker_bank='西区'), job('A'), job('B')]
    sheet = prepare_spillover_sheet(rows, SpilloverSheetCapacity(5, (6, 6, 6), 1))
    decisions = {row.propose_spillover_sheet_line.key: row for row in sheet.rows}
    assert decisions['A'].status == decisions['C'].status == 'scheduled'
    assert decisions['B'].reason == 'area_limit'
    assert sheet.remaining == 3


def test_trap_19_priority_is_order_independent():
    # TRAP-19
    before = [job('B'), job('D', spillover_sheet_priority=10), job('A')]
    cap = SpilloverSheetCapacity(2, (6, 6, 6), 3)
    a, b = prepare_spillover_sheet(before, cap), prepare_spillover_sheet(list(reversed(before)), cap)
    assert a == b
    assert [r.propose_spillover_sheet_line.key for r in a.spillover_sheet_selected()] == ['D', 'A']


def test_failed_channel_does_not_partially_debit_other_channels():
    cap = SpilloverSheetCapacity(9, (4, 0, 5), 3)
    impossible = job('X', spillover_sheet_priority=9, cost=(3, 1, 0))
    spillover_sheet_possible = job('Y', spillover_sheet_priority=1, cost=(2, 0, 1))
    sheet = prepare_spillover_sheet([impossible, spillover_sheet_possible], cap)
    assert sheet.rows[0].reason == 'channel_exhausted:1'
    assert sheet.rows[1].status == 'scheduled'
    assert sheet.remaining == 8
    assert all(balance >= 0 for balance in sheet.spillover_sheet_unused_channels)


def test_duplicate_work_order_is_rejected_without_returning_partial_plan():
    with pytest.raises(ValueError, match='duplicate_dispatch_key'):
        prepare_spillover_sheet([job('same'), job('same', locker_bank='西区')], SpilloverSheetCapacity(10, (10, 10, 10), 2))


def test_due_at_exact_freeze_is_hold(spillover_sheet_desk, spillover_sheet_eligible):
    review = spillover_sheet_desk.forecasts[spillover_sheet_eligible.key]
    due = replace(spillover_sheet_eligible, swap_closes=spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at)
    result = propose_spillover_sheet_line(due, review, spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at)
    assert result.spillover_sheet_hours_left == 0
    assert result.spillover_sheet_hold_reason == 'missed_window'


def test_contract_cannot_reserve_more_than_exists():
    for limit in [(0, 0, 0), CHANNEL_LIMITS]:
        reserve = spillover_sheet_protected_units(SpilloverSheetCapacity(30, limit, 4))
        assert len(reserve) == len(limit)
        assert all(0 <= amount <= count for amount, count in zip(reserve, limit))


def test_domain_constraint_is_seen_from_plan_evidence(spillover_sheet_desk):
    for entry in spillover_sheet_desk.spillover_sheet()['rows']:
        row = spillover_sheet_desk.active_compartment_scans[entry['key']]
        hours = (row.swap_closes - spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at).total_seconds() / 3600
        spillover_sheet_resource_units, hold, rule, weight = spillover_sheet_eligibility(row, hours)
        assert spillover_sheet_resource_units == entry['costs']
        assert rule == entry['rule']
        assert weight > 0


def test_budget_alternative_reports_exactly_the_added_and_removed_work_orders(spillover_sheet_desk):
    before, after = spillover_sheet_desk.spillover_sheet(0), spillover_sheet_desk.spillover_sheet(25)
    net = spillover_sheet_desk.alternatives(0, 25)
    existing = {x['key'] for x in before['rows'] if x['status'] == 'scheduled'}
    upcoming = {x['key'] for x in after['rows'] if x['status'] == 'scheduled'}
    assert set(net['in']) == upcoming - existing
    assert set(net['out']) == existing - upcoming
    assert net['before_scheduled'] == len(existing)
    assert net['after_scheduled'] == len(upcoming)
    customer_hold = {x['key'] for x in before['rows'] if x['reason'] == 'custody_locked'}
    assert not customer_hold.intersection(row['key'] for row in net['changes'])
    assert not spillover_sheet_desk.alternatives(25,25)['changes']


def test_unmet_orders_reference_a_real_accepted_order_not_an_imaginary_slot():
    from parcelbank.transfer_cells.service import spillover_sheet_unmet
    rows = [job('accepted', locker_bank='东区', spillover_sheet_priority=9, cost=(1, 2, 3)), job('waiting', locker_bank='东区', spillover_sheet_priority=2, cost=(1, 1, 0))]
    spillover_sheet = prepare_spillover_sheet(rows, SpilloverSheetCapacity(1, (6, 6, 6), 2))
    blocked = spillover_sheet_unmet(rows, spillover_sheet)
    assert len(blocked) == 1
    assert blocked[0]['blocked'] == 'waiting'
    assert blocked[0]['used'] == 'accepted'
    assert blocked[0]['priority_gap'] > 0
    assert work_order_balance(spillover_sheet) == SpilloverSheetCapacity(1, (6, 6, 6), 2).total


def work_order_balance(spillover_sheet):
    return sum(row.propose_spillover_sheet_line.compartment_units for row in spillover_sheet.spillover_sheet_selected()) + spillover_sheet.remaining
