from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SpilloverSheetCapacity:
    total: int
    spillover_sheet_channels: tuple[int, ...]
    area_limit: int

    def __post_init__(self):
        if self.total < 0 or self.area_limit < 1 or any(value < 0 for value in self.spillover_sheet_channels):
            raise ValueError('invalid_capacity')


@dataclass(frozen=True, slots=True)
class SpilloverSheetCandidate:
    key: str
    locker_bank: str
    pickup_class: str
    spillover_sheet_resource_units: tuple[int, ...]
    compartment_units: int
    spillover_sheet_priority: float
    spillover_sheet_hold_reason: str | None
    rule: str
    spillover_sheet_hours_left: float
    pickup_rank: int

    def __post_init__(self):
        if len(self.spillover_sheet_resource_units) != 3 or self.compartment_units < 1 or any(cost < 0 for cost in self.spillover_sheet_resource_units):
            raise ValueError('invalid_work_cost')


@dataclass(frozen=True, slots=True)
class SpilloverSheetLine:
    propose_spillover_sheet_line: SpilloverSheetCandidate
    status: str
    reason: str

    def compartment_scan_reference(self):
        item = self.propose_spillover_sheet_line
        return {
            'key': item.key, 'area': item.locker_bank, 'cohort': item.pickup_class,
            'costs': item.spillover_sheet_resource_units, 'demand': item.compartment_units, 'status': self.status, 'reason': self.reason,
            'priority': round(item.spillover_sheet_priority, 4), 'rule': item.rule, 'remaining_hours': item.spillover_sheet_hours_left,
        }


@dataclass(frozen=True, slots=True)
class SpilloverSheet:
    rows: tuple[SpilloverSheetLine, ...]
    remaining: int
    spillover_sheet_unused_channels: tuple[int, ...]
    spillover_sheet_protected_units: tuple[int, ...]

    def spillover_sheet_selected(self):
        return tuple(row for row in self.rows if row.status == 'scheduled')
