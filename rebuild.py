"""
Builds project.db from an empty file.

    python rebuild.py

Deletes project.db, then runs every file in migrations/ in order
(001, 002, 003, ...). After each one it prints the row count of every
table, so you can see the counts before and after each cleaning step.

Careful: anything added through the website since the last rebuild is
erased, because the database is rebuilt from the raw/ files.
"""

import importlib.util
import sqlite3
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
DB_PATH = PROJECT_DIR / "project.db"
MIGRATIONS = PROJECT_DIR / "migrations"


def why_line(path):
    """The 'Why:' line at the top of a migration."""
    if path.suffix == ".sql":
        parts = []
        for line in path.read_text().splitlines():
            line = line.strip()
            if line.startswith("-- Why:"):
                parts.append(line.split("Why:", 1)[1].strip())
            elif parts and line.startswith("--") and line != "--":
                parts.append(line[2:].strip())   # Why continues
            elif parts:
                break
        return " ".join(parts)
    else:
        module = load_module(path)
        return getattr(module, "WHY", "")
    return ""


def load_module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def row_counts(conn):
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "AND name <> 'schema_migrations' ORDER BY name;"
    )]
    return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}";').fetchone()[0]
            for t in tables}


def rebuild(verbose=True):
    def say(*args):
        if verbose:
            print(*args)

    if DB_PATH.exists():
        DB_PATH.unlink()
    say(f"Deleted old database. Building {DB_PATH.name} from empty.\n")

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("""
        CREATE TABLE schema_migrations (
            filename    TEXT PRIMARY KEY,
            applied_at  TEXT NOT NULL
        );
    """)

    files = sorted(p for p in MIGRATIONS.iterdir()
                   if p.suffix in (".sql", ".py") and p.name[:3].isdigit())

    for path in files:
        say(f"Running {path.name}")
        say(f"  Why: {why_line(path)}")

        if path.suffix == ".sql":
            conn.executescript(path.read_text())
        else:
            load_module(path).run(conn, PROJECT_DIR)

        conn.execute(
            "INSERT INTO schema_migrations (filename, applied_at) VALUES (?, ?);",
            (path.name, datetime.now().isoformat(timespec="seconds"))
        )
        conn.commit()

        counts = row_counts(conn)
        say("  Rows now: " + ", ".join(f"{t} {n}" for t, n in counts.items()))
        say()

    say("Done. Final row counts:")
    for table, n in row_counts(conn).items():
        say(f"  {table:<14} {n}")

    conn.close()


def apply_pending(verbose=True):
    """Runs only the migrations project.db hasn't had yet.

    Unlike rebuild(), this keeps everything already in the database,
    so new tables can be added without erasing data from the website.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    applied = {r[0] for r in conn.execute(
        "SELECT filename FROM schema_migrations;"
    )}

    files = sorted(p for p in MIGRATIONS.iterdir()
                   if p.suffix in (".sql", ".py") and p.name[:3].isdigit()
                   and p.name not in applied)

    for path in files:
        if verbose:
            print(f"Running {path.name}")
            print(f"  Why: {why_line(path)}")

        if path.suffix == ".sql":
            conn.executescript(path.read_text())
        else:
            load_module(path).run(conn, PROJECT_DIR)

        conn.execute(
            "INSERT INTO schema_migrations (filename, applied_at) VALUES (?, ?);",
            (path.name, datetime.now().isoformat(timespec="seconds"))
        )
        conn.commit()

    if verbose and not files:
        print("Database is already up to date.")

    conn.close()


if __name__ == "__main__":
    rebuild()
