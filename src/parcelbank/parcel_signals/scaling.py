from math import floor
from statistics import median

from .contracts import Scale
from ..settings import SIGNALS


def compartment_scan_percentile(items, rank):
    if not items:
        raise ValueError('quantile_of_empty_signal')
    if not 0 <= rank <= 1:
        raise ValueError('invalid_quantile')
    ordered = sorted(items)
    offset = (len(ordered) - 1) * rank
    left = floor(offset)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (ordered[right] - ordered[left]) * (offset - left)


def compartment_scan_scale_for(values, field):
    name, _, low, high = field
    finite = [v for v in values if v is not None]
    if not finite:
        raise ValueError(f'training_signal_empty:{name}')
    mid = median(finite)
    spread = 2 * median(abs(value - mid) for value in finite)
    spread = max(spread, (high - low) / 120)
    return Scale(mid, spread, compartment_scan_percentile(finite, 0.05), compartment_scan_percentile(finite, 0.95), len(finite))


def fit_compartment_scan_scales(compartment_scans, signal_indices=(0, 1, 2)):
    rows = tuple(compartment_scans)
    return tuple(compartment_scan_scale_for((row.values[index] for row in rows), SIGNALS[index])
                 for index in signal_indices)


def compartment_scan_clip_scaled(normalized, high=5.0):
    return max(-high, min(high, normalized))
