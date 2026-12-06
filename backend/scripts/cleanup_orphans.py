"""Report or remove orphaned rows from a Cortex SQLite database."""

import argparse
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


# Children precede their parents so cleanup also works on older schemas
# where foreign-key cascades may be absent.
_JOB_LINKS = (
    ("graph_edges", "job_id"),
    ("graph_nodes", "job_id"),
    ("nodes_fts", "job_id"),
    ("facts_fts", "job_id"),
    ("artifacts", "job_id"),
    ("repository_facts", "job_id"),
    ("repository_summaries", "last_job_id"),
    ("chat_sessions", "job_id"),
)
_MISSING_OWNER = (
    "j.user_id IS NOT NULL AND NOT EXISTS "
    "(SELECT 1 FROM users AS u WHERE u.id = j.user_id)"
)


def _orphaned_rows(conn, *, deleting=False, delete_legacy=False):
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required = {"users", "jobs", "graph_nodes", "graph_edges", "chat_sessions", "chat_messages"}
    if missing := required - tables:
        raise ValueError(f"Missing Cortex tables: {', '.join(sorted(missing))}")

    job_filter = _MISSING_OWNER
    if delete_legacy:
        job_filter = f"({job_filter}) OR j.user_id IS NULL"

    def job_predicate(column):
        missing_job = f"NOT EXISTS (SELECT 1 FROM jobs AS j WHERE j.id = {column})"
        if deleting:
            return f"({missing_job} OR {column} IN (SELECT j.id FROM jobs AS j WHERE {job_filter}))"
        return missing_job

    messages = (
        "NOT EXISTS (SELECT 1 FROM chat_sessions AS c WHERE c.id = chat_messages.session_id)"
        " OR EXISTS (SELECT 1 FROM chat_sessions AS c WHERE c.id = chat_messages.session_id"
        f" AND {job_predicate('c.job_id')})"
    )
    predicates = {"chat_messages": messages}
    predicates.update(
        (table, job_predicate(f"{table}.{column}"))
        for table, column in _JOB_LINKS if table in tables
    )
    return predicates, job_filter


def _report(conn, heading, delete_legacy):
    predicates, _ = _orphaned_rows(conn, delete_legacy=delete_legacy)
    print(heading)
    print("Rows with missing jobs or chat sessions:")
    for table, predicate in predicates.items():
        count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {predicate}").fetchone()[0]
        print(f"  {table}: {count}")
    invalid_owners = conn.execute(f"SELECT COUNT(*) FROM jobs AS j WHERE {_MISSING_OWNER}").fetchone()[0]
    legacy = conn.execute("SELECT COUNT(*) FROM jobs WHERE user_id IS NULL").fetchone()[0]
    print(f"Jobs with missing users: {invalid_owners}")
    action = "selected for deletion on apply" if delete_legacy else "preserved"
    print(f"Legacy jobs with NULL user_id: {legacy} ({action})")


def _backup(source, destination):
    # Exclusive creation prevents overwriting an earlier backup. SQLite's
    # backup API includes committed WAL data that a raw file copy can miss.
    with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as original:
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(destination)) as backup:
                original.backup(backup)
        except (OSError, sqlite3.Error):
            destination.unlink()
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to an existing Cortex SQLite database")
    parser.add_argument("--apply", action="store_true", help="Create a backup, then remove orphans")
    parser.add_argument("--delete-legacy-null-owner", action="store_true", help="Also select jobs with NULL user_id")
    args = parser.parse_args(argv)

    committed = False
    try:
        database = args.database.resolve(strict=True)
        mode = "rw" if args.apply else "ro"
        with closing(sqlite3.connect(f"{database.as_uri()}?mode={mode}", uri=True, timeout=5)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            with conn:
                conn.execute("BEGIN IMMEDIATE" if args.apply else "BEGIN")
                _report(conn, "Before cleanup", args.delete_legacy_null_owner)
                if not args.apply:
                    print("Dry run. Use --apply to remove selected rows.")
                    return 0

                timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                backup = database.with_name(f"{database.name}.bak-{timestamp}")
                _backup(database, backup)
                print(f"Backup created: {backup}")

                predicates, job_filter = _orphaned_rows(
                    conn, deleting=True, delete_legacy=args.delete_legacy_null_owner,
                )
                for table, predicate in predicates.items():
                    conn.execute(f"DELETE FROM {table} WHERE {predicate}")
                conn.execute(f"DELETE FROM jobs AS j WHERE {job_filter}")

            committed = True
            with conn:
                conn.execute("BEGIN")
                _report(conn, "After cleanup", args.delete_legacy_null_owner)
            conn.execute("VACUUM")
    except (OSError, sqlite3.Error, ValueError) as exc:
        state = "Cleanup committed, but a post-cleanup check failed" if committed else "Cleanup aborted"
        print(f"{state}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
