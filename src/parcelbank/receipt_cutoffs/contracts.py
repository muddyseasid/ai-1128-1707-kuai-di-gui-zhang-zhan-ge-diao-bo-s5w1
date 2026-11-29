from dataclasses import dataclass
from datetime import datetime, timedelta

from ..locker_scans.contracts import CompartmentScan, PickupConfirmation


@dataclass(frozen=True, slots=True)
class ScanRevisionWindow:
    compartment_check_holdout_start: datetime
    compartment_check_holdout_end: datetime
    scan_revision_frozen_at: datetime
    embargo_hours: int

    def __post_init__(self):
        dates = (self.compartment_check_holdout_start, self.compartment_check_holdout_end, self.scan_revision_frozen_at)
        if any(point.utcoffset() is None for point in dates):
            raise ValueError('window_timezone_required')
        if not self.compartment_check_holdout_start < self.compartment_check_holdout_end <= self.scan_revision_frozen_at or self.embargo_hours < 0:
            raise ValueError('window_order')

    @property
    def slot_occupancy_fit_end(self):
        return self.compartment_check_holdout_start - timedelta(hours=self.embargo_hours)


@dataclass(frozen=True, slots=True)
class CompartmentScanEvidence:
    compartment_scan: CompartmentScan
    pickup_confirmation: PickupConfirmation

    @property
    def target(self):
        return self.pickup_confirmation.value


@dataclass(frozen=True, slots=True)
class CompartmentScanWindowedPopulation:
    slot_occupancy_training: tuple[CompartmentScanEvidence, ...]
    compartment_check_holdout: tuple[CompartmentScanEvidence, ...]
    active_compartment_scans: tuple[CompartmentScan, ...]
    excluded: dict[str, int]
    scan_revision_window: ScanRevisionWindow

    def counts(self):
        return {
            'training': len(self.slot_occupancy_training), 'holdout': len(self.compartment_check_holdout),
            'current': len(self.active_compartment_scans), 'excluded': dict(sorted(self.excluded.items())),
        }
