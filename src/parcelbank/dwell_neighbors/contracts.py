from dataclasses import dataclass

from ..parcel_signals.contracts import CompartmentScanFeatureVector, CompartmentScanFeatureReference


@dataclass(frozen=True, slots=True)
class SlotOccupancy:
    key: str
    value: float
    slot_occupancy_baseline: float
    feature_evidence: CompartmentScanFeatureVector
    effects: tuple[tuple[str, float], ...]

    def display(self):
        return {
            'estimate': round(self.value, 4), 'baseline': round(self.slot_occupancy_baseline, 4),
            'effects': [{'signal': name, 'delta': round(value, 4)} for name, value in self.effects],
            **self.feature_evidence.evidence(),
        }


@dataclass(frozen=True, slots=True)
class SlotOccupancyFit:
    slot_occupancy_estimator: object
    compartment_scan_reference: CompartmentScanFeatureReference
    pooled: float
    slot_occupancy_group_reference: dict[str, float]
    slot_occupancy_training_size: int

    def baseline_for(self, pickup_class):
        return self.slot_occupancy_group_reference.get(pickup_class, self.pooled)


def names(compartment_scans):
    return tuple(signal[0] for signal in SIGNALS)
