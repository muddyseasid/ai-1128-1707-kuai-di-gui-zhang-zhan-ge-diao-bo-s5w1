from collections import Counter

from .contracts import CompartmentScanFeatureVector, CompartmentScanFeatureReference
from .scaling import fit_compartment_scan_scales, compartment_scan_clip_scaled
from .indicators import DERIVED_SIGNALS, derived_profile
from ..settings import SIGNALS, COHORTS


def fit_compartment_scan_reference(compartment_scans) -> CompartmentScanFeatureReference:
    rows = tuple(compartment_scans)
    if len(rows) < 12:
        raise ValueError('too_few_training_tickets')
    names = tuple(signal[0] for signal in SIGNALS)
    out = (*names, *(f'missing:{name}' for name in names),
           *(item[0] for item in DERIVED_SIGNALS),
           *(f'cohort:{name}' for name in COHORTS))
    return CompartmentScanFeatureReference(fit_compartment_scan_scales(rows), dict(Counter(r.pickup_class for r in rows)), out)


def describe_slot_occupancy_inputs(compartment_scan_reference: CompartmentScanFeatureReference):
    return {
        'cohort_support': compartment_scan_reference.support,
        'feature_order': compartment_scan_reference.names,
        'training_bounds': {
            name: {'center': stats.center, 'scale': stats.span, 'p05': stats.lower,
                   'p95': stats.upper, 'nonmissing': stats.nonmissing}
            for (name, *_), stats in zip(SIGNALS, compartment_scan_reference.compartment_scan_scales, strict=True)
        },
    }


def encode_compartment_scan(compartment_scan_reference: CompartmentScanFeatureReference, compartment_scan, replacement=None):
    values = list(compartment_scan.values)
    if replacement is not None:
        index, value = replacement
        values[index] = value
    normalized = []
    missing = []
    beyond = []
    compartment_scan_missing_flags = []
    for item, scale, (name, *_) in zip(values, compartment_scan_reference.compartment_scan_scales, SIGNALS, strict=True):
        if item is None:
            missing.append(name)
            normalized.append(0.0)
            compartment_scan_missing_flags.append(1.0)
        else:
            normalized.append(compartment_scan_clip_scaled(scale.position(item)))
            compartment_scan_missing_flags.append(0.0)
            if not scale.covers(item):
                beyond.append(name)
    interactions = [trace['feature'] for trace in derived_profile(compartment_scan_reference.compartment_scan_scales, values)]
    known = compartment_scan.pickup_class in compartment_scan_reference.support
    cohort_encoding = [float(known and compartment_scan.pickup_class == name) for name in COHORTS]
    return CompartmentScanFeatureVector(tuple([*normalized, *compartment_scan_missing_flags, *interactions, *cohort_encoding]), tuple(missing), tuple(beyond), known,
                    compartment_scan_reference.support.get(compartment_scan.pickup_class, 0))


def drift_report(slot_occupancy_training, active_compartment_scans):
    from .drift import population
    return population((pair.compartment_scan for pair in slot_occupancy_training), active_compartment_scans)


def dispersion_report(compartment_scan_population):
    from .dispersion import target_spread
    labels = {pair.compartment_scan.pickup_class for pair in compartment_scan_population.slot_occupancy_training}
    spread = target_spread(compartment_scan_population.slot_occupancy_training)
    return {'support': len(compartment_scan_population.slot_occupancy_training), 'total_groups': len(labels),
            'groups': {name: {'value': value, 'supported': name in labels} for name, value in sorted(spread.items())}}


def explain_indicators(compartment_scan_reference, compartment_scan):
    return derived_profile(compartment_scan_reference.compartment_scan_scales, compartment_scan.values)
