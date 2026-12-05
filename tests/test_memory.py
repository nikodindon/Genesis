import json
import sqlite3
from contextlib import closing

import pytest

from genesis.memory.schema import MIGRATIONS
from genesis.memory.store import StorageError, Store
from genesis.providers.base import Message
from genesis.runtime import Runtime


def test_reopen_sessions_exports_and_delete(tmp_path):
    store = Store(tmp_path / "private")
    store.initialize()
    session, turns = store.resume()
    assert not turns
    key = session["id"]
    store.rename(key, "Dev notes")
    for model, state in [("luna", "completed"), ("sol", "cancelled"), ("sol", "failed")]:
        turn = store.begin(key, "password=not-for-storage", "fake", model)
        store.finish(turn, "answer", state)
    store.begin(key, "Preserve prompt after a crash", "fake", "sol")
    other = store.new()
    store = Store(store.directory)
    store.initialize()
    assert store.resume()[0]["id"] == other["id"]
    resumed, records = store.resume(key)
    assert resumed["title"] == "Dev notes"
    assert [turn["status"] for turn in records] == [
        "completed",
        "cancelled",
        "failed",
        "interrupted",
    ]
    assert [turn["model"] for turn in records] == ["luna", "sol", "sol", "sol"]
    text = store.export(key, "json").read_text()
    assert json.loads(text)["turns"] == records and "not-for-storage" not in text
    markdown = store.export(key, "md").read_text()
    assert "Genesis · cancelled" in markdown and "Preserve prompt" in markdown
    store.delete(key)
    assert store.resume()[0]["id"] == other["id"]
    with pytest.raises(StorageError):
        store.resume(key)


def test_migration_chronicle_user_memory_and_wal_backup(tmp_path):
    store = Store(tmp_path / "private")
    store.directory.mkdir(mode=0o700)
    store.path.touch(mode=0o600)
    with closing(sqlite3.connect(store.path)) as db, db:
        for statement in MIGRATIONS[0]:
            db.execute(statement)
        db.execute("PRAGMA user_version=1")
        db.execute("INSERT INTO sessions VALUES ('old','Before upgrade','2026','2026')")
    store.initialize()
    store.initialize()
    assert store.resume()[0]["title"] == "Before upgrade"
    memory_id = store.remember("Prefer Rust")
    assert store.remember("Prefer Python", memory_id) == memory_id
    assert store.memories()[0]["text"] == "Prefer Python"
    store.forget(memory_id)
    assert not store.memories()
    assert store.record("project", "Genesis", "Notes, not an inspection", "Manual")
    store.event("Manual note")
    events = store.chronicle()
    assert sum(event["kind"] == "first_start" for event in events) == 1
    assert sum("Imported" in event["source"] for event in events) == 1
    assert "Manual note" in store.export_chronicle().read_text()
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
        db.execute("PRAGMA journal_mode=WAL")
        store.remember("Committed to WAL")
        snapshot = store.backup()
        with closing(sqlite3.connect(snapshot)) as copy:
            assert copy.execute("SELECT text FROM memories").fetchone()[0] == "Committed to WAL"


def test_storage_errors_do_not_create_or_overwrite_misplaced_data(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").touch()
    with pytest.raises(StorageError, match="Git worktree"):
        Store(repo / "data").initialize()
    assert not (repo / "data").exists()
    store = Store(tmp_path / "invalid")
    store.directory.mkdir(mode=0o700)
    store.path.write_text("Not a database")
    store.path.chmod(0o600)
    with pytest.raises(StorageError, match="SQLite"):
        store.initialize()
    assert store.path.read_text() == "Not a database"


def test_context_limit_keeps_full_history():
    runtime = Runtime(None)
    pair = (Message("user", "prompt"), Message("assistant", "response"))
    runtime.restore(pair * 20)
    assert len(runtime.context("Another prompt")) == 24
    assert len(runtime.history) == 40
    assert not runtime.context("x" * Runtime.MAX_CONTEXT_CHARS)
