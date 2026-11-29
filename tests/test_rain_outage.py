from dataclasses import replace
from datetime import timedelta

import pytest

from parcelbank.dwell_neighbors.service import estimate_compartment_scan
from parcelbank.parcel_signals.service import encode_compartment_scan
from parcelbank.rain_outage import service as rain_outage
from parcelbank.rain_outage.service import (
    RAIN, RAIN_FREE, _decide, assess_area, detect_outage, serialize_decisions,
)
from parcelbank.receipt_cutoffs.service import reconstruct_compartment_scan_history
from parcelbank.settings import RAIN_FREE_SIGNAL_INDICES
from parcelbank.workflow import SpilloverSheetDesk


def outside_ticket(spillover_sheet_desk):
    return next(row for row in spillover_sheet_desk.active_compartment_scans.values()
                if row.values[2] is None)


def test_outage_area_detected_only_when_every_live_ticket_lacks_rain(spillover_sheet_desk):
    outage = detect_outage(spillover_sheet_desk.active_compartment_scans.values())
    assert '西区-4' in outage
    assert '东区-1' not in outage
    partially_missing = replace(spillover_sheet_desk.active_compartment_scans['1707-0621'], values=(None, None, None))
    assert '东区-1' not in detect_outage([*spillover_sheet_desk.active_compartment_scans.values(), partially_missing])


def test_system_keeps_rain_for_normal_lockers_and_drops_it_only_where_unavailable(spillover_sheet_desk):
    report = spillover_sheet_desk.rain_outage_report()
    assert report['declared_outage'] == ['西区-4']
    assert '西区-4' in report['rain_free']
    assert len(report['rain']) >= 10
    assert set(report['rain']) == set(report['areas']) - set(report['rain_free']) - set(report['manual'])
    # 正常柜保留雨量口径, 断报柜弃用, 两者同时存在, 不是全班一刀切。
    normal = report['areas']['东区-1']
    assert normal['caliber'] == 'with_rain' and 2 in normal['signals']
    outage = report['areas']['西区-4']
    assert outage['outage'] and outage['caliber'] == 'rain_free' and 2 not in outage['signals']


def test_rain_free_caliber_trains_and_scores_with_the_same_feature_set(spillover_sheet_desk):
    reference = spillover_sheet_desk.rain_free_model.compartment_scan_reference
    assert reference.signal_indices == RAIN_FREE == tuple(RAIN_FREE_SIGNAL_INDICES)
    assert not reference.rain_included
    assert 'rain_mm' not in reference.names
    assert 'rain_aged_pickup' not in reference.names
    assert 'missing:rain_mm' not in reference.names
    row = outside_ticket(spillover_sheet_desk)
    assert len(encode_compartment_scan(reference, row).vector) == len(reference.names)
    with_rain = spillover_sheet_desk.slot_occupancy_model.compartment_scan_reference
    assert with_rain.signal_indices == RAIN and with_rain.rain_included
    # 同一无雨量口径, 训练参考与线上编码共享同一个特征定义。
    assert len(encode_compartment_scan(reference, row).vector) == len(reference.names)


def test_rain_free_forecast_ignores_late_rain_entry(spillover_sheet_desk):
    row = outside_ticket(spillover_sheet_desk)
    original = estimate_compartment_scan(spillover_sheet_desk.rain_free_model, row)
    with_rain = replace(row, values=(row.values[0], row.values[1], 36.0))
    same = estimate_compartment_scan(spillover_sheet_desk.rain_free_model, with_rain)
    assert same.value == pytest.approx(original.value)
    # 雨量口径则会响应这一读数, 说明两者确实不同口径。
    assert (estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, with_rain).value
            != pytest.approx(estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, row).value))


def test_late_rain_revision_does_not_change_the_signed_shift_estimate(spillover_sheet_desk):
    row = stir_late_rain(spillover_sheet_desk)
    assert row is not None
    late = replace(row, scanner_revision=row.scanner_revision + 1,
                   route_received=spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at + timedelta(minutes=1),
                   values=(row.values[0], row.values[1], 36.0))
    before = estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, row).value
    rebuilt = reconstruct_compartment_scan_history([*spillover_sheet_desk.compartment_scan_intake.records, late], [],
                                                   spillover_sheet_desk.scan_revision_window)
    frozen = next(item for item in rebuilt.active_compartment_scans if item.key == row.key)
    assert frozen == row
    assert estimate_compartment_scan(spillover_sheet_desk.slot_occupancy_model, frozen).value == pytest.approx(before)


def stir_late_rain(spillover_sheet_desk):
    return next((row for row in spillover_sheet_desk.active_compartment_scans.values()
                 if row.values[2] is not None and row.scanner_revision == 1), None)


def test_decision_never_drops_rain_for_a_normal_locker_that_passes_backcheck():
    good = {'count': 7, 'model_loss': 2.0, 'baseline_loss': 10.0}
    worse = {'count': 7, 'model_loss': 14.0, 'baseline_loss': 10.0}
    assert _decide(good, worse, outage=False)[:2] == ('rain', RAIN)
    assert _decide(worse, good, outage=False)[:2] == ('rain_free', RAIN_FREE)


