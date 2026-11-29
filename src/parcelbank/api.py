import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictInt

from .locker_scans.service import import_compartment_scans
from .parcel_handoff.contracts import PublishError, StalePlan
from .parcel_handoff.export import export_spillover_sheet_csv
from .parcel_handoff.service import compare_locker_transfer_log_entries, active_compartment_scans, summarize_locker_transfer_log, locker_transfer_log_history, sign_spillover_sheet, read_locker_transfer_log
from .parcel_handoff.storage import LockerTransferLog
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import SpilloverSheetDesk


def _versions(spillover_sheet_desk):
    from .receipt_cutoffs.vintages import index_compartment_scans
    return [rows for key, rows in sorted(index_compartment_scans(spillover_sheet_desk.compartment_scan_intake.records).items()) if key in spillover_sheet_desk.active_compartment_scans]
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

class PublishRequest(BaseModel):
    budget: StrictInt = Field(ge=0, le=150)
    expected_version: StrictInt = Field(ge=0)
    document: str = Field(pattern=r'^[0-9a-f]{64}$')
    operator: str = Field(min_length=1, max_length=40)


def create_app(spillover_sheet_desk=None, locker_transfer_log=None):
    spillover_sheet_desk = spillover_sheet_desk if spillover_sheet_desk is not None else SpilloverSheetDesk()
    locker_transfer_log = locker_transfer_log if locker_transfer_log is not None else LockerTransferLog(Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    app = FastAPI(title=TITLE, version='1.0.0', description='样例训练、业务裁决与签发登记')
    static = Path(__file__).resolve().parents[2] / 'frontend'
    app.mount('/assets', StaticFiles(directory=static), name='assets')

    @app.get('/', include_in_schema=False)
    def index():
        return FileResponse(static / 'index.html')


    @app.get('/healthz')
    def health():
        return {'status': 'ok', 'service': TITLE, 'live': len(spillover_sheet_desk.active_compartment_scans), 'version': active_compartment_scans(locker_transfer_log)}

    @app.get('/api/plan')
    def spillover_sheet(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        return {**spillover_sheet_desk.preview_spillover_sheet(budget), 'version': active_compartment_scans(locker_transfer_log)}

    @app.get('/api/inbox')
    def inbox():
        return spillover_sheet_desk.survey()

    @app.post('/api/inbox/check')
    async def check_csv(request: Request):
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > 256 * 1024:
                raise HTTPException(413, '本次校验最多接收 256 KiB 文本')
        try:
            compartment_check_report = import_compartment_scans(content.decode('utf-8-sig'))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {'accepted': len(compartment_check_report.records), 'rejected': compartment_check_report.compartment_scan_rejections, 'retries': compartment_check_report.compartment_scan_retries}

    @app.get('/api/tickets/{key}')
    def detail(key: str):
        item = spillover_sheet_desk.detail(key)
        if item is None:
            raise HTTPException(404, '未找到可见单据')
        return item

    @app.get('/api/tickets/{key}/observations')
    def timestamps(key: str):
        if spillover_sheet_desk.detail(key) is None:
            raise HTTPException(404, '未找到可见单据')
        return {'key': key, 'events': spillover_sheet_desk.stamps(key)}

    @app.get('/api/tickets/{key}/sensitivity')
    def slot_occupancy_sensitivity(key: str):
        item = spillover_sheet_desk.slot_occupancy_stability(key)
        if item is None:
            raise HTTPException(404, '未找到当前单据')
        return item

    @app.get('/api/model/population')
    def population():
        return spillover_sheet_desk.compartment_check_signal_summary()

    @app.get('/api/plan/compare')
    def budget_replay(before: int = Query(DEFAULT_BUDGET, ge=0, le=150), after: int = Query(0, ge=0, le=150)):
        return spillover_sheet_desk.alternatives(before, after)

    @app.get('/api/release-compare')
    def release_replay(before: int = Query(ge=1), after: int = Query(ge=1)):
        changes = compare_locker_transfer_log_entries(locker_transfer_log, before, after)
        if changes is None:
            raise HTTPException(404, '至少一份签发版本不存在')
        return changes

    @app.get('/api/dispatch-history')
    def compartment_scan_dispatch_history(locker_bank: str = Query(min_length=1, max_length=32, alias='area')):
        from .receipt_cutoffs.service import compartment_scan_dispatch_history as history_of_area
        return history_of_area(spillover_sheet_desk.compartment_scan_population, spillover_sheet_desk.compartment_scan_intake.records, locker_bank)

    @app.get('/api/model/dispersion')
    def dispersion():
        from .parcel_signals.service import dispersion_report
        return dispersion_report(spillover_sheet_desk.compartment_scan_population)

    @app.get('/api/model/worst-cases')
    def slot_occupancy_residuals(limit: int = Query(6, ge=1, le=20)):
        from .dwell_neighbors.service import worst_cases
        return {'rows': worst_cases(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout, limit)}

    @app.get('/api/model/release-gate')
    def release_gate_gate():
        from .locker_replay.service import locker_transfer_log_eligibility
        return locker_transfer_log_eligibility(spillover_sheet_desk.compartment_check_report)

    @app.get('/api/plan/unmet')
    def unmet_review():
        from .transfer_cells.service import spillover_sheet_unmet
        from .transfer_cells.service import prepare_spillover_sheet, propose_spillover_sheet_line
        candidates = [propose_spillover_sheet_line(row, spillover_sheet_desk.forecasts[key], spillover_sheet_desk.scan_revision_window.scan_revision_frozen_at) for key, row in spillover_sheet_desk.active_compartment_scans.items()]
        return {'rows': spillover_sheet_unmet(candidates, prepare_spillover_sheet(candidates, spillover_sheet_desk.spillover_sheet_capacity(DEFAULT_BUDGET)))}

    @app.get('/api/budget-curve')
    def curve(maximum: int = Query(30, ge=5, le=80), step: int = Query(5, ge=1, le=15)):
        from .locker_balance.service import spillover_sheet_budget_curve
        return {'rows': spillover_sheet_budget_curve(spillover_sheet_desk.slot_occupancy_model, spillover_sheet_desk.compartment_check_report, spillover_sheet_desk.compartment_scan_population.compartment_check_holdout, maximum, step)}

    @app.get('/api/releases/{version}/summary')
    def release_summary(version: int):
        result = summarize_locker_transfer_log(locker_transfer_log, version)
        if result is None:
            raise HTTPException(404, '未找到签发版本')
        return result

    @app.get('/api/vintages')
    def vintage_overview():
        from .receipt_cutoffs.service import compare_scan_revisions
        found = next((rows for rows in _versions(spillover_sheet_desk) if len(rows) > 1), None)
        if not found:
            raise HTTPException(404, '没有可供比较的修订')
        return compare_scan_revisions(*sorted(found, key=lambda row: row.scanner_revision))

    @app.get('/api/plan/channels')
    def spillover_sheet_channels():
        return spillover_sheet_desk.spillover_sheet_channel_audit()

    @app.get('/api/ledger/rule')
    def ledger_rule():
        from .parcel_handoff.tax_rule import locker_share
        candidates = tuple(spillover_sheet_desk.active_compartment_scans.values())
        scheduled = {item['key'] for item in spillover_sheet_desk.spillover_sheet()['rows'] if item['status'] == 'scheduled'}
        return {'rule': '柜口比例',
                'rows': [{'key': row.key, 'share': locker_share(row, row.key in scheduled)} for row in candidates]}

    @app.get('/api/model/reference')
    def compartment_scan_reference():
        return spillover_sheet_desk.features()

    @app.get('/api/model/backcheck')
    def validation():
        return spillover_sheet_desk.compartment_check_report.serialize()

    @app.get('/api/plan.csv')
    def csv_plan(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        body = export_spillover_sheet_csv(spillover_sheet_desk.spillover_sheet(budget))
        return Response(body, media_type='text/csv; charset=utf-8', headers={
            'Content-Disposition': 'attachment; filename="parcelbank-plan.csv"', 'Cache-Control': 'no-store',
        })

    @app.get('/api/releases')
    def releases(limit: int = Query(30, ge=1, le=100), before: int | None = Query(None, ge=1)):
        return {'version': active_compartment_scans(locker_transfer_log), 'items': locker_transfer_log_history(locker_transfer_log, limit, before)}

    @app.get('/api/releases/{version}')
    def released(version: int):
        data = read_locker_transfer_log(locker_transfer_log, version)
        if data is None:
            raise HTTPException(404, '未找到签发版本')
        return data

    @app.post('/api/releases')
    def issue(request: PublishRequest):
        try:
            return sign_spillover_sheet(locker_transfer_log, spillover_sheet_desk.spillover_sheet(request.budget), request.document, request.expected_version, request.operator)
        except StalePlan as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublishError as exc:
            raise HTTPException(422, str(exc)) from exc

    return app
