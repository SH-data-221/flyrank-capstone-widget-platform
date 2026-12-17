"""SQLite connection + a tiny migration runner (numbered .sql files, applied once, in order)."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import settings

MIGRATIONS = Path(__file__).parent / "migrations"


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or settings.database_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)  # autocommit; one connection per request or worker
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _statements(sql: str):
    """Split a file into statements with sqlite's own parser (a ';' inside a comment or string is safe)."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                yield buf
            buf = ""


def migrate(conn: sqlite3.Connection) -> list[str]:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL "
                 "DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')))")
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
    applied = []
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if f.name in done:
            continue
        with transaction(conn):
            for statement in _statements(f.read_text(encoding="utf-8")):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_migrations (name) VALUES (?)", (f.name,))
        applied.append(f.name)
    return applied


if __name__ == "__main__":
    c = connect()
    print("applied:", migrate(c) or "nothing (up to date)")
