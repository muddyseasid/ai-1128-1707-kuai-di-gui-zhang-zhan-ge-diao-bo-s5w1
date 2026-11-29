from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from .locker_scans.service import load_compartment_scan_packet
from .receipt_cutoffs.contracts import ScanRevisionWindow
from .receipt_cutoffs.service import trace_scan_revision, reconstruct_compartment_scan_history
from .parcel_signals.service import describe_slot_occupancy_inputs, explain_indicators
from .dwell_neighbors.service import fit, estimate_compartment_scan
from .locker_replay.service import replay_spillover_sheet, review_slot_occupancy
from .rain_outage.service import assess_population, detect_outage, serialize_decisions, RAIN, RAIN_FREE
from .transfer_cells.contracts import SpilloverSheetCapacity
from .transfer_cells.service import prepare_spillover_sheet, propose_spillover_sheet_line
from .locker_balance.service import compare, districts, spillover_sheet_physical_readout, balance_spillover_sheet
from .parcel_handoff.export import digest
from .settings import AREA_LIMIT, CHANNELS, CHANNEL_LIMITS, DEFAULT_BUDGET, SIGNALS, TARGET_NAME
from .settings import EVALUATION_END, FREEZE, VALIDATION_START, EMBARGO_HOURS, MODEL_LABEL, CAPACITY_LABEL

ROOT = Path(__file__).resolve().parents[2]


