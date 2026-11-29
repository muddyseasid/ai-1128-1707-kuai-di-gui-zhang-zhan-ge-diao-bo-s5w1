from math import isfinite

from .scaling import compartment_scan_clip_scaled

DERIVED_SIGNALS = (('compartment_litre_hours', '格口已占用升时', (0, 1)), ('rain_aged_pickup', '雨量对长占件等待的权重', (0, 2)))
_WIDTH = 2288
_MINIMUMS = {'compartment_litre_hours': _WIDTH / 6, 'rain_aged_pickup': .5}


def _indicators(values):
    scan_gap, parcel_l, rain_mm = values
    compartment_litre_hours = scan_gap * parcel_l
    rain_aged_pickup = scan_gap * (1 + rain_mm / 36)
    return compartment_litre_hours, rain_aged_pickup


def derived_signals(signal_indices=(0, 1, 2)):
    """Derived features are only emitted when every source signal is encoded.

    The rain-free reference drops ``rain_mm`` entirely, so the rain-weighted
    indicator would otherwise be fabricated from an imputed constant; it is
    omitted instead so the two calibers never share an inconsistent feature.
    """
    available = set(signal_indices)
    return tuple(spec for spec in DERIVED_SIGNALS if available.issuperset(spec[2]))


def _filled(values, scales, signal_indices):
    """Return readings with absent reference positions neutralised to 0.0."""
    present = {signal_index: scale for signal_index, scale in zip(signal_indices, scales, strict=True)}
    default = (0.0,) * len(values)
    return tuple((scale.center if raw is None else raw) if (scale := present.get(index)) is not None else default[index]
                 for index, raw in enumerate(values))


def derived_profile(compartment_scan_scales, values, signal_indices=(0, 1, 2)):
    scales = tuple(compartment_scan_scales)
    filled = _filled(values, scales, signal_indices)
    baselines = _filled((None,) * len(values), scales, signal_indices)
    indicators = dict(zip(DERIVED_SIGNALS, _indicators(filled), strict=True))
    reference = dict(zip(DERIVED_SIGNALS, _indicators(baselines), strict=True))
    return tuple({'signal': name, 'label': label, 'value': round(indicators[spec], 5),
                  'uses_imputation': any(values[index] is None for index in indices),
                  'feature': compartment_scan_clip_scaled((indicators[spec] - reference[spec])
                                                          / max(_MINIMUMS[name], abs(reference[spec])))}
                 for spec in derived_signals(signal_indices)
                 for (name, label, indices) in (spec,)
                 if isfinite(indicators[spec]))
