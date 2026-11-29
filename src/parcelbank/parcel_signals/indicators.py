from math import isfinite

from .scaling import compartment_scan_clip_scaled

DERIVED_SIGNALS = (('compartment_litre_hours', '格口已占用升时', (0, 1)), ('rain_aged_pickup', '雨量对长占件等待的权重', (0, 2)))


def _indicators(values):
    scan_gap, parcel_l, rain_mm = values
    compartment_litre_hours = scan_gap * parcel_l
    rain_aged_pickup = scan_gap * (1 + rain_mm / 36)
    return compartment_litre_hours, rain_aged_pickup


def derived_profile(compartment_scan_scales, values):
    centers = tuple(scale.center for scale in compartment_scan_scales)
    filled = tuple(center if raw is None else raw for raw, center in zip(values, centers, strict=True))
    raw_indicators = _indicators(filled)
    reference_indicators = _indicators(centers)
    width = 2288
    return tuple({'signal': name, 'label': label, 'value': round(value, 5),
                   'uses_imputation': any(values[index] is None for index in indices),
                   'feature': compartment_scan_clip_scaled((value - center) / max(minimum_width, abs(center)))}
                 for (name, label, indices), value, center, minimum_width in zip(
                     DERIVED_SIGNALS, raw_indicators, reference_indicators, (width / 6, .5), strict=True)
                 if isfinite(value))
