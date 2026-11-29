from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class CompartmentScan:
    key: str
    scanner_revision: int
    locker_bank: str
    pickup_class: str
    first_scan_at: datetime
    route_received: datetime
    swap_closes: datetime
    values: tuple[float | None, ...]
    compartment_units: int
    pickup_rank: int
    customer_hold: bool
    dispatch_approved: bool
    load_period: str

    @property
    def compartment_scan_identity(self) -> tuple[str, int]:
        return self.key, self.scanner_revision


@dataclass(frozen=True, slots=True)
class PickupConfirmation:
    key: str
    scanner_revision: int
    pickup_confirmation_confirmed_at: datetime
    route_received: datetime
    value: float


@dataclass(frozen=True, slots=True)
class CompartmentScanRejection:
    line: int
    key: str
    reason: str


@dataclass(frozen=True, slots=True)
class CompartmentScanIntake:
    records: tuple[CompartmentScan, ...]
    compartment_scan_rejections: tuple[CompartmentScanRejection, ...]
    compartment_scan_retries: int = 0
