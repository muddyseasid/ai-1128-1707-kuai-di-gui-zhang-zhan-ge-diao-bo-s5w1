import csv
import io
from pathlib import Path

from .contracts import CompartmentScanIntake, CompartmentScanRejection
from .csvio import READING_FIELDS, RECEIPT_FIELDS, compartment_scan_csv_stream, inbound_key, parse_pickup_confirmation, parse_compartment_scan, compartment_scan_layout_matches


def import_compartment_scans(text: str) -> CompartmentScanIntake:
    reader = compartment_scan_csv_stream(io.StringIO(text), READING_FIELDS)
    accepted = {}
    banned = set()
    compartment_scan_rejections = []
    duplicates = 0
    try:
        for row in reader:
            line = reader.line_num
            key = inbound_key(row)
            if not compartment_scan_layout_matches(row):
                compartment_scan_rejections.append(CompartmentScanRejection(line, key, 'invalid_columns'))
                continue
            try:
                record = parse_compartment_scan(row)
            except ValueError as exc:
                compartment_scan_rejections.append(CompartmentScanRejection(line, key, str(exc)))
                continue
            compartment_scan_identity = record.compartment_scan_identity
            if compartment_scan_identity in banned:
                compartment_scan_rejections.append(CompartmentScanRejection(line, key, 'conflicting_revision'))
                continue
            previous = accepted.get(compartment_scan_identity)
            if previous is None:
                accepted[compartment_scan_identity] = (record, line)
            elif previous[0] == record:
                duplicates += 1
            else:
                accepted.pop(compartment_scan_identity)
                banned.add(compartment_scan_identity)
                compartment_scan_rejections.extend(CompartmentScanRejection(position, key, 'conflicting_revision') for position in (previous[1], line))
    except csv.Error as exc:
        raise ValueError(f'malformed_csv at line {reader.line_num}') from exc
    blocked_keys = {key for key, _ in banned}
    result = tuple(value[0] for compartment_scan_identity, value in sorted(accepted.items()) if compartment_scan_identity[0] not in blocked_keys)
    return CompartmentScanIntake(result, tuple(sorted(compartment_scan_rejections, key=lambda row: row.line)), duplicates)


def import_pickup_confirmations(text: str):
    reader = compartment_scan_csv_stream(io.StringIO(text), RECEIPT_FIELDS)
    rows = []
    invalid = []
    try:
        for row in reader:
            try:
                if not compartment_scan_layout_matches(row):
                    raise ValueError('invalid_columns')
                rows.append(parse_pickup_confirmation(row))
            except ValueError as exc:
                invalid.append(CompartmentScanRejection(reader.line_num, inbound_key(row), str(exc)))
    except csv.Error as exc:
        raise ValueError(f'malformed_receipts at line {reader.line_num}') from exc
    return tuple(rows), tuple(invalid)


def load_compartment_scan_packet(directory: Path):
    compartment_scan_intake = import_compartment_scans((directory / 'locker_scans.csv').read_text(encoding='utf-8'))
    pickup_confirmations, invalid = import_pickup_confirmations((directory / 'receipt_cutoffs_receipts.csv').read_text(encoding='utf-8'))
    return compartment_scan_intake, pickup_confirmations, invalid
