import csv
import io
from concurrent.futures import ThreadPoolExecutor

import pytest

from parcelbank.parcel_handoff.contracts import PublishError, StalePlan
from parcelbank.parcel_handoff.export import digest, export_spillover_sheet_csv, spreadsheet
from parcelbank.parcel_handoff.service import active_compartment_scans, locker_transfer_log_history, sign_spillover_sheet, read_locker_transfer_log
from parcelbank.parcel_handoff.storage import LockerTransferLog
from parcelbank.settings import DEFAULT_BUDGET


@pytest.fixture
def archive(tmp_path):
    return LockerTransferLog(tmp_path / 'work' / 'register.sqlite3')


def test_trap_26_stale_version_preserves_signed_document(archive, spillover_sheet_desk):
    # TRAP-26
    before = spillover_sheet_desk.spillover_sheet(DEFAULT_BUDGET)
    after = spillover_sheet_desk.spillover_sheet(DEFAULT_BUDGET + 3)
    issued = sign_spillover_sheet(archive, before, digest(before), 0, '样例值班员')
    assert issued['version'] == 1
    with pytest.raises(StalePlan, match='register_changed'):
        sign_spillover_sheet(archive, after, digest(after), 0, '第二位值班员')
    assert locker_transfer_log_history(archive)[0]['document'] == digest(before)
    assert digest(read_locker_transfer_log(archive, 1)['plan']) == digest(before)


def test_retry_same_document_reuses_existing_version(archive, spillover_sheet_desk):
    data = spillover_sheet_desk.spillover_sheet()
    first = sign_spillover_sheet(archive, data, digest(data), 0, '第一堂班')
    retry = sign_spillover_sheet(archive, data, digest(data), 0, '第二堂班')
    assert retry == first | {'replay': True}
    assert len(locker_transfer_log_history(archive)) == 1


def test_two_different_submissions_cannot_both_win(archive, spillover_sheet_desk):
    sheets = [spillover_sheet_desk.spillover_sheet(), spillover_sheet_desk.spillover_sheet(DEFAULT_BUDGET + 1)]
    def submit(sheet):
        try:
            return sign_spillover_sheet(archive, sheet, digest(sheet), 0, '当班复核员')['version']
        except StalePlan:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, sheets))
    assert sorted(x for x in results if x is not None) == [1]
    assert len(locker_transfer_log_history(archive)) == 1
    assert active_compartment_scans(archive) == 1


def test_content_digest_checks_budget_and_decisions(archive, spillover_sheet_desk):
    original = spillover_sheet_desk.spillover_sheet()
    wrong = original | {'budget': 150}
    assert digest(original) != digest(wrong)
    with pytest.raises(StalePlan, match='plan_changed'):
        sign_spillover_sheet(archive, wrong, digest(original), 0, '调度员')
    assert active_compartment_scans(archive) == 0


def test_empty_plan_and_blank_operator_cannot_be_signed(archive, spillover_sheet_desk):
    spillover_sheet = spillover_sheet_desk.spillover_sheet(0)
    with pytest.raises(PublishError, match='nothing_to_publish'):
        sign_spillover_sheet(archive, spillover_sheet, digest(spillover_sheet), 0, '试验席')
    with pytest.raises(PublishError, match='invalid_operator'):
        sign_spillover_sheet(archive, spillover_sheet, digest(spillover_sheet), 0, '   ')
    assert not locker_transfer_log_history(archive)


def test_export_does_not_lose_held_and_queued_records(spillover_sheet_desk):
    spillover_sheet = spillover_sheet_desk.spillover_sheet()
    output = csv.DictReader(io.StringIO(export_spillover_sheet_csv(spillover_sheet).lstrip('\ufeff')))
    result = {row['单据']: row for row in output}
    assert len(result) == len(spillover_sheet['rows'])
    for item in spillover_sheet['rows']:
        assert result[item['key']]['状态'] == item['status']
        assert result[item['key']]['原因'] == item['reason']


@pytest.mark.parametrize('content', ['=3+2', '+1+2', '-1+2', ' @SUM(A1:B1)'])
def test_spreadsheet_cells_with_formulas_are_neutralized(content):
    assert spreadsheet(content).startswith("'")
    assert spreadsheet(13) == 13


def test_history_paginates_newest_first_and_reads_exact_version(archive, spillover_sheet_desk):
    v1, v2 = spillover_sheet_desk.spillover_sheet(), spillover_sheet_desk.spillover_sheet(DEFAULT_BUDGET + 1)
    sign_spillover_sheet(archive, v1, digest(v1), 0, '第一班')
    sign_spillover_sheet(archive, v2, digest(v2), 1, '第二班')
    assert locker_transfer_log_history(archive, limit=1)[0]['version'] == 2
    assert locker_transfer_log_history(archive, before=2)[0]['version'] == 1
    assert read_locker_transfer_log(archive, 3) is None


def test_release_summary_is_a_read_only_view_of_the_immutable_plan(spillover_sheet_desk):
    from pathlib import Path
    from parcelbank.parcel_handoff.export import locker_transfer_log_signed_summary
    data = spillover_sheet_desk.spillover_sheet()
    locker_transfer_log_entry = {'version':1,'document':digest(data),'operator':'值班员','issued_at':'2026-11-28T00:00:00Z','budget':data['budget'],'replay':False}
    summarize_locker_transfer_log = locker_transfer_log_signed_summary(locker_transfer_log_entry, data)
    assert summarize_locker_transfer_log['version'] == 1
    assert summarize_locker_transfer_log['document'] == digest(data)
    assert sum(summarize_locker_transfer_log['status_counts'].values()) == len(data['rows'])
    assert summarize_locker_transfer_log['areas'] == len(data['districts'])
    assert not summarize_locker_transfer_log['replayed']


def test_signed_summary_does_not_reopen_the_register_on_a_missing_version(archive):
    assert locker_transfer_log_history(archive, limit=10) == []
    assert active_compartment_scans(archive) == 0
