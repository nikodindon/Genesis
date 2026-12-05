import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from threading import Barrier
from uuid import UUID

import pytest

from genesis.memory.schema import MIGRATIONS
from genesis.memory.store import ObsoleteGeneration, StorageError, Store


def test_deleted_generation_cannot_finish_a_reused_row(tmp_path):
    store = Store(tmp_path / "private")
    store.initialize()
    other = Store(store.directory)
    other.initialize()
    a = store.new("A")["id"]
    old = store.begin(a, "draft for A", "fake", "model")
    other.delete(a)
    b = other.new("B")["id"]
    new = other.begin(b, "draft for B", "fake", "model")
    assert old.turn_id == new.turn_id and old.generation_id != new.generation_id
    assert UUID(hex=new.generation_id).version == 4
    for generation in (
        old,
        replace(new, session_id=a),
        replace(new, generation_id=old.generation_id),
    ):
        with pytest.raises(ObsoleteGeneration, match="no longer matches"):
            store.finish(generation, "response from A", "completed")
    row = other.resume(b)[1][0]
    assert row["prompt"] == "draft for B" and row["finished_at"] is None and not row["reply"]
    other.finish(new, "response from B", "completed")
    assert other.resume(b)[1][0]["reply"] == "response from B"


@pytest.mark.parametrize("same_session", [False, True])
def test_two_writers_can_start_and_finish_independent_turns(tmp_path, same_session):
    store = Store(tmp_path / "private")
    store.initialize()
    a = store.new("A")["id"]
    b = a if same_session else store.new("B")["id"]
    barrier = Barrier(2, timeout=5)

    def writer(session, value):
        barrier.wait()
        turn = store.begin(session, value, "fake", "model")
        barrier.wait()
        store.finish(turn, value + " response", "completed")
        return turn

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(writer, session, value) for session, value in ((a, "a"), (b, "b"))]
        one, two = (future.result(timeout=12) for future in futures)
    assert one.generation_id != two.generation_id
    turns = store.resume(a)[1] + ([] if same_session else store.resume(b)[1])
    assert len(turns) == 2 and all(r["reply"] == r["prompt"] + " response" for r in turns)
    assert sum(r["kind"] == "first_completed_response" for r in store.chronicle()) == 1
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("competing_status", ["completed", "cancelled"])
def test_concurrent_finalization_and_backup_never_overwrite(tmp_path, competing_status):
    store = Store(tmp_path / "private")
    store.initialize()
    session = store.new()["id"]
    turn = store.begin(session, "prompt", "fake", "model")
    barrier = Barrier(3, timeout=5)

    def finish(status, text):
        barrier.wait()
        try:
            store.finish(turn, text, status)
        except ObsoleteGeneration as error:
            assert "already finalized" in str(error)
            return None
        return status, text

    def backup():
        barrier.wait()
        return store.backup()

    with closing(sqlite3.connect(store.path)) as db, ThreadPoolExecutor(3) as pool:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        first = pool.submit(finish, "completed", "answer")
        second = pool.submit(finish, competing_status, "partial answer")
        snapshot = pool.submit(backup).result(timeout=12)
        results = [item for f in (first, second) if (item := f.result(timeout=12)) is not None]
    assert len(results) == 1
    status, reply = results[0]
    row = store.resume(session)[1][0]
    assert (row["status"], row["reply"]) == (status, reply)
    with closing(sqlite3.connect(snapshot)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        saved = db.execute("SELECT status, reply FROM turns").fetchone()
        assert saved in {("interrupted", ""), (status, reply)}
        count = db.execute("SELECT count(*) FROM chronicle WHERE kind='first_completed_response'")
        assert count.fetchone()[0] == (saved[0] == "completed")


def test_v2_migration_preserves_rows_and_interruption_state(tmp_path):
    store = Store(tmp_path / "private")
    store.directory.mkdir(mode=0o700)
    store.path.touch(mode=0o600)
    with closing(sqlite3.connect(store.path)) as db, db:
        for migration in MIGRATIONS[:2]:
            for statement in migration:
                db.execute(statement)
        db.execute("PRAGMA user_version=2")
        db.execute("INSERT INTO sessions VALUES ('old','Before','2026','2026')")
        db.execute("INSERT INTO settings VALUES ('active_session','old')")
        db.execute("INSERT INTO memories VALUES (1,'Preference','2026','2026')")
        db.execute("INSERT INTO records VALUES (1,'project','Genesis','Notes','2026','Manual')")
        db.execute("INSERT INTO chronicle VALUES (2,'2026','manual','Note','User entry',NULL)")
        db.execute(
            "INSERT INTO chronicle VALUES (3,'2026','first_start','Start','Genesis','first_start')"
        )
        for number, state in enumerate(("completed", "cancelled", "failed", "interrupted"), 1):
            db.execute(
                "INSERT INTO turns VALUES (?, 'old','prompt','reply','fake','model','2026',?,?)",
                (number, None if state == "interrupted" else "2026", state),
            )
        tables = ("sessions", "settings", "memories", "records", "chronicle", "turns")
        before = {name: db.execute(f"SELECT * FROM {name}").fetchall() for name in tables}
    store.initialize()
    store.initialize()
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (len(MIGRATIONS),)
        for table in tables[:-1]:
            assert db.execute(f"SELECT * FROM {table}").fetchall() == before[table]
        after = db.execute("SELECT * FROM turns ORDER BY id").fetchall()
        assert [row[:-1] for row in after] == before["turns"]
        assert len({UUID(hex=row[-1]) for row in after}) == 4
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_active_writer_blocks_second_cli_and_os_unlocks_after_crash(tmp_path):
    directory = tmp_path / "private"
    args = [
        sys.executable,
        "-c",
        """
import sys, time
from pathlib import Path
from genesis.memory.store import Store
store = Store(Path(sys.argv[1]))
with store.exclusive_instance():
    store.initialize()
    session, _ = store.resume()
    store.begin(session['id'], 'still generating', 'fake', 'model')
    print('ready', flush=True)
    time.sleep(20)
""",
        str(directory),
    ]
    env = os.environ | {"GENESIS_DATA_DIR": str(directory)}
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as active:
        try:
            assert active.stdout.readline().strip() == "ready"
            second = subprocess.run(
                [sys.executable, "-m", "genesis"],
                env=env,
                text=True,
                capture_output=True,
                timeout=8,
            )
            assert second.returncode != 0 and "Another Genesis instance" in second.stderr
            separate = Store(tmp_path / "separate")
            with separate.exclusive_instance():
                separate.initialize()
            with pytest.raises(StorageError, match="Another Genesis instance"):
                with Store(directory).exclusive_instance():
                    pytest.fail("Exclusive lease was bypassed")
        finally:
            active.kill()
            active.wait(timeout=5)
    store = Store(directory)
    with store.exclusive_instance():
        store.initialize()
        _, rows = store.resume()
        assert len(rows) == 1 and rows[0]["status"] == "interrupted"
        assert rows[0]["finished_at"] is None and rows[0]["prompt"] == "still generating"