def test_decision_requires_rain_free_to_pass_before_it_replaces_rain():
    failing = {'count': 2, 'model_loss': 1.0, 'baseline_loss': 10.0}
    good = {'count': 7, 'model_loss': 3.0, 'baseline_loss': 10.0}
    # 雨量口径未过回验, 无雨量口径可用: 正常柜改用无雨量。
    assert _decide(failing, good, outage=False)[:2] == ('rain_free', RAIN_FREE)
    # 断报柜且无雨量口径不合格: 转人工, 不选任何口径。
    status, indices, reason = _decide(good, failing, outage=True)
    assert status == 'manual_when_outage' and indices == ()
    assert reason == 'rain_unavailable_no_valid_caliber'


def test_area_without_holdout_evidence_is_manual_under_outage(spillover_sheet_desk):
    decision = assess_area('未知柜区', spillover_sheet_desk.slot_occupancy_model,
                           spillover_sheet_desk.rain_free_model, [], outage=True)
    assert decision.status == 'manual_when_outage' and decision.outage
    assert decision.serialize()['caliber'] == 'manual'


def test_manual_area_holds_without_spending_budget(monkeypatch):
    # 收紧回验门槛, 让断报柜两条口径都"未通过", 观察它是否被转人工且不占额度。
    monkeypatch.setattr(rain_outage, 'RAIN_OUTAGE_HOLDOUT_MIN', 10_000)
    desk = SpilloverSheetDesk(rain_outage_areas={'西区-4'})
    outage = desk.rain_outage_report()['areas']['西区-4']
    assert outage['status'] == 'manual_when_outage'
    plan = desk.spillover_sheet(15)
    row = next(item for item in plan['rows'] if item['key'] == '1707-0612')
    assert row['status'] == 'held' and row['reason'] == 'rain_outage_unverified'
    assert row['rain_outage'] is True
    assert plan['audit']['spent'] <= plan['audit']['capacity']
    assert '1707-0612' not in {item['key'] for item in plan['rows'] if item['status'] == 'scheduled'}
    # 正常柜不受断报转人工影响, 仍按雨量口径保留。
    assert desk.rain_outage_report()['areas']['东区-1']['caliber'] == 'with_rain'


def test_signed_document_keeps_the_caliber_used_at_signing(spillover_sheet_desk, tmp_path):
    from parcelbank.parcel_handoff.export import digest
    from parcelbank.parcel_handoff.service import read_locker_transfer_log, sign_spillover_sheet
    from parcelbank.parcel_handoff.storage import LockerTransferLog

    archive = LockerTransferLog(tmp_path / 'rain.sqlite3')
    plan = spillover_sheet_desk.spillover_sheet(15)
    sign_spillover_sheet(archive, plan, digest(plan), 0, '雨量断报值班员')
    issued = read_locker_transfer_log(archive, 1)['plan']
    stored = {row['key']: row for row in issued['rows']}
    assert stored['1707-0612']['caliber'] == 'rain_free'
    assert stored['1707-0607']['caliber'] == 'with_rain'
    assert all('rain_outage' in row for row in issued['rows'])


def test_report_lists_manual_and_rain_free_areas_without_duplicates(spillover_sheet_desk):
    report = serialize_decisions(spillover_sheet_desk.rain_outage_decisions, spillover_sheet_desk.rain_outage_areas)
    groups = [set(report['rain']), set(report['rain_free']), set(report['manual'])]
    assert sum(len(group) for group in groups) == len(report['areas'])
    assert not (groups[0] & groups[1] or groups[1] & groups[2] or groups[0] & groups[2])


def test_http_exposes_caliber_and_rain_outage_report(spillover_sheet_desk, tmp_path):
    from fastapi.testclient import TestClient
    from parcelbank.api import create_app
    from parcelbank.parcel_handoff.storage import LockerTransferLog

    client = TestClient(create_app(spillover_sheet_desk, LockerTransferLog(tmp_path / 'api.sqlite3')))
    report = client.get('/api/model/rain-outage').json()
    assert report['declared_outage'] == ['西区-4']
    assert '西区-4' not in report['rain']
    detail = client.get('/api/tickets/1707-0612').json()
    assert detail['caliber'] == 'rain_free' and detail['rain_outage'] is True
    assert all(item['signal'] != 'rain_aged_pickup' for item in detail['indicators'])
    assert client.get('/api/tickets/1707-0607').json()['caliber'] == 'with_rain'
    rows = client.get('/api/plan').json()['plan']['rows']
    assert all('caliber' in row and 'rain_outage' in row for row in rows)


def test_csv_export_names_the_caliber_each_ticket_used(spillover_sheet_desk):
    import csv
    import io

    from parcelbank.parcel_handoff.export import export_spillover_sheet_csv

    plan = spillover_sheet_desk.spillover_sheet(15)
    records = list(csv.DictReader(io.StringIO(export_spillover_sheet_csv(plan).lstrip('﻿'))))
    by_key = {record['单据']: record for record in records}
    assert by_key['1707-0612']['估值口径'] == '弃用雨量'
    assert by_key['1707-0612']['雨量断报'] == 'yes'
    assert by_key['1707-0607']['估值口径'] == '用雨量'
    assert by_key['1707-0607']['雨量断报'] == 'no'

