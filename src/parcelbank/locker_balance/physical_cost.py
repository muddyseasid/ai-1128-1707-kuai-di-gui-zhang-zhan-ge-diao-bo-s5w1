from ..settings import SIGNALS


def physical_projection(compartment_scan, slot_occupancy, spillover_sheet_channels, centers=(22.0, 27.0, 18.0)):
    compartment_scans = tuple(value if value is not None else fallback for value, fallback in zip(compartment_scan.values, centers, strict=True))
    scan_age, parcel_volume, rain_mm = compartment_scans
    pickup_wait = max(0, slot_occupancy - scan_age)
    rain_adjusted_pickup = pickup_wait * (1 + rain_mm / 36)
    large_slots = spillover_sheet_channels[1]
    return {'unserved_slot_litre_hours': parcel_volume * rain_adjusted_pickup,
            'old_lock_hours': scan_age, 'remaining_pickup_hours': pickup_wait,
            'large_compartment_count': large_slots}


def spillover_sheet_dispatch_evidence(compartment_scan, slot_occupancy, assigned, centers, enabled=True):
    """Return the native proof attached to a decision and its immutable release."""
    substituted = tuple(spec[1] for value, spec in zip(compartment_scan.values, SIGNALS, strict=True) if value is None)
    if not enabled:
        physical = {}
    else:
        physical = physical_projection(compartment_scan, slot_occupancy, assigned, centers)
    return {'name': '换柜可回收格口', 'unit': '升时', 'missing_inputs': substituted,
             'quantities': {metric: round(quantity, 4) for metric, quantity in physical.items()}}
