from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from .locker_scans.service import load_compartment_scan_packet
from .receipt_cutoffs.contracts import ScanRevisionWindow
from .receipt_cutoffs.service import trace_scan_revision, reconstruct_compartment_scan_history
from .parcel_signals.service import describe_slot_occupancy_inputs, explain_indicators
from .dwell_neighbors.service import fit, estimate_compartment_scan
from .locker_replay.service import replay_spillover_sheet, review_slot_occupancy
from .transfer_cells.contracts import SpilloverSheetCapacity
from .transfer_cells.service import prepare_spillover_sheet, propose_spillover_sheet_line
from .locker_balance.service import compare, districts, spillover_sheet_physical_readout, balance_spillover_sheet
from .parcel_handoff.export import digest
from .settings import AREA_LIMIT, CHANNELS, CHANNEL_LIMITS, DEFAULT_BUDGET, SIGNALS, TARGET_NAME
from .settings import EVALUATION_END, FREEZE, VALIDATION_START, EMBARGO_HOURS, MODEL_LABEL, CAPACITY_LABEL

ROOT = Path(__file__).resolve().parents[2]


class SpilloverSheetDesk:
    def __init__(self, records=ROOT / 'sample_data', scan_revision_window=None):
        self.scan_revision_window = scan_revision_window or ScanRevisionWindow(VALIDATION_START, EVALUATION_END, FREEZE, EMBARGO_HOURS)
        self.compartment_scan_intake, pickup_confirmations, self.pickup_confirmation_rejections = load_compartment_scan_packet(records)
        self.compartment_scan_population = reconstruct_compartment_scan_history(self.compartment_scan_intake.records, pickup_confirmations, self.scan_revision_window)
        self.slot_occupancy_model = fit(self.compartment_scan_population.slot_occupancy_training)
        self.compartment_check_report = replay_spillover_sheet(self.slot_occupancy_model, self.compartment_scan_population.compartment_check_holdout)
        self.active_compartment_scans = {row.key: row for row in self.compartment_scan_population.active_compartment_scans}
        self.slot_occupancys = {key: estimate_compartment_scan(self.slot_occupancy_model, compartment_scan, attribution=True) for key, compartment_scan in self.active_compartment_scans.items()}
        self.forecasts = {key: review_slot_occupancy(self.active_compartment_scans[key], slot_occupancy, self.compartment_check_report)
                          for key, slot_occupancy in self.slot_occupancys.items()}
        self.replay = lru_cache(maxsize=16)(self._replay)

    def _replay(self, budget):
        return compare(self.slot_occupancy_model, self.compartment_check_report, self.compartment_scan_population.compartment_check_holdout, self.spillover_sheet_capacity(budget)).json()

    def spillover_sheet_capacity(self, budget):
        if not isinstance(budget, int) or not 0 <= budget <= 150:
            raise ValueError('budget_out_of_range')
        return SpilloverSheetCapacity(budget, CHANNEL_LIMITS, AREA_LIMIT)

    def spillover_sheet(self, budget=DEFAULT_BUDGET):
        spillover_sheet_capacity = self.spillover_sheet_capacity(budget)
        choices = [propose_spillover_sheet_line(row, self.forecasts[key], self.scan_revision_window.scan_revision_frozen_at) for key, row in self.active_compartment_scans.items()]
        spillover_sheet = prepare_spillover_sheet(choices, spillover_sheet_capacity)
        audit = balance_spillover_sheet(spillover_sheet, spillover_sheet_capacity)
        rows = []
        for item in spillover_sheet.rows:
            key = item.propose_spillover_sheet_line.key
            rows.append({**item.compartment_scan_reference(), **self.forecasts[key].serialize(),
                         'revision': self.active_compartment_scans[key].scanner_revision, 'impact': self.active_compartment_scans[key].pickup_rank,
                         'operational_evidence': spillover_sheet_physical_readout(self.active_compartment_scans[key], self.forecasts[key].chosen, item, self.slot_occupancy_model.compartment_scan_reference)})
        return {'budget': budget, 'freeze': self.scan_revision_window.scan_revision_frozen_at.isoformat(), 'audit': audit,
                'model_validated': self.compartment_check_report.usable, 'rows': rows, 'districts': districts(spillover_sheet)}

    def preview_spillover_sheet(self, budget=DEFAULT_BUDGET):
        spillover_sheet = self.spillover_sheet(budget)
        return {'plan': spillover_sheet, 'document': digest(spillover_sheet), 'backcheck': self.compartment_check_report.serialize(),
                'replay': self.replay(budget), 'dataset': self.compartment_scan_population.counts(),
                'model': MODEL_LABEL, 'capacity_label': CAPACITY_LABEL, 'target': TARGET_NAME, 'channels': CHANNELS}

    def survey(self):
        return {'counts': self.compartment_scan_population.counts(), 'retries': self.compartment_scan_intake.compartment_scan_retries,
                'rejected': [asdict(entry) for entry in self.compartment_scan_intake.compartment_scan_rejections],
                'invalid_receipts': [asdict(entry) for entry in self.pickup_confirmation_rejections]}

    def detail(self, key):
        if key not in self.active_compartment_scans:
            evidence = trace_scan_revision(self.compartment_scan_population, key)
            return {'key': key, 'evidence': evidence} if evidence else None
        row = self.active_compartment_scans[key]
        measurements = {label: value for (_, label, *_), value in zip(SIGNALS, row.values, strict=True)}
        return {'key': key, 'area': row.locker_bank, 'cohort': row.pickup_class, 'due_at': row.swap_closes.isoformat(),
                'evidence': trace_scan_revision(self.compartment_scan_population, key), 'measurements': measurements,
                'indicators': explain_indicators(self.slot_occupancy_model.compartment_scan_reference, row),
                'estimator': self.slot_occupancys[key].display(), 'review': self.forecasts[key].serialize()}

    def spillover_sheet_channel_audit(self):
        from .locker_balance.service import operations_readout
        from .transfer_cells.service import prepare_spillover_sheet, propose_spillover_sheet_line
        choices = [propose_spillover_sheet_line(row, self.forecasts[key], self.scan_revision_window.scan_revision_frozen_at) for key, row in self.active_compartment_scans.items()]
        sheet = prepare_spillover_sheet(choices, self.spillover_sheet_capacity(DEFAULT_BUDGET))
        pickup_confirmation_outcomes = {key: slot_occupancy.value for key, slot_occupancy in self.slot_occupancys.items()}
        return operations_readout(sheet, pickup_confirmation_outcomes)

    def features(self):
        return describe_slot_occupancy_inputs(self.slot_occupancy_model.compartment_scan_reference)

    def slot_occupancy_stability(self, key):
        from .dwell_neighbors.service import slot_occupancy_sensitivity
        compartment_scan = self.active_compartment_scans.get(key)
        return slot_occupancy_sensitivity(self.slot_occupancy_model, compartment_scan) if compartment_scan else None

    def stamps(self, key):
        from .receipt_cutoffs.service import compartment_scan_offered_versions
        return compartment_scan_offered_versions(self.compartment_scan_population, self.compartment_scan_intake.records, key)

    def compartment_check_signal_summary(self):
        from .parcel_signals.service import drift_report
        from .locker_replay.service import compartment_check_register
        return {'population': drift_report(self.compartment_scan_population.slot_occupancy_training, self.active_compartment_scans.values()),
                'cohorts': compartment_check_register(self.active_compartment_scans.values(), self.slot_occupancys, self.compartment_check_report)}

    def alternatives(self, before, after):
        from .transfer_cells.service import scenario
        spillover_sheet_candidates = [propose_spillover_sheet_line(row, self.forecasts[key], self.scan_revision_window.scan_revision_frozen_at) for key, row in self.active_compartment_scans.items()]
        return scenario(spillover_sheet_candidates, self.spillover_sheet_capacity(before), self.spillover_sheet_capacity(after))
