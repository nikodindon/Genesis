"""Private SQLite store. Each call opens a short-lived connection."""

import errno
import json
import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from genesis.forge.plan import Manifest
from genesis.forge.results import confirmed_receipt
from genesis.memory.privacy import redact
from genesis.memory.schema import migrate
from genesis.presentation import terminal_text


class StorageError(Exception):
    """Safe diagnostic; never contains stored content or an SQL statement."""


class ObsoleteGeneration(StorageError):
    """The original turn no longer accepts a result."""


@dataclass(frozen=True)
class Generation:
    turn_id: int
    session_id: str
    generation_id: str


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def clean(text: str) -> str:
    return redact(terminal_text(text))


def data_path() -> Path:
    if path := os.environ.get("GENESIS_DATA_DIR"):
        return Path(path).expanduser()
    xdg = Path(os.environ.get("XDG_DATA_HOME", ""))
    return (xdg if xdg.is_absolute() else Path.home() / ".local" / "share") / "genesis"


def _private_directory(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or (
        os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077)
    ):
        raise StorageError("Genesis data directory must be private (mode 0700 on Unix).")


def _private_file(path: Path, *, exclusive: bool = False) -> None:
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if path.is_symlink():
        raise StorageError("Memory files cannot be symbolic links.")
    fd = os.open(path, flags | (os.O_EXCL if exclusive else 0), 0o600)
    try:
        _check_private_file(fd)
    finally:
        os.close(fd)


def _check_private_file(fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or (
        os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077)
    ):
        raise StorageError("Genesis memory files must be private (mode 0600 on Unix).")


def _lock_file(fd: int) -> None:
    if os.name == "posix":
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    elif os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        raise StorageError("Exclusive local memory is not supported on this platform.")


