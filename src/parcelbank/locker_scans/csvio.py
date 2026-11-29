import csv
from datetime import datetime, timezone
from math import isfinite
from unicodedata import normalize

from .contracts import CompartmentScan, PickupConfirmation
from ..settings import SIGNALS, COHORTS, CLASSIFIER

FIELDS = tuple(field[0] for field in SIGNALS)
BASE_FIELDS = (
    'key', 'revision', 'area', 'cohort', 'observed_at', 'received_at', 'due_at',
    'demand', 'impact', 'locked', 'clearance', 'phase',
)
READING_FIELDS = (*BASE_FIELDS, *FIELDS)
RECEIPT_FIELDS = ('key', 'revision', 'confirmed_at', 'received_at', 'value')


NATIVE_READING_COLUMNS = ('parcel_scan', 'scanner_revision', 'locker_bank', 'pickup_class', 'first_scan_at', 'route_received', 'swap_closes', 'compartment_units', 'pickup_rank', 'customer_hold', 'dispatch_approved', 'load_period') + FIELDS
NATIVE_RECEIPT_COLUMNS = ('parcel_scan', 'scanner_revision', 'collected_at', 'pickup_received', 'dwell_hours')


def instant(text: str) -> datetime:
    value = datetime.fromisoformat(text.strip())
    if value.utcoffset() is None:
        raise ValueError('timezone_required')
    return value.astimezone(timezone.utc)


def unsigned(text: str, low: int, high: int, label: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise ValueError(label) from exc
    if not low <= value <= high:
        raise ValueError(label)
    return value


def flag(token: str) -> bool:
    value = token.strip().lower()
    if value not in {'yes', 'no'}:
        raise ValueError('invalid_flag')
    return value == 'yes'


def number(raw: str) -> float:
    value = float(normalize('NFKC', raw.strip()))
    if not isfinite(value):
        raise ValueError('nonfinite_measurement')
    return value


def _reading_cells(row):
    mapped = {}
    for input_name, native_name in zip(READING_FIELDS, NATIVE_READING_COLUMNS, strict=True):
        mapped[native_name] = row[input_name]
    return mapped


def _result_cells(row):
    return {
        'parcel_scan': row['key'],
        'scanner_revision': row['revision'],
        'collected_at': row['confirmed_at'],
        'pickup_received': row['received_at'],
        'dwell_hours': row['value'],
    }


def _signal(token, label, low, high):
    text = token.strip()
    if text in ('', 'NA', 'NULL'):
        return None
    measured = number(text)
    if low <= measured <= high:
        return measured
    raise ValueError(f'outside_range:{label}')


def parse_compartment_scan(row: dict[str, str]) -> CompartmentScan:
    cells = row if 'parcel_scan' in row else _reading_cells(row)
    key, locker_bank = cells['parcel_scan'].strip(), cells['locker_bank'].strip()
    if not key or not locker_bank or len(key) > 48 or any(c in key for c in '\r\n\t'):
        raise ValueError('invalid_ticket_key')
    load_period = cells['load_period']
    if load_period not in {'history', 'current'}:
        raise ValueError('invalid_phase')
    compartment_scan_observed, compartment_scan_received, due = (instant(cells[name]) for name in ('first_scan_at', 'route_received', 'swap_closes'))
    if compartment_scan_received < compartment_scan_observed or due <= compartment_scan_observed:
        raise ValueError('invalid_date_order')
    scan_gap = _signal(row['scan_gap'], 'scan_gap', 0.0, 44.0)
    parcel_l = _signal(row['parcel_l'], 'parcel_l', 2.0, 52.0)
    rain_mm = _signal(row['rain_mm'], 'rain_mm', 0.0, 36.0)
    pickup_class = cells['pickup_class'].strip()
    if not pickup_class:
        raise ValueError('missing_cohort')
    if load_period == 'history' and pickup_class not in COHORTS:
        raise ValueError('unknown_training_cohort')
    return CompartmentScan(
        key=key, scanner_revision=unsigned(cells['scanner_revision'], 1, 999, 'invalid_revision'),
        locker_bank=locker_bank, pickup_class=pickup_class, first_scan_at=compartment_scan_observed, route_received=compartment_scan_received, swap_closes=due,
        values=(scan_gap, parcel_l, rain_mm), compartment_units=unsigned(cells['compartment_units'], 1, 24, 'invalid_demand'),
        pickup_rank=unsigned(cells['pickup_rank'], 1, 9, 'invalid_impact'), customer_hold=flag(cells['customer_hold']),
        dispatch_approved=flag(cells['dispatch_approved']), load_period=load_period,
    )


def parse_pickup_confirmation(row: dict[str, str]) -> PickupConfirmation:
    cells = row if 'parcel_scan' in row else _result_cells(row)
    key = cells['parcel_scan'].strip()
    confirmed, compartment_scan_received = (instant(cells[field]) for field in ('collected_at', 'pickup_received'))
    value = number(cells['dwell_hours'])
    if not key or compartment_scan_received < confirmed or value < 0 or (CLASSIFIER and value not in (0, 1)):
        raise ValueError('invalid_receipt')
    return PickupConfirmation(key, unsigned(cells['scanner_revision'], 1, 999, 'invalid_revision'), confirmed, compartment_scan_received, value)


def compartment_scan_csv_stream(lines, compartment_scan_columns):
    reader = csv.DictReader(lines, strict=True)
    if not reader.fieldnames:
        raise ValueError('empty_file')
    reader.fieldnames[0] = reader.fieldnames[0].lstrip('\ufeff')
    fields = reader.fieldnames
    if len(fields) != len(set(fields)):
        raise ValueError('invalid_header')
    native = NATIVE_READING_COLUMNS if compartment_scan_columns == READING_FIELDS else NATIVE_RECEIPT_COLUMNS
    if set(fields) not in (set(native), set(compartment_scan_columns)):
        raise ValueError('invalid_header')
    return reader


def compartment_scan_layout_matches(row):
    return None not in row and all(value is not None for value in row.values())


def inbound_key(row):
    return row.get('parcel_scan') or row.get('key') or ''
