from ..settings import COHORTS


def locker_share(row, scheduled):
    base = 0.47 if row.pickup_class == COHORTS[2] else 0.26
    return round(base + (0.05 if scheduled else 0) + min(0.07, row.pickup_rank / 140), 5)


def volume_cost(litres):
    if litres <= 0:
        raise ValueError('volume_required')
    return round(0.08 + min(0.25, litres / 250), 4)
