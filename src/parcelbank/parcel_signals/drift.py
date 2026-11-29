from bisect import bisect_right
from math import log

from .scaling import compartment_scan_percentile
from ..settings import SIGNALS


def compartment_scan_cutpoints(values):
    valid = [item for item in values if item is not None]
    if not valid:
        return ()
    return tuple(sorted({compartment_scan_percentile(valid, mark) for mark in (.1, .25, .5, .75, .9)}))


def compartment_scan_histogram(points, data):
    cells = [0] * (2 + len(points))
    for value in data:
        index = len(cells) - 1 if value is None else bisect_right(points, value)
        cells[index] += 1
    return cells


def compartment_scan_population_distance(compartment_scan_reference, active_compartment_scans):
    if len(compartment_scan_reference) != len(active_compartment_scans) or not compartment_scan_reference:
        raise ValueError('incompatible_distribution_buckets')
    if min(compartment_scan_reference) < 0 or min(active_compartment_scans) < 0:
        raise ValueError('negative_bucket_count')
    if not sum(active_compartment_scans) or not sum(compartment_scan_reference):
        return None
    before = sum(compartment_scan_reference) + .5 * len(compartment_scan_reference)
    after = sum(active_compartment_scans) + .5 * len(active_compartment_scans)
    total = 0.0
    for expected, result in zip(compartment_scan_reference, active_compartment_scans, strict=True):
        old_share, new_share = (expected + .5) / before, (result + .5) / after
        total += (new_share - old_share) * log(new_share / old_share)
    return total


def population(slot_occupancy_training, active_compartment_scans):
    earlier, now = tuple(slot_occupancy_training), tuple(active_compartment_scans)
    result = []
    for column, descriptor in enumerate(SIGNALS):
        before = [item.values[column] for item in earlier]
        after = [item.values[column] for item in now]
        points = compartment_scan_cutpoints(before)
        expected = compartment_scan_histogram(points, before)
        compartment_scan_observed = compartment_scan_histogram(points, after)
        psi = compartment_scan_population_distance(expected, compartment_scan_observed)
        stable = len(earlier) >= 24 and len(now) >= 12
        result.append({'signal': descriptor[0], 'label': descriptor[1], 'breakpoints': points,
                       'reference': expected, 'current': compartment_scan_observed, 'psi': round(psi, 5) if psi is not None else None,
                       'state': 'low_support' if not stable else ('review' if psi is not None and psi >= .25 else 'ok'),
                       'missing_then': expected[-1], 'missing_now': compartment_scan_observed[-1]})
    return result