class SpilloverSheetDesk:
    def __init__(self, records=ROOT / 'sample_data', scan_revision_window=None, rain_outage_areas=None):
        self.scan_revision_window = scan_revision_window or ScanRevisionWindow(VALIDATION_START, EVALUATION_END, FREEZE, EMBARGO_HOURS)
        self.compartment_scan_intake, pickup_confirmations, self.pickup_confirmation_rejections = load_compartment_scan_packet(records)
        self.compartment_scan_population = reconstruct_compartment_scan_history(self.compartment_scan_intake.records, pickup_confirmations, self.scan_revision_window)
        self.slot_occupancy_model = fit(self.compartment_scan_population.slot_occupancy_training, RAIN)
        self.compartment_check_report = replay_spillover_sheet(self.slot_occupancy_model, self.compartment_scan_population.compartment_check_holdout)
        self.active_compartment_scans = {row.key: row for row in self.compartment_scan_population.active_compartment_scans}
        # 雨量断报：同训练窗、同特征定义的无雨量口径, 用于断报柜的估值与逐柜回验。
        self.rain_free_model = fit(self.compartment_scan_population.slot_occupancy_training, RAIN_FREE)
        declared_outage = frozenset(rain_outage_areas) if rain_outage_areas is not None else detect_outage(self.active_compartment_scans.values())
        self.rain_outage_areas = declared_outage
        self.rain_outage_decisions = assess_population(self.compartment_scan_population.slot_occupancy_training,
                                                       self.compartment_scan_population.compartment_check_holdout,
                                                       self.slot_occupancy_model, self.rain_free_model, declared_outage)
        self.compartment_check_rain_free_report = replay_spillover_sheet(self.rain_free_model, self.compartment_scan_population.compartment_check_holdout)
        self.slot_occupancys = {}
        self.forecasts = {}
        for key, compartment_scan in self.active_compartment_scans.items():
            model, report = self._caliber_for(compartment_scan)
            slot_occupancy = estimate_compartment_scan(model, compartment_scan, attribution=True)
            manual_reason = self._manual_reason(compartment_scan)
            self.slot_occupancys[key] = slot_occupancy
            self.forecasts[key] = review_slot_occupancy(compartment_scan, slot_occupancy, report, force_manual_reason=manual_reason)
        self.replay = lru_cache(maxsize=16)(self._replay)

    def _caliber_for(self, compartment_scan):
        decision = self.rain_outage_decisions.get(compartment_scan.locker_bank)
        # 无雨量口径与转人工柜都以同一套无雨量特征估值, 不把缺失雨量交给雨量模型。
        if decision is not None and decision.status in ('rain_free', 'manual_when_outage'):
            return self.rain_free_model, self.compartment_check_rain_free_report
        return self.slot_occupancy_model, self.compartment_check_report

    def _manual_reason(self, compartment_scan):
        decision = self.rain_outage_decisions.get(compartment_scan.locker_bank)
        if decision is not None and decision.status == 'manual_when_outage' and decision.outage:
            return 'rain_outage_unverified'
        return None

    def rain_outage_report(self):
        return serialize_decisions(self.rain_outage_decisions, self.rain_outage_areas)

    def _replay(self, budget):
        return compare(self.slot_occupancy_model, self.compartment_check_report, self.compartment_scan_population.compartment_check_holdout, self.spillover_sheet_capacity(budget)).json()

    def spillover_sheet_capacity(self, budget):
        if not isinstance(budget, int) or not 0 <= budget <= 150:
            raise ValueError('budget_out_of_range')
        return SpilloverSheetCapacity(budget, CHANNEL_LIMITS, AREA_LIMIT)

    def spillover_sheet_candidates(self):
        return [propose_spillover_sheet_line(row, self.forecasts[key], self.scan_revision_window.scan_revision_frozen_at,
                                             manual_reason=self._manual_reason(row))
                for key, row in self.active_compartment_scans.items()]

    def spillover_sheet(self, budget=DEFAULT_BUDGET):
        spillover_sheet_capacity = self.spillover_sheet_capacity(budget)
        choices = self.spillover_sheet_candidates()
        spillover_sheet = prepare_spillover_sheet(choices, spillover_sheet_capacity)
        audit = balance_spillover_sheet(spillover_sheet, spillover_sheet_capacity)
        rows = []
        for item in spillover_sheet.rows:
            key = item.propose_spillover_sheet_line.key
            rows.append({**item.compartment_scan_reference(), **self.forecasts[key].serialize(),
                         'revision': self.active_compartment_scans[key].scanner_revision, 'impact': self.active_compartment_scans[key].pickup_rank,
                         'caliber': self._caliber_name(key), 'rain_outage': self._outage_state(self.active_compartment_scans[key]),
                         # 物理证据按原始读数折算, 与估值口径无关; 用全信号参考值补缺。
                         'operational_evidence': spillover_sheet_physical_readout(self.active_compartment_scans[key], self.forecasts[key].chosen, item, self.slot_occupancy_model.compartment_scan_reference)})
        return {'budget': budget, 'freeze': self.scan_revision_window.scan_revision_frozen_at.isoformat(), 'audit': audit,
                'model_validated': self.compartment_check_report.usable, 'rows': rows, 'districts': districts(spillover_sheet)}

    def _caliber_name(self, key):
        decision = self.rain_outage_decisions.get(self.active_compartment_scans[key].locker_bank)
        return decision.caliber if decision is not None else 'with_rain'

    def _outage_state(self, compartment_scan):
        decision = self.rain_outage_decisions.get(compartment_scan.locker_bank)
        return bool(decision is not None and decision.outage)

    def preview_spillover_sheet(self, budget=DEFAULT_BUDGET):
        spillover_sheet = self.spillover_sheet(budget)
        return {'plan': spillover_sheet, 'document': digest(spillover_sheet), 'backcheck': self.compartment_check_report.serialize(),
                'replay': self.replay(budget), 'dataset': self.compartment_scan_population.counts(),
                'model': MODEL_LABEL, 'capacity_label': CAPACITY_LABEL, 'target': TARGET_NAME, 'channels': CHANNELS,
                'rain_outage': self.rain_outage_report()}

    def survey(self):
        return {'counts': self.compartment_scan_population.counts(), 'retries': self.compartment_scan_intake.compartment_scan_retries,
                'rejected': [asdict(entry) for entry in self.compartment_scan_intake.compartment_scan_rejections],
                'invalid_receipts': [asdict(entry) for entry in self.pickup_confirmation_rejections]}

    def detail(self, key):
        if key not in self.active_compartment_scans:
            evidence = trace_scan_revision(self.compartment_scan_population, key)
            return {'key': key, 'evidence': evidence} if evidence else None
        row = self.active_compartment_scans[key]
        model, _ = self._caliber_for(row)
        measurements = {label: value for (_, label, *_), value in zip(SIGNALS, row.values, strict=True)}
        return {'key': key, 'area': row.locker_bank, 'cohort': row.pickup_class, 'due_at': row.swap_closes.isoformat(),
                'evidence': trace_scan_revision(self.compartment_scan_population, key), 'measurements': measurements,
                'caliber': self._caliber_name(key), 'rain_outage': self._outage_state(row),
                'indicators': explain_indicators(model.compartment_scan_reference, row),
                'estimator': self.slot_occupancys[key].display(), 'review': self.forecasts[key].serialize()}

    def spillover_sheet_channel_audit(self):
        from .locker_balance.service import operations_readout
        choices = self.spillover_sheet_candidates()
        sheet = prepare_spillover_sheet(choices, self.spillover_sheet_capacity(DEFAULT_BUDGET))
        pickup_confirmation_outcomes = {key: slot_occupancy.value for key, slot_occupancy in self.slot_occupancys.items()}
        return operations_readout(sheet, pickup_confirmation_outcomes)

    def features(self):
        return describe_slot_occupancy_inputs(self.slot_occupancy_model.compartment_scan_reference)

    def slot_occupancy_stability(self, key):
        from .dwell_neighbors.service import slot_occupancy_sensitivity
        compartment_scan = self.active_compartment_scans.get(key)
        if compartment_scan is None:
            return None
        model, _ = self._caliber_for(compartment_scan)
        return slot_occupancy_sensitivity(model, compartment_scan)

    def stamps(self, key):
        from .receipt_cutoffs.service import compartment_scan_offered_versions
        return compartment_scan_offered_versions(self.compartment_scan_population, self.compartment_scan_intake.records, key)

    def compartment_check_signal_summary(self):
        from .parcel_signals.service import drift_report
        from .locker_replay.service import compartment_check_register
        return {'population': drift_report(self.compartment_scan_population.slot_occupancy_training, self.active_compartment_scans.values()),
                'cohorts': compartment_check_register(self.active_compartment_scans.values(), self.slot_occupancys, self.compartment_check_report),
                'rain_outage': self.rain_outage_report()}

    def alternatives(self, before, after):
        from .transfer_cells.service import scenario
        return scenario(self.spillover_sheet_candidates(), self.spillover_sheet_capacity(before), self.spillover_sheet_capacity(after))
