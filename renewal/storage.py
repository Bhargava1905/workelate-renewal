"""Load a participant folder into an isolated, read-only evaluation snapshot."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from itertools import chain
import json
from pathlib import Path
import sqlite3
from threading import RLock


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
INDIA = timezone(timedelta(hours=5, minutes=30))
MINUTE = 60_000_000
_TIME_COLUMNS = {"at", "effective", "access_ends", "due"}
_SOURCE_TABLES = (
    "staff", "tasks", "questions", "access", "documents", "mail",
    "policy", "signoffs", "chat", "handoffs", "reminders",
)
_INDEXES = """
CREATE INDEX questions_by_case ON questions (org, task, viewer, at);
CREATE INDEX access_by_viewer ON access (org, room, viewer, at);
CREATE INDEX documents_by_contract ON documents (org, room, parent, kind, at);
CREATE INDEX mail_by_room ON mail (org, room, delivery, at);
CREATE INDEX policy_by_room ON policy (org, room, at);
CREATE INDEX signoffs_by_offer ON signoffs (org, room, quote, "by", at);
CREATE INDEX chat_by_task ON chat (org, room, link, writer, at);
CREATE INDEX handoffs_by_task ON handoffs (org, room, task, at);
CREATE INDEX reminders_by_task ON reminders (org, room, task, at);
"""


def parse_time(value):
    """Convert an offset-bearing ISO timestamp to UTC epoch microseconds."""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError("timestamp must include a UTC offset")
    delta = timestamp - EPOCH
    return delta // timedelta(microseconds=1)


def format_time(value):
    """Return the package's ISO minute representation in India time."""
    if value is None:
        return None
    return (EPOCH + timedelta(microseconds=value)).astimezone(INDIA).isoformat(timespec="minutes")


def _read_rows(path):
    with path.open(encoding="utf-8-sig") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as error:
                raise ValueError(f"Invalid JSON in {path.name} on line {line_number}") from error
            if not isinstance(row, dict):
                raise ValueError(f"Expected a JSON object in {path.name} on line {line_number}")
            yield row


class Snapshot:
    """A single input snapshot shared by the CLI and the local replay server."""

    def __init__(self, database):
        self._db = database
        self._lock = RLock()
        self._columns = {
            table: tuple(row["name"] for row in database.execute(f'PRAGMA table_info("{table}")'))
            for table in _SOURCE_TABLES
        }

    @classmethod
    def from_folder(cls, folder, *, indexed=True, extra_rows=None):
        folder = Path(folder)
        extras = extra_rows or {}
        unknown = set(extras).difference(_SOURCE_TABLES)
        if unknown:
            raise ValueError(f"Unknown source tables in replay: {', '.join(sorted(unknown))}")

        # A source snapshot is populated before any requests can use it.
        database = sqlite3.connect(":memory:", check_same_thread=False)
        database.row_factory = sqlite3.Row
        try:
            database.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
            if not indexed:
                database.execute("PRAGMA automatic_index = OFF")
            snapshot = cls(database)
            with database:
                for table in _SOURCE_TABLES:
                    path = folder / f"{table}.jsonl"
                    snapshot._load_table(table, chain(_read_rows(path), extras.get(table, ())))
            if indexed:
                database.executescript(_INDEXES)
            database.execute("PRAGMA query_only = ON")
            return snapshot
        except BaseException:
            database.close()
            raise

    def _load_table(self, table, entries):
        columns = self._columns[table]
        names = ", ".join(f'"{column}"' for column in columns)
        placeholders = ", ".join("?" for _ in columns)
        insert = f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})'
        seen = {}
        for row in entries:
            identity = row["org"], row["id"]
            if identity in seen:
                if seen[identity] != row:
                    raise ValueError(f"Conflicting {table} records for {identity[0]}/{identity[1]}")
                continue
            seen[identity] = row
            fields = {column: row.get(column) for column in columns}
            for column in _TIME_COLUMNS.intersection(columns):
                if fields[column] is not None:
                    fields[column] = parse_time(fields[column])
            self._db.execute(insert, tuple(fields.values()))
            if table == "mail":
                self._db.executemany(
                    "INSERT INTO mail_attachments (org, mail_id, position, document_id) VALUES (?, ?, ?, ?)",
                    ((*identity, position, file_id) for position, file_id in enumerate(row.get("files") or ())),
                )

    def rows(self, table, *, at=None, **filters):
        """Return records matching exact fields and, when supplied, a visible time."""
        columns = self._columns.get(table)
        if columns is None:
            raise ValueError(f"Unknown source table: {table}")
        unknown = set(filters).difference(columns)
        if unknown:
            raise ValueError(f"Unknown {table} fields: {', '.join(sorted(unknown))}")

        predicates = []
        parameters = []
        for column, value in filters.items():
            if value is None:
                predicates.append(f'source."{column}" IS NULL')
            else:
                predicates.append(f'source."{column}" = ?')
                parameters.append(value)
        if at is not None:
            if "at" not in columns:
                raise ValueError(f"{table} has no event timestamp")
            predicates.append('source."at" <= ?')
            parameters.append(at)
        where = " WHERE " + " AND ".join(predicates) if predicates else ""

        with self._lock:
            if table == "mail":
                return self._mail_rows(where, parameters)
            records = [dict(row) for row in self._db.execute(f'SELECT source.* FROM "{table}" AS source{where}', parameters)]
        if table == "staff":
            for record in records:
                record["active"] = bool(record["active"])
        return records

    def _mail_rows(self, where, parameters):
        query = (
            "SELECT source.*, attachment.position, attachment.document_id FROM mail AS source "
            "LEFT JOIN mail_attachments AS attachment "
            "ON source.org = attachment.org AND source.id = attachment.mail_id" + where
        )
        records = {}
        for row in self._db.execute(query, parameters):
            identity = row["org"], row["id"]
            if identity not in records:
                records[identity] = {column: row[column] for column in self._columns["mail"]}
                records[identity]["files"] = []
            if row["position"] is not None:
                records[identity]["files"].append((row["position"], row["document_id"]))
        for record in records.values():
            record["files"] = [document for _, document in sorted(record["files"])]
        return list(records.values())

    @contextmanager
    def temporary_quote_cutoff(self, org, room, document_id, cutoff):
        """Benchmark one update in isolation and restore the read-only snapshot."""
        with self._lock:
            self._db.execute("PRAGMA query_only = OFF")
            try:
                self._db.execute("BEGIN")
                updated = self._db.execute(
                    "UPDATE documents SET access_ends = ? WHERE org = ? AND room = ? AND id = ? AND kind = 'quotation'",
                    (cutoff, org, room, document_id),
                )
                if updated.rowcount != 1:
                    raise ValueError("The scoped quotation to update was not found")
                yield
            finally:
                self._db.rollback()
                self._db.execute("PRAGMA query_only = ON")

    def close(self):
        with self._lock:
            self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
