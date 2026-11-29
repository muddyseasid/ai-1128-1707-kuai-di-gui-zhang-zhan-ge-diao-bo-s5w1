import json
from datetime import datetime, timezone

from .contracts import PublishError, LockerTransferLogEntry, StalePlan
from .export import canonical, digest
from .storage import LockerTransferLog, version

HEAD = 'version, document, issued_at, operator, budget, item_count'


def active_compartment_scans(locker_transfer_log: LockerTransferLog):
    with locker_transfer_log.connection() as database:
        return version(database)


def locker_transfer_log_history(locker_transfer_log: LockerTransferLog, limit=30, before=None):
    if not 1 <= limit <= 100 or (before is not None and before < 1):
        raise PublishError('invalid_history_window')
    with locker_transfer_log.connection() as database:
        if before is None:
            rows = database.execute(f'SELECT {HEAD} FROM signed_entries ORDER BY version DESC LIMIT ?', (limit,)).fetchall()
        else:
            rows = database.execute(f'SELECT {HEAD} FROM signed_entries WHERE version < ? ORDER BY version DESC LIMIT ?',
                                    (before, limit)).fetchall()
    return [LockerTransferLogEntry(**dict(record)).present() for record in rows]


def read_locker_transfer_log(locker_transfer_log: LockerTransferLog, requested):
    with locker_transfer_log.connection() as database:
        row = database.execute("""SELECT version, signed_entries.document, issued_at, operator,
                                 budget, item_count, signed_documents.body FROM signed_entries
                                 JOIN signed_documents USING (document) WHERE version = ?""", (requested,)).fetchone()
    if row is None:
        return None
    metadata = dict(row)
    document = json.loads(metadata.pop('body'))
    return {'release': LockerTransferLogEntry(**metadata).present(), 'plan': document}


def sign_spillover_sheet(locker_transfer_log: LockerTransferLog, spillover_sheet, claimed_digest, expected_version, operator):
    operator = operator.strip()
    if not operator or len(operator) > 40 or not operator.isprintable():
        raise PublishError('invalid_operator')
    fingerprint = digest(spillover_sheet)
    if claimed_digest != fingerprint:
        raise StalePlan('plan_changed')
    scheduled = sum(row['status'] == 'scheduled' for row in spillover_sheet['rows'])
    if scheduled == 0:
        raise PublishError('nothing_to_publish')
    body = canonical(spillover_sheet)
    with locker_transfer_log.transaction() as database:
        existing = database.execute(f'SELECT {HEAD} FROM signed_entries WHERE document = ?', (fingerprint,)).fetchone()
        if existing:
            return LockerTransferLogEntry(**dict(existing), replay=True).present()
        latest = version(database)
        if latest != expected_version:
            raise StalePlan('register_changed')
        locker_transfer_log_entry = LockerTransferLogEntry(latest + 1, fingerprint, datetime.now(timezone.utc).isoformat(), operator, spillover_sheet['budget'], scheduled)
        database.execute('INSERT INTO signed_documents (document, body) VALUES (?, ?)', (fingerprint, body))
        database.execute(f'INSERT INTO signed_entries ({HEAD}) VALUES (?, ?, ?, ?, ?, ?)',
                         (locker_transfer_log_entry.version, fingerprint, locker_transfer_log_entry.issued_at, operator, spillover_sheet['budget'], scheduled))
    return locker_transfer_log_entry.present()


def compare_locker_transfer_log_entries(locker_transfer_log, left_version, right_version):
    from .export import compare_plans
    left, right = read_locker_transfer_log(locker_transfer_log, left_version), read_locker_transfer_log(locker_transfer_log, right_version)
    if left is None or right is None:
        return None
    return {'from': left['release'], 'to': right['release'], 'changed': compare_plans(left['plan'], right['plan'])}


def summarize_locker_transfer_log(locker_transfer_log, version_number):
    from .export import locker_transfer_log_signed_summary
    data = read_locker_transfer_log(locker_transfer_log, version_number)
    return None if data is None else locker_transfer_log_signed_summary(data['release'], data['plan'])
