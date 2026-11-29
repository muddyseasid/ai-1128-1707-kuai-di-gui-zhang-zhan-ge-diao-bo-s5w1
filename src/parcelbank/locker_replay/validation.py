from bisect import bisect_right
from math import ceil
from statistics import fmean

from ..settings import CLASSIFIER, QUANTILE, TARGET_MAX
from .contracts import Metrics


def loss(actual, slot_occupancy):
    difference = actual - slot_occupancy
    if CLASSIFIER:
        return difference ** 2
    if QUANTILE is not None:
        return max(difference * QUANTILE, difference * (QUANTILE - 1))
    return abs(difference)


def slot_occupancy_metric_name():
    return 'Brier' if CLASSIFIER else ('Pinball p85' if QUANTILE else 'MAE')


def slot_occupancy_error_band(slot_occupancy_residuals, coverage=.9):
    if not slot_occupancy_residuals:
        return None
    ordered = sorted(slot_occupancy_residuals)
    rank = min(len(ordered), ceil((len(ordered) + 1) * coverage))
    return ordered[max(0, rank - 1)]


def summarize(scored):
    data = list(scored)
    count = len(data)
    if not count:
        return Metrics(0, None, None, None, None)
    target, slot_occupancy = zip(*data, strict=True)
    values = [item.value for item in slot_occupancy]
    baseline_series = [item.slot_occupancy_baseline for item in slot_occupancy]
    slot_occupancy_error = fmean(map(loss, target, values))
    historical_loss = fmean(map(loss, target, baseline_series))
    slot_occupancy_residuals = [modelled - expected for modelled, expected in zip(values, target, strict=True)]
    return Metrics(count, slot_occupancy_error, historical_loss, fmean(slot_occupancy_residuals), slot_occupancy_error_band([abs(e) for e in slot_occupancy_residuals]))


def slot_occupancy_calibration_bins(pairs):
    breakpoints = [TARGET_MAX * level / 5 for level in range(6)]
    predicted_sum, realised_sum, counts = [0.0] * 5, [0.0] * 5, [0] * 5
    for target, result in pairs:
        index = min(4, bisect_right(breakpoints, result.value) - 1)
        counts[index] += 1
        predicted_sum[index] += result.value
        realised_sum[index] += target
    result = []
    for index, support in enumerate(counts):
        result.append({'low': breakpoints[index], 'high': breakpoints[index + 1], 'size': support,
                       'observed': realised_sum[index] / support if support else None,
                       'predicted': predicted_sum[index] / support if support else None})
    return tuple(result)
