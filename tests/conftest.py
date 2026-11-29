import pytest
from dataclasses import replace

from parcelbank.workflow import SpilloverSheetDesk


@pytest.fixture(scope='session')
def spillover_sheet_desk():
    return SpilloverSheetDesk()


@pytest.fixture
def visible(spillover_sheet_desk):
    return next(iter(spillover_sheet_desk.active_compartment_scans.values()))


@pytest.fixture
def spillover_sheet_eligible(spillover_sheet_desk):
    return next(spillover_sheet_desk.active_compartment_scans[item['key']] for item in spillover_sheet_desk.spillover_sheet()['rows'] if item['status'] == 'scheduled')
