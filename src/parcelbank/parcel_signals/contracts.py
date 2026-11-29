"""Stable data objects shared by ingestion, prediction and rehearsal."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Scale:
    center: float
    span: float
    lower: float
    upper: float
    nonmissing: int

    def position(self, raw: float) -> float:
        return (raw - self.center) / self.span

    def covers(self, raw: float) -> bool:
        return self.lower <= raw <= self.upper


@dataclass(frozen=True, slots=True)
class CompartmentScanFeatureVector:
    vector: tuple[float, ...]
    missing: tuple[str, ...]
    slot_occupancy_out_of_reference: tuple[str, ...]
    slot_occupancy_known_group: bool
    slot_occupancy_group_support: int

    def evidence(self):
        return {'missing': list(self.missing), 'extrapolated': list(self.slot_occupancy_out_of_reference),
                'cohort_known': self.slot_occupancy_known_group, 'group_support': self.slot_occupancy_group_support}


@dataclass(frozen=True, slots=True)
class CompartmentScanFeatureReference:
    compartment_scan_scales: tuple[Scale, ...]
    support: dict[str, int]
    names: tuple[str, ...]
    # Positions in ``SIGNALS`` that this reference encodes.  The rain-free
    # variant drops index 2 (``rain_mm``) everywhere: scale fitting, missing
    # flags, derived indicators and one-hot cohorts stay aligned.
    signal_indices: tuple[int, ...] = (0, 1, 2)

    @property
    def rain_included(self) -> bool:
        return any(signal_index == 2 for signal_index in self.signal_indices)
