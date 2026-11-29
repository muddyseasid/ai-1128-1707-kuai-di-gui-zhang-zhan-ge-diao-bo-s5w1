from collections import defaultdict
from math import fsum

from .service import estimate_compartment_scan_batch


def group_effect(slot_occupancy_fit, compartment_scans, chosen):
    rows = tuple(compartment_scans)
    if len(rows) < 4:
        raise ValueError('too_few_spot_rows')
    estimates = estimate_compartment_scan_batch(slot_occupancy_fit, (row for row in rows))
    buckets = defaultdict(list)
    for row, estimate in zip(rows, estimates, strict=True):
        buckets[row.pickup_class].append(estimate.value - estimate.slot_occupancy_baseline)
    result = []
    for pickup_class in sorted(buckets):
        values = buckets[pickup_class]
        result.append({'cohort': pickup_class, 'rows': len(values), 'mean_shift': round(fsum(values) / len(values), 5)})
    ordered = {entry['cohort']: entry for entry in result}
    if chosen not in ordered:
        raise ValueError('unknown_spot_group')
    return {'chosen': chosen, 'groups': result, 'completed': ordered[chosen]['rows'] >= 2}
