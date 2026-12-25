"""Destructive recovery rehearsal confined to pytest's temporary directory."""
import sqlite3
from types import SimpleNamespace

from sqlalchemy import create_engine

from schema_migrations import migrate_schema


def test_restore_before_asset_migration(tmp_path):
    source, backup, restore = (tmp_path / name for name in ("fixture.db", "backup.db", "restored.db"))
    tables = ("training_dataset", "training_job", "ai_model", "ai_pipeline", "camera")
    with sqlite3.connect(source) as conn:
        for table in tables:
            conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute(f"INSERT INTO {table} VALUES (1, 'legacy')")
        conn.commit()
        before = list(conn.iterdump())
        with sqlite3.connect(backup) as dest:
            conn.backup(dest)
    engine = create_engine(f"sqlite:///{source}")
    for _ in range(2):
        migrate_schema(SimpleNamespace(engine=engine))
    engine.dispose()
    with sqlite3.connect(source) as conn:
        for table in tables:
            assert conn.execute(f"SELECT id, name, work_org FROM {table}").fetchall() == [(1, "legacy", None)]
    with sqlite3.connect(backup) as dest, sqlite3.connect(restore) as recovered:
        dest.backup(recovered)
        assert recovered.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert list(recovered.iterdump()) == before


def test_offline_inventory_without_owner_guessing(tmp_path):
    from asset_inventory import inventory
    snapshot = tmp_path / "fixture #2.db"
    with sqlite3.connect(snapshot) as c:
        c.executescript("""
            CREATE TABLE ai_model (id INTEGER, owner_ref TEXT);
            INSERT INTO ai_model VALUES (1, 'user:7');
            CREATE TABLE ai_project (id INTEGER, org INTEGER);
            INSERT INTO ai_project VALUES (2, 8), (3, NULL);
        """)
    contents = snapshot.read_bytes()
    counts = inventory(snapshot)
    assert counts["ai_project"] == dict(total=2, assigned=1, pendingReview=1)
    assert counts["ai_model"]["pendingReview"] == 1
    assert counts["camera"]["status"] == "missing"
    assert snapshot.read_bytes() == contents
