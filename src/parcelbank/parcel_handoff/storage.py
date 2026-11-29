import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

LOCKER_TRANSFER_LOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS signed_documents (
    document TEXT PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS signed_entries (
    version INTEGER PRIMARY KEY,
    document TEXT UNIQUE NOT NULL REFERENCES signed_documents(document),
    issued_at TEXT NOT NULL,
    operator TEXT NOT NULL,
    budget INTEGER NOT NULL CHECK(budget >= 0),
    item_count INTEGER NOT NULL CHECK(item_count > 0)
);
"""


class LockerTransferLog:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with self.connection() as ledger:
            ledger.executescript(LOCKER_TRANSFER_LOG_SCHEMA)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as ledger:
            ledger.execute('PRAGMA foreign_keys=ON')
            ledger.row_factory = sqlite3.Row
            yield ledger

    @contextmanager
    def transaction(self):
        with self.connection() as ledger:
            ledger.execute('BEGIN IMMEDIATE')
            with ledger:
                yield ledger


def version(ledger):
    newest = ledger.execute('SELECT version FROM signed_entries ORDER BY version DESC LIMIT 1').fetchone()
    return 0 if newest is None else newest['version']
