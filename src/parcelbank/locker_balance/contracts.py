from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Readout:
    spillover_sheet_selected: int
    exposed: int
    missed: int
    held_exposure: int
    value: float
    per_group: dict

    def json(self):
        return {'selected': self.spillover_sheet_selected, 'exposed': self.exposed, 'missed': self.missed,
                'held_exposure': self.held_exposure, 'value': self.value, 'cohorts': self.per_group}


@dataclass(frozen=True, slots=True)
class Comparison:
    slot_occupancy_model: Readout
    slot_occupancy_baseline: Readout
    lost: tuple[str, ...]
    gained: tuple[str, ...]

    def json(self):
        return {'model': self.slot_occupancy_model.json(), 'baseline': self.slot_occupancy_baseline.json(), 'lost': self.lost,
                'gained': self.gained, 'delta': round(self.slot_occupancy_model.value - self.slot_occupancy_baseline.value, 4)}
