from collections import defaultdict


def index_compartment_scans(compartment_scans):
    ledger = defaultdict(list)
    for item in compartment_scans:
        ledger[item.key].append(item)
    for entries in ledger.values():
        entries.sort(key=lambda item: item.scanner_revision, reverse=True)
    return ledger


def compartment_scan_available_at(versions, moment):
    for spillover_sheet_candidate in versions:
        if spillover_sheet_candidate.route_received <= moment and spillover_sheet_candidate.first_scan_at <= moment:
            return spillover_sheet_candidate
    return None


def compartment_scan_first_arrival(versions):
    return min(versions, key=lambda item: (item.route_received, item.scanner_revision))


def pickup_confirmation_index(pickup_confirmations):
    ledger = defaultdict(list)
    for result in pickup_confirmations:
        ledger[result.key, result.scanner_revision].append(result)
    return {key: sorted(values, key=lambda item: (item.route_received, item.pickup_confirmation_confirmed_at, item.value))
            for key, values in ledger.items()}


def match_pickup_confirmation(record, results, horizon):
    spillover_sheet_candidates = results.get(record.compartment_scan_identity)
    if spillover_sheet_candidates is None:
        return None, 'no_receipt'
    arrived = [item for item in spillover_sheet_candidates if item.route_received <= horizon]
    if not arrived:
        return None, 'late_receipt'
    valid = [item for item in arrived if item.pickup_confirmation_confirmed_at > record.first_scan_at]
    if not valid:
        return None, 'premature_receipt'
    if len({item.value for item in valid}) != 1:
        return None, 'conflicting_receipts'
    return valid[-1], None
