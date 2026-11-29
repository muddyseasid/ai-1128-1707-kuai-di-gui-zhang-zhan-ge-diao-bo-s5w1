from dataclasses import replace
from math import isfinite

from ..settings import SIGNALS, TARGET_MAX


def signed_perturbations(compartment_scan, compartment_scan_reference, fractions):
    for fraction in fractions:
        if not isfinite(fraction) or not 0 < fraction <= .5:
            raise ValueError('invalid_perturbation_fraction')
    for position, scale in zip(compartment_scan_reference.signal_indices,
                               compartment_scan_reference.compartment_scan_scales, strict=True):
        signal, label, low, high = SIGNALS[position]
        raw = compartment_scan.values[position]
        if raw is None:
            yield label, None, (), ()
            continue
        probes = []
        values = []
        for fraction in fractions:
            for direction in (-1, 1):
                moved = max(low, min(high, raw + direction * fraction * scale.span))
                compartment_scan_observed = list(compartment_scan.values)
                compartment_scan_observed[position] = moved
                probes.append(replace(compartment_scan, values=tuple(compartment_scan_observed)))
                values.append(moved)
        yield label, raw, tuple(values), tuple(probes)


def summarize_perturbation(base, estimates, support, fractions, start):
    if not estimates:
        return {'observed': None, 'samples': [], 'swing': None, 'at_trained_support': False}
    entries = []
    for index, estimate_compartment_scan in enumerate(estimates):
        result = estimate_compartment_scan.value
        if not isfinite(result) or not 0 <= result <= TARGET_MAX:
            raise ValueError('bad_sensitivity_prediction')
        entries.append({'value': round(support[index], 5), 'forecast': round(result, 5),
                        'shift': round(result - base, 5), 'fraction': fractions[index // 2],
                        'direction': 'lower' if index % 2 == 0 else 'upper'})
    compartment_scan_observed = min(estimates, key=lambda item: item.value), max(estimates, key=lambda item: item.value)
    return {'observed': start, 'samples': entries,
            'swing': round(compartment_scan_observed[1].value - compartment_scan_observed[0].value, 5),
            'at_trained_support': all(not estimate.feature_evidence.slot_occupancy_out_of_reference for estimate in estimates)}
