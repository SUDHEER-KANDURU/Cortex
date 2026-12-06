import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "cleanup_orphans.py"
TABLES = ("jobs", "graph_nodes", "graph_edges", "nodes_fts", "facts_fts",
          "artifacts", "chat_sessions", "chat_messages")


@pytest.fixture
def seeded_database(tmp_path):
    path = tmp_path / "seeded.sqlite"
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE users (id TEXT PRIMARY KEY);
            CREATE TABLE jobs (id TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id) ON DELETE CASCADE);
            CREATE TABLE graph_nodes (id TEXT PRIMARY KEY, job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE);
            CREATE TABLE graph_edges (
                id TEXT PRIMARY KEY, job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE,
                source_id TEXT REFERENCES graph_nodes(id) ON DELETE CASCADE
            );
            CREATE VIRTUAL TABLE nodes_fts USING fts5(node_id, job_id UNINDEXED);
            CREATE VIRTUAL TABLE facts_fts USING fts5(fact_id, job_id UNINDEXED);
            CREATE TABLE artifacts (id TEXT PRIMARY KEY, job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE);
            CREATE TABLE chat_sessions (id TEXT PRIMARY KEY, job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE);
            CREATE TABLE chat_messages (
                id TEXT PRIMARY KEY, session_id TEXT REFERENCES chat_sessions(id) ON DELETE CASCADE
            );
            INSERT INTO users VALUES ('active');
            INSERT INTO jobs VALUES ('keep','active'), ('deleted','gone'), ('legacy',NULL);
            INSERT INTO graph_nodes SELECT id, id FROM jobs;
            INSERT INTO graph_nodes VALUES ('orphan','missing-job');
            INSERT INTO graph_edges SELECT id, job_id, id FROM graph_nodes;
            INSERT INTO nodes_fts SELECT id, job_id FROM graph_nodes;
            INSERT INTO facts_fts SELECT id, job_id FROM graph_nodes;
            INSERT INTO artifacts SELECT id, job_id FROM graph_nodes;
            INSERT INTO chat_sessions SELECT id, job_id FROM graph_nodes;
            INSERT INTO chat_messages SELECT id, id FROM chat_sessions;
            INSERT INTO chat_messages VALUES ('missing-session','missing-session');
        """)
        yield path


def _snapshot(path):
    with closing(sqlite3.connect(path)) as conn:
        return {table: conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in TABLES}


def _run(path, *args):
    return subprocess.run([sys.executable, str(SCRIPT), str(path), *args], capture_output=True, text=True)


def test_dry_run_reports_groups_and_preserves_rows(seeded_database):
    before = _snapshot(seeded_database)
    result = _run(seeded_database)
    assert result.returncode == 0, result.stderr
    for expected in ("graph_nodes: 1", "graph_edges: 1", "nodes_fts: 1", "facts_fts: 1",
                     "chat_sessions: 1", "chat_messages: 2", "Jobs with missing users: 1",
                     "Legacy jobs with NULL user_id: 1 (preserved)"):
        assert expected in result.stdout
    assert _snapshot(seeded_database) == before
    assert not list(seeded_database.parent.glob("*.bak-*"))


@pytest.mark.parametrize("delete_legacy", [False, True])
def test_apply_removes_orphans_and_backs_up_database(seeded_database, delete_legacy):
    before = _snapshot(seeded_database)
    flags = ["--apply"]
    if delete_legacy:
        flags.append("--delete-legacy-null-owner")
    result = _run(seeded_database, *flags)
    assert result.returncode == 0, result.stderr
    assert "After cleanup" in result.stdout
    assert "Jobs with missing users: 0" in result.stdout
    backups = list(seeded_database.parent.glob("seeded.sqlite.bak-*"))
    assert len(backups) == 1
    assert _snapshot(backups[0]) == before
    expected_ids = {"keep"} if delete_legacy else {"keep", "legacy"}
    assert _snapshot(seeded_database) == {
        table: [row for row in before[table] if row[0] in expected_ids]
        for table in TABLES
    }


def test_backup_failure_aborts_cleanup(seeded_database, monkeypatch, capsys):
    from scripts import cleanup_orphans

    def fail_backup(source, destination):
        raise OSError("backup write failed")

    before = _snapshot(seeded_database)
    monkeypatch.setattr(cleanup_orphans, "_backup", fail_backup)
    assert cleanup_orphans.main([str(seeded_database), "--apply"]) == 1
    assert "backup write failed" in capsys.readouterr().err
    assert _snapshot(seeded_database) == before
