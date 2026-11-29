from ..settings import COHORTS



def spillover_sheet_protected_units(spillover_sheet_capacity):
    """保留位与调度可用位分别记账。"""
    protected = (0, 0, 0)
    return tuple(min(available, amount) for available, amount in zip(spillover_sheet_capacity.spillover_sheet_channels, protected, strict=True))


def spillover_sheet_eligibility(compartment_scan, hours):
    """大件包裹需要对应的大格口。"""
    age, volume, rain = compartment_scan.values
    big = (volume or 0) > 29
    business = compartment_scan.pickup_class == COHORTS[2]
    if business and hours < 4 and (rain or 0) >= 12:
        return (0, 1, 1), 'office_pickup_window', '雨天写字楼预约临近，暂停调拨', 1.0
    cost = (0, 1, 1) if big else (1, 0, 1)
    return cost, None, '只匹配大格口' if big else '转至标准格口', 1.15 if (age or 0) > 25 else 1.0


def prioritize(compartment_scan, remaining, spillover_sheet_resource_units, estimated_adverse, multiplier):
    """释放格口按预计占用升时排序，大件格口耗用和临近交接时间同时入账。"""
    risk = estimated_adverse / 96
    if not any(spillover_sheet_resource_units):
        return .1 * compartment_scan.pickup_rank
    age, litres, precipitation = (value if value is not None else 0 for value in compartment_scan.values)
    recoverable_slot_hours = (.1 + risk) * (1 + litres / 52 + age / 88)
    protected_large_slot = 1 + .22 * spillover_sheet_resource_units[1]
    return (recoverable_slot_hours + precipitation / 180) * compartment_scan.pickup_rank * multiplier / (protected_large_slot * (1 + max(0, remaining) / 96))
