from dataclasses import replace
from datetime import timedelta

import pytest

from parcelbank.transfer_cells.domain import spillover_sheet_eligibility
from parcelbank.transfer_cells.service import propose_spillover_sheet_line
from parcelbank.settings import COHORTS


@pytest.mark.parametrize('case', ((2, (24, 34, 15), 3, 'office_pickup_window', (0, 1, 1)), (2, (24, 34, 15), 4, None, (0, 1, 1))))
def test_specific_domain_transition(case, spillover_sheet_desk, spillover_sheet_eligible):
    group, values, remaining, expected_hold, expected_channels = case
    due = spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at + timedelta(hours=remaining)
    row = replace(spillover_sheet_eligible, pickup_class=COHORTS[group], values=values, compartment_units=3,
                  customer_hold=False, dispatch_approved=True, swap_closes=due)
    spillover_sheet_channels, hold, rule, multiplier = spillover_sheet_eligibility(row, remaining)
    assert spillover_sheet_channels == expected_channels
    assert hold == expected_hold
    assert rule.strip()
    assert multiplier > 0
    dispatched = propose_spillover_sheet_line(row, spillover_sheet_desk.forecasts[spillover_sheet_eligible.key], spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at)
    assert dispatched.spillover_sheet_resource_units == expected_channels
    assert dispatched.spillover_sheet_hold_reason == expected_hold
    assert dispatched.rule == rule
    assert dispatched.spillover_sheet_hours_left == remaining


def test_domain_hold_cannot_consume_capacity(spillover_sheet_desk, spillover_sheet_eligible):
    from parcelbank.transfer_cells.service import prepare_spillover_sheet
    config = spillover_sheet_desk.spillover_sheet_capacity(80)
    group, values, hours, hold, _ = (2, (24, 34, 15), 3, 'office_pickup_window', (0, 1, 1))
    compartment_scan = replace(spillover_sheet_eligible, pickup_class=COHORTS[group], values=values, compartment_units=3,
                      customer_hold=False, dispatch_approved=True,
                      swap_closes=spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at + timedelta(hours=hours))
    compartment_check = spillover_sheet_desk.forecasts[spillover_sheet_eligible.key]
    job = propose_spillover_sheet_line(compartment_scan, compartment_check, spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at)
    decision = prepare_spillover_sheet([job], config)
    assert decision.rows[0].reason == hold
    assert decision.rows[0].status == 'held'
    assert decision.remaining == config.total
    assert tuple(a+b for a,b in zip(decision.spillover_sheet_unused_channels,decision.spillover_sheet_protected_units)) == config.spillover_sheet_channels