class Store:
    def __init__(self, directory: Path):
        self.directory = directory.absolute()
        self.path = self.directory / "memory.sqlite3"
        self._ready = False

    def _prepare_directory(self) -> None:
        resolved = self.directory.resolve()
        if any((path / ".git").exists() for path in (resolved, *resolved.parents)):
            raise StorageError("Choose a Genesis data directory outside any Git worktree.")
        _private_directory(self.directory)

    @contextmanager
    def exclusive_instance(self) -> Iterator[None]:
        """Hold an OS lease for the lifetime of the CLI/TUI, including migrations."""
        try:
            self._prepare_directory()
            path = self.directory / "instance.lock"
            if path.is_symlink():
                raise StorageError("The Genesis instance lock cannot be a symbolic link.")
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(path, flags | getattr(os, "O_NONBLOCK", 0), 0o600)
        except OSError:
            raise StorageError("Could not open the private Genesis instance lock.") from None
        try:
            _check_private_file(fd)
            try:
                _lock_file(fd)
            except BlockingIOError:
                raise StorageError(
                    "Another Genesis instance is using this data directory. "
                    "Close it or choose a separate GENESIS_DATA_DIR."
                ) from None
            except OSError as error:
                if os.name == "nt" and error.errno == errno.EACCES:
                    raise StorageError(
                        "Another Genesis instance is using this data directory. "
                        "Close it or choose a separate GENESIS_DATA_DIR."
                    ) from None
                raise StorageError("Could not lock the Genesis data directory.") from None
            yield
        finally:
            # Keep the file in place: unlinking the inode would allow a second lock.
            os.close(fd)

    def initialize(self) -> None:
        self._ready = False
        try:
            self._prepare_directory()
            _private_file(self.path)
            with self._db(write=True, initializing=True) as db:
                migrate(db)
                self._event(db, "first_start", "Local memory initialized.", key="first_start")
            self._ready = True
        except OSError:
            raise StorageError("Could not initialize the private Genesis data directory.") from None

    @contextmanager
    def _db(
        self, *, write: bool = False, initializing: bool = False
    ) -> Iterator[sqlite3.Connection]:
        if not (self._ready or initializing):
            raise StorageError("Private memory is unavailable. Check the directory and restart.")
        try:
            with (
                closing(
                    sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw", uri=True)
                ) as db,
                db,
            ):
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        except sqlite3.Error:
            raise StorageError(
                "Could not access SQLite memory (locked, invalid, or unwritable)."
            ) from None

    @staticmethod
    def _require(cursor: sqlite3.Cursor) -> None:
        if cursor.rowcount != 1:
            raise StorageError("The selected record no longer exists.")

    @staticmethod
    def _event(db, kind, detail, *, source="Observed by Genesis", key=None) -> None:
        db.execute(
            "INSERT INTO chronicle(at,kind,detail,source,event_key) VALUES (?,?,?,?,?) "
            "ON CONFLICT(event_key) DO NOTHING",
            (now(), kind, clean(detail), source, key),
        )

    @staticmethod
    def _set_active(db, session_id: str) -> None:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('active_session', ?)", (session_id,))

    def _create(self, db, title: str) -> dict:
        at = now()
        session = dict(id=uuid4().hex, title=clean(title), created_at=at, updated_at=at)
        db.execute("INSERT INTO sessions VALUES (:id,:title,:created_at,:updated_at)", session)
        self._set_active(db, session["id"])
        self._event(db, "session_created", f"Session {session['id']} created.")
        return session

    def new(self, title: str = "Untitled conversation") -> dict:
        with self._db(write=True) as db:
            return self._create(db, title)

    def sessions(self) -> list[dict]:
        with self._db() as db:
            return [
                dict(row)
                for row in db.execute("SELECT * FROM sessions ORDER BY updated_at DESC,id")
            ]

    def resume(self, session_id: str | None = None) -> tuple[dict, list[dict]]:
        with self._db(write=True) as db:
            session = (
                db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if session_id is not None
                else db.execute(
                    "SELECT sessions.* FROM settings JOIN sessions ON sessions.id = settings.value "
                    "WHERE settings.key = 'active_session'"
                ).fetchone()
            )
            if session is None and session_id is not None:
                raise StorageError("The requested session does not exist.")
            if session is None:
                session = db.execute(
                    "SELECT * FROM sessions ORDER BY updated_at DESC LIMIT 1"
                ).fetchone()
            if session is None:
                return self._create(db, "Untitled conversation"), []
            self._set_active(db, session["id"])
            at = now()
            db.execute("UPDATE sessions SET updated_at=? WHERE id=?", (at, session["id"]))
            return dict(session) | {"updated_at": at}, self._turns(db, session["id"])

    @staticmethod
    def _turns(db, session_id: str) -> list[dict]:
        calls = Store._tool_calls(db, session_id)
        return [
            dict(row) | {"tool_calls": calls.get(row["generation_id"], [])}
            for row in db.execute(
                "SELECT * FROM turns WHERE session_id = ? ORDER BY id", (session_id,)
            )
        ]

    def rename(self, session_id: str, title: str) -> None:
        with self._db(write=True) as db:
            self._require(
                db.execute(
                    "UPDATE sessions SET title=?,updated_at=? WHERE id=?",
                    (clean(title), now(), session_id),
                )
            )

    def delete(self, session_id: str) -> None:
        with self._db(write=True) as db:
            self._require(db.execute("DELETE FROM sessions WHERE id=?", (session_id,)))
            db.execute("DELETE FROM settings WHERE key='active_session' AND value=?", (session_id,))

    def begin(self, session_id: str, prompt: str, provider: str, model: str) -> Generation:
        with self._db(write=True) as db:
            at = now()
            generation_id = uuid4().hex
            self._require(
                db.execute("UPDATE sessions SET updated_at=? WHERE id=?", (at, session_id))
            )
            cursor = db.execute(
                "INSERT INTO turns(session_id,prompt,provider,model,started_at,status,"
                "generation_id) "
                "VALUES (?,?,?,?,?,'interrupted',?)",
                (session_id, clean(prompt), clean(provider), clean(model), at, generation_id),
            )
            return Generation(cursor.lastrowid, session_id, generation_id)

    def finish(self, turn: Generation, reply: str, status: str) -> None:
        with self._db(write=True) as db:
            at = now()
            identity = (turn.turn_id, turn.session_id, turn.generation_id)
            target = "id=? AND session_id=? AND generation_id=?"
            cursor = db.execute(
                "UPDATE turns SET reply=?,status=?,finished_at=? "
                f"WHERE {target} AND status='interrupted' AND finished_at IS NULL",
                (clean(reply), status, at, *identity),
            )
            if cursor.rowcount != 1:
                exists = db.execute(f"SELECT 1 FROM turns WHERE {target}", identity).fetchone()
                raise ObsoleteGeneration(
                    "This generation was already finalized."
                    if exists
                    else "This generation no longer matches an existing turn "
                    "(session removed or stale)."
                )
            db.execute(
                "UPDATE sessions SET updated_at=? WHERE id=?",
                (at, turn.session_id),
            )
            db.execute(
                "UPDATE tool_calls SET status=?, recorded_at=? WHERE generation_id=? "
                "AND status='proposed'",
                ("cancelled" if status == "cancelled" else "failed", at, turn.generation_id),
            )
            if status == "completed":
                provider, model = db.execute(
                    f"SELECT provider,model FROM turns WHERE {target}", identity
                ).fetchone()
                self._event(
                    db,
                    "first_completed_response",
                    f"Completed response: {provider} / {model}.",
                    key="first_completed_response",
                )

    def memories(self) -> list[dict]:
        with self._db() as db:
            return [dict(row) for row in db.execute("SELECT * FROM memories ORDER BY id")]

    def remember(self, text: str, memory_id: int | None = None) -> int:
        with self._db(write=True) as db:
            at = now()
            if memory_id is None:
                return db.execute(
                    "INSERT INTO memories(text,created_at,updated_at) VALUES (?,?,?)",
                    (clean(text), at, at),
                ).lastrowid
            self._require(
                db.execute(
                    "UPDATE memories SET text=?,updated_at=? WHERE id=?",
                    (clean(text), at, memory_id),
                )
            )
            return memory_id

    def forget(self, memory_id: int) -> None:
        with self._db(write=True) as db:
            self._require(db.execute("DELETE FROM memories WHERE id=?", (memory_id,)))

    def record(self, kind: str, title: str, body: str, source: str) -> int:
        """Store a dated claim or project record, not a live system inspection."""
        with self._db(write=True) as db:
            return db.execute(
                "INSERT INTO records(kind,title,body,recorded_at,source) VALUES (?,?,?,?,?)",
                (kind, clean(title), clean(body), now(), clean(source)),
            ).lastrowid

    def chronicle(self) -> list[dict]:
        with self._db() as db:
            return [
                dict(row)
                for row in db.execute("SELECT at,kind,detail,source FROM chronicle ORDER BY at,id")
            ]

    def event(self, detail: str, *, kind: str = "manual") -> None:
        with self._db(write=True) as db:
            self._event(
                db, kind, detail, source="User entry" if kind == "manual" else "Observed by Genesis"
            )

    def _output(self, stem: str, extension: str, text: str | None = None) -> Path:
        path = self.directory / "exports" / f"{stem}-{uuid4().hex[:12]}.{extension}"
        try:
            _private_directory(path.parent)
            _private_file(path, exclusive=True)
            try:
                if text is not None:
                    path.write_text(text, encoding="utf-8")
                else:
                    with (
                        closing(sqlite3.connect(self.path)) as source,
                        closing(sqlite3.connect(path)) as copy,
                    ):
                        source.backup(copy)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        except (OSError, sqlite3.Error):
            raise StorageError("Could not create a private export or backup.") from None
        return path

    def backup(self) -> Path:
        if not self._ready:
            raise StorageError("Private memory is unavailable.")
        return self._output("genesis-backup", "sqlite3")

    def export(self, session_id: str, format: str) -> Path:
        if format not in {"md", "json"}:
            raise StorageError("Export format must be md or json.")
        with self._db() as db:
            row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            if row is None:
                raise StorageError("The requested session does not exist.")
            session, turns = dict(row), self._turns(db, session_id)
        if format == "json":
            text = (
                json.dumps({"session": session, "turns": turns}, ensure_ascii=False, indent=2)
                + "\n"
            )
        else:

            def quoted(value: str) -> str:
                return "\n".join("    " + line for line in (value.splitlines() or [""]))

            parts = [
                "# Genesis conversation",
                quoted(session["title"]),
                f"ID: {session_id}",
                f"Created: {session['created_at']} · Updated: {session['updated_at']}",
            ]
            for turn in turns:
                parts.extend(
                    [
                        f"## User · {turn['started_at']}",
                        quoted(turn["prompt"]),
                        f"## Genesis · {turn['status']}",
                        quoted(f"{turn['provider']} / {turn['model']}"),
                        quoted(turn["reply"]),
                    ]
                )
                for call in turn["tool_calls"]:
                    parts.extend(["### Tool observation (untrusted)", quoted(json.dumps(call))])
            text = "\n\n".join(parts) + "\n"
        return self._output(f"session-{session_id}", format, text)

    def export_chronicle(self) -> Path:
        parts = ["# Genesis Chronicle"]
        for event in self.chronicle():
            parts.append(
                "\n".join(
                    [
                        f"## {event['at']} · {event['kind']}",
                        "",
                        f"Source: {event['source']}",
                        "",
                        *["    " + line for line in event["detail"].splitlines()],
                    ]
                )
            )
        return self._output("chronicle", "md", "\n\n".join(parts) + "\n")

    def record_tool(self, turn: Generation, item) -> None:
        with self._db(write=True) as db:
            self._record_tool(db, turn, item)

    def propose_run(
        self, run_id: str, turn: Generation, plan: Manifest, preview: str, runtime: str
    ) -> None:
        with self._db(write=True) as db:
            if not db.execute(
                "SELECT 1 FROM turns WHERE id=? AND session_id=? AND generation_id=? "
                "AND finished_at IS NULL",
                (turn.turn_id, turn.session_id, turn.generation_id),
            ).fetchone():
                raise ObsoleteGeneration("Forge proposal belongs to an obsolete turn.")
            if db.execute("SELECT count(*) FROM forge_runs").fetchone()[0] >= 512:
                raise StorageError("Forge journal is full.")
            db.execute(
                """INSERT INTO forge_runs
                   (id,generation_id,operation,entry,manifest,preview,runtime,proposed_at,status)
                   VALUES (?,?,?,?,?,?,?,?,'proposed')""",
                (
                    run_id,
                    turn.generation_id,
                    plan.operation,
                    plan.entry,
                    plan.sha256,
                    preview,
                    runtime,
                    now(),
                ),
            )

    def decide_run(self, run_id: str, allow: bool) -> None:
        with self._db(write=True) as db:
            timestamp = now()
            self._require(
                db.execute(
                    """UPDATE forge_runs SET status=?,approved_at=?,finished_at=?
                   WHERE id=? AND status='proposed' AND EXISTS (
                       SELECT 1 FROM turns WHERE generation_id=forge_runs.generation_id
                       AND finished_at IS NULL)""",
                    (
                        "approved" if allow else "denied",
                        timestamp if allow else None,
                        None if allow else timestamp,
                        run_id,
                    ),
                )
            )

    def launch_run(self, run_id: str, preview: str, runtime: str) -> None:
        """Commit intent before sending the request; this is not proof of dispatch."""
        with self._db(write=True) as db:
            self._require(
                db.execute(
                    """UPDATE forge_runs SET status='launched',launched_at=?
                   WHERE id=? AND preview=? AND runtime=? AND status='approved' AND EXISTS (
                       SELECT 1 FROM turns WHERE generation_id=forge_runs.generation_id
                       AND finished_at IS NULL)""",
                    (now(), run_id, preview, runtime),
                )
            )

    def record_run_receipt(self, run_id: str, runtime: str, receipt: dict) -> bool:
        result = confirmed_receipt(receipt)
        with self._db(write=True) as db:
            return (
                db.execute(
                    """UPDATE forge_runs SET status=?,finished_at=?,result=?
                   WHERE id=? AND runtime=? AND status IN ('launched','uncertain')""",
                    (
                        "finished" if result is not None else "uncertain",
                        now() if result is not None else None,
                        json.dumps(result) if result is not None else None,
                        run_id,
                        runtime,
                    ),
                ).rowcount
                == 1
            )

    def interrupt_runs(self) -> None:
        """Call at app startup under the instance lease; never restore an approval."""
        with self._db(write=True) as db:
            db.execute(
                "UPDATE forge_runs SET status='interrupted',finished_at=? "
                "WHERE status IN ('proposed','approved')",
                (now(),),
            )
            db.execute("UPDATE forge_runs SET status='uncertain' WHERE status='launched'")

    def runs(self, *, run_id: str | None = None) -> list[dict]:
        with self._db() as db:
            if run_id is not None:
                rows = db.execute("SELECT * FROM forge_runs WHERE id=?", (run_id,))
            else:
                rows = db.execute(
                    """SELECT id,operation,entry,status FROM forge_runs
                       ORDER BY proposed_at DESC,id LIMIT 25"""
                )
            return [dict(row) for row in rows]

    def propose_change(self, workspace, path, action, turn=None) -> int:
        with self._db(write=True) as db:
            if (
                turn is not None
                and not db.execute(
                    "SELECT 1 FROM turns WHERE id=? AND session_id=? AND generation_id=? "
                    "AND finished_at IS NULL",
                    (turn.turn_id, turn.session_id, turn.generation_id),
                ).fetchone()
            ):
                raise ObsoleteGeneration("Workshop proposal belongs to an obsolete turn.")
            if db.execute("SELECT count(*) FROM workshop_changes").fetchone()[0] >= 512:
                raise StorageError("Workshop journal is full; use a new dedicated recipe store.")
            return db.execute(
                "INSERT INTO workshop_changes(workspace,path,action,generation_id,status,"
                "proposed_at) "
                "VALUES (?,?,?,?,'proposed',?)",
                (workspace, path, action, turn.generation_id if turn else None, now()),
            ).lastrowid

    def authorize_change(self, change: int, previous: str | None) -> None:
        with self._db(write=True) as db:
            self._require(
                db.execute(
                    "UPDATE workshop_changes SET status='executing', approved_at=?, previous=? "
                    "WHERE id=? AND status='proposed' AND (generation_id IS NULL OR EXISTS ("
                    "SELECT 1 FROM turns WHERE turns.generation_id=workshop_changes.generation_id "
                    "AND finished_at IS NULL))",
                    (now(), previous, change),
                )
            )

    def finish_change(self, change: int, status: str, after=None, execution_ms=None) -> None:
        with self._db(write=True) as db:
            earlier = "proposed" if status in {"denied", "cancelled"} else "executing"
            self._require(
                db.execute(
                    "UPDATE workshop_changes SET status=?, finished_at=?, after_fingerprint=?, "
                    "execution_ms=? "
                    "WHERE id=? AND status=?",
                    (status, now(), json.dumps(after), execution_ms, change, earlier),
                )
            )
            if status == "success":
                self._event(
                    db,
                    "first_workshop_change",
                    "First approved Workshop mutation.",
                    key="first_workshop_change",
                )

    def workshop_changes(self, workspace: str) -> list[dict]:
        with self._db() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT id,path,action,status,proposed_at,approved_at,finished_at, "
                    "execution_ms, (status='success' AND previous IS NOT NULL) AS recoverable "
                    "FROM workshop_changes WHERE workspace=? ORDER BY id DESC LIMIT 25",
                    (workspace,),
                )
            ]

    def recoverable_change(self, workspace: str, change: int) -> dict:
        with self._db() as db:
            row = db.execute(
                "SELECT path,previous,after_fingerprint FROM workshop_changes "
                "WHERE id=? AND workspace=? AND status='success' AND previous IS NOT NULL",
                (change, workspace),
            ).fetchone()
            if not row:
                raise StorageError("No recoverable edit for that ID in this workspace.")
            return dict(row)

    def propose_tools(self, turn: Generation, items) -> None:
        with self._db(write=True) as db:
            for item in items:
                self._record_tool(db, turn, item)

    def _record_tool(self, db, turn, item) -> None:
        at = now()
        cursor = db.execute(
            """INSERT INTO tool_calls(generation_id,call_id,name,arguments,status,result,
                   duration_ms,recorded_at,proposed_at,confirmation_ms,execution_ms)
                   SELECT generation_id,?,?,?,?,?,?,?,?,?,? FROM turns
                   WHERE id=? AND session_id=? AND generation_id=? AND status='interrupted'
                   AND finished_at IS NULL ON CONFLICT(generation_id,call_id) DO UPDATE SET
                   status=excluded.status, arguments=excluded.arguments, result=excluded.result,
                   duration_ms=excluded.duration_ms, recorded_at=excluded.recorded_at,
                   confirmation_ms=excluded.confirmation_ms, execution_ms=excluded.execution_ms
                   WHERE tool_calls.status='proposed' AND excluded.status<>'proposed'""",
            (
                item.id,
                item.name,
                json.dumps(item.arguments),
                item.status,
                json.dumps(item.result),
                item.duration_ms,
                at,
                at if item.status == "proposed" else None,
                item.confirmation_ms,
                item.execution_ms,
                turn.turn_id,
                turn.session_id,
                turn.generation_id,
            ),
        )
        if cursor.rowcount != 1:
            raise ObsoleteGeneration("Tool result belongs to an obsolete generation.")
        if item.status == "success" and item.name in {"system_info", "disk_info"}:
            db.execute(
                "INSERT INTO records(kind,title,body,recorded_at,source) "
                "VALUES ('system_inventory',?,?,?,?)",
                (
                    item.name,
                    json.dumps(item.result["untrusted_data"]),
                    at,
                    "Genesis First Tools",
                ),
            )
            self._event(
                db,
                "first_inventory",
                "First local system inventory recorded.",
                key="first_inventory",
            )

    def inventory(self) -> list[dict]:
        with self._db() as db:
            return [
                dict(row)
                for row in db.execute(
                    """SELECT * FROM records WHERE kind='system_inventory' AND id IN
                   (SELECT max(id) FROM records WHERE kind='system_inventory' GROUP BY title)
                   ORDER BY id DESC LIMIT 10"""
                )
            ]

    @staticmethod
    def _tool_calls(db, session_id: str) -> dict[str, list[dict]]:
        grouped: dict[str, list[dict]] = {}
        for row in db.execute(
            "SELECT tool_calls.* FROM tool_calls JOIN turns USING(generation_id) "
            "WHERE turns.session_id=? ORDER BY tool_calls.id",
            (session_id,),
        ):
            item = dict(row)
            for key in ("arguments", "result"):
                item[key] = json.loads(item[key])
            grouped.setdefault(item["generation_id"], []).append(item)
        return grouped
