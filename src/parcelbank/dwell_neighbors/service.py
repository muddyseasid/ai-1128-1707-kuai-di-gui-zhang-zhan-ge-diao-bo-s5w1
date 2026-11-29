from collections import defaultdict
from math import isfinite
from statistics import fmean, median

import numpy as np

from ..parcel_signals.service import encode_compartment_scan, fit_compartment_scan_reference
from ..settings import CLASSIFIER, SIGNALS, TARGET_MAX
from .contracts import SlotOccupancyFit, SlotOccupancy
from .estimator import fit_slot_occupancy_estimator


def historical_reference(pickup_confirmation_outcomes):
    ordered = sorted(pickup_confirmation_outcomes)
    trimmed = len(ordered) // 10
    usable = ordered[trimmed:len(ordered) - trimmed]
    return fmean(usable)


def fit(compartment_scan_history, signal_indices=(0, 1, 2)):
    pairs = tuple(compartment_scan_history)
    if len(pairs) < 24:
        raise ValueError('insufficient_fit_history')
    signal_indices = tuple(signal_indices)
    compartment_scan_reference = fit_compartment_scan_reference((pair.compartment_scan for pair in pairs), signal_indices)
    pickup_confirmation_outcomes = [pair.target for pair in pairs]
    if CLASSIFIER and len(set(pickup_confirmation_outcomes)) < 2:
        raise ValueError('single_class_history')
    if not all(isfinite(value) and 0 <= value <= TARGET_MAX for value in pickup_confirmation_outcomes):
        raise ValueError('outcome_outside_target')
    pooled = historical_reference(pickup_confirmation_outcomes)
    grouped = defaultdict(list)
    for pair in pairs:
        grouped[pair.compartment_scan.pickup_class].append(pair.target)
    baselines = {group: (historical_reference(values) * len(values) + 6 * pooled) / (len(values) + 6)
                 for group, values in grouped.items()}
    matrix = np.asarray([encode_compartment_scan(compartment_scan_reference, pair.compartment_scan).vector for pair in pairs], dtype=float)
    slot_occupancy_model = fit_slot_occupancy_estimator(matrix, np.asarray(pickup_confirmation_outcomes))
    return SlotOccupancyFit(slot_occupancy_model, compartment_scan_reference, pooled, baselines, len(pairs))


def bulk(slot_occupancy_fit, entries):
    array = np.asarray(entries, dtype=float)
    slot_occupancy = slot_occupancy_fit.slot_occupancy_estimator.predict_proba(array)[:, 1] if CLASSIFIER else slot_occupancy_fit.slot_occupancy_estimator.predict(array)
    return np.clip(slot_occupancy, 0, TARGET_MAX).tolist()


def estimate_compartment_scan(slot_occupancy_fit, compartment_scan, attribution=False):
    actual = encode_compartment_scan(slot_occupancy_fit.compartment_scan_reference, compartment_scan)
    variants = [actual.vector]
    if attribution:
        for signal_index, scale in zip(slot_occupancy_fit.compartment_scan_reference.signal_indices,
                                       slot_occupancy_fit.compartment_scan_reference.compartment_scan_scales, strict=True):
            variants.append(encode_compartment_scan(slot_occupancy_fit.compartment_scan_reference, compartment_scan, (signal_index, scale.center)).vector)
    predicted, *counterfactual = bulk(slot_occupancy_fit, variants)
    if not isfinite(predicted):
        raise ValueError('nonfinite_prediction')
    differences = [(SIGNALS[signal_index][1], predicted - result)
                   for signal_index, result in zip(slot_occupancy_fit.compartment_scan_reference.signal_indices, counterfactual)]
    ordered = tuple(sorted(differences, key=lambda item: (-abs(item[1]), item[0])))
    return SlotOccupancy(compartment_scan.key, predicted, slot_occupancy_fit.baseline_for(compartment_scan.pickup_class), actual, ordered)


def estimate_compartment_scan_batch(slot_occupancy_fit, compartment_scans):
    rows = tuple(compartment_scans)
    if not rows:
        return ()
    encodings = [encode_compartment_scan(slot_occupancy_fit.compartment_scan_reference, compartment_scan) for compartment_scan in rows]
    values = bulk(slot_occupancy_fit, [item.vector for item in encodings])
    return tuple(SlotOccupancy(row.key, value, slot_occupancy_fit.baseline_for(row.pickup_class), compartment_scan_vector, ())
                 for row, value, compartment_scan_vector in zip(rows, values, encodings, strict=True))


def slot_occupancy_sensitivity(slot_occupancy_fit, compartment_scan, fractions=(.1, .25)):
    from .sensitivity import signed_perturbations, summarize_perturbation
    base = estimate_compartment_scan(slot_occupancy_fit, compartment_scan).value
    result = []
    for field, compartment_scan_observed, raw_probes, probes in signed_perturbations(compartment_scan, slot_occupancy_fit.compartment_scan_reference, fractions):
        variations = estimate_compartment_scan_batch(slot_occupancy_fit, probes)
        result.append({'signal': field, **summarize_perturbation(base, variations, raw_probes, fractions, compartment_scan_observed)})
    return {'key': compartment_scan.key, 'base': base, 'signals': result}


def spot_effect(slot_occupancy_fit, compartment_scans, chosen):
    from .spotcheck import group_effect
    return group_effect(slot_occupancy_fit, compartment_scans, chosen)


def worst_cases(slot_occupancy_fit, compartment_check_holdout, limit=6):
    if not 1 <= limit <= 20:
        raise ValueError('invalid_failure_limit')
    rows = []
    for pair in compartment_check_holdout:
        result = estimate_compartment_scan(slot_occupancy_fit, pair.compartment_scan)
        error = abs(result.value - pair.target)
        slot_occupancy_baseline = abs(result.slot_occupancy_baseline - pair.target)
        if error > slot_occupancy_baseline:
            rows.append({'key': pair.compartment_scan.key, 'cohort': pair.compartment_scan.pickup_class,
                         'estimate': round(result.value, 3), 'baseline': round(result.slot_occupancy_baseline, 3),
                         'residual': round(result.value - pair.target, 3), 'miss': round(error, 3)})
    return sorted(rows, key=lambda row: (-row['miss'], row['key']))[:limit]
