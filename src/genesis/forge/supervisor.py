"""Single-dispatch Unix endpoint for the disposable lab supervisor."""

import json
import os
import select
import socket
import sqlite3
from pathlib import Path
from types import MappingProxyType

from genesis.forge.intake import Snapshot
from genesis.forge.link import decode_sources, peer_uid, private_directory, receive, send, valid_id
from genesis.forge.plan import Operation, manifest
from genesis.forge.prepared import LocalApproval, Prepared, execute_approved
from genesis.forge.sandbox import DEVELOPMENT, require_lab, runtime_profile

MAX_RECEIPTS = 128


class Supervisor:
    def __init__(self, path: Path, database: Path, runtime: str):
        require_lab()
        private_directory(path.parent, os.getuid())
        private_directory(database.parent, os.getuid())
        self.path = path
        self.runtime = runtime
        self.db = sqlite3.connect(database)
        try:
            with self.db:
                self.db.execute(
                    """CREATE TABLE IF NOT EXISTS receipts (
                       id TEXT PRIMARY KEY, digest TEXT NOT NULL, result TEXT NOT NULL
                    )"""
                )
                # Restart cannot establish a result from a previously spent ticket.
                self.db.execute(
                    "UPDATE receipts SET result=? WHERE result=?",
                    (json.dumps({"status": "uncertain"}), json.dumps({"status": "running"})),
                )
        except BaseException:
            self.db.close()
            raise

    def dispatch(self, query: dict, disconnected) -> dict:
        op = query.get("op")
        if query.get("runtime") != self.runtime:
            return {"status": "sandbox_unavailable"}
        if op == "status":
            require_lab()
            return {
                "status": "ready"
                if runtime_profile()["sha256"] == self.runtime
                else "sandbox_unavailable"
            }
        run_id = query.get("id")
        if not valid_id(run_id):
            raise ValueError("Invalid run ID")
        row = self.db.execute(
            "SELECT digest, result FROM receipts WHERE id=?", (run_id,)
        ).fetchone()
        if op == "receipt":
            return json.loads(row[1]) if row else {"status": "unknown"}
        if op != "run" or set(query) != {
            "op",
            "runtime",
            "id",
            "digest",
            "operation",
            "entry",
            "sources",
        }:
            raise ValueError("Unsupported Forge request")
        if row:
            return {"status": "already_consumed"}
        sources = decode_sources(query["sources"])
        operation = Operation(query["operation"])
        plan = manifest(operation, query["entry"], sources)
        preview = Prepared(Snapshot(plan, MappingProxyType(sources)), self.runtime, DEVELOPMENT)
        approval = LocalApproval(preview, query["digest"])
        if self.db.execute("SELECT count(*) FROM receipts").fetchone()[0] >= MAX_RECEIPTS:
            return {"status": "sandbox_unavailable", "reason": "receipt_limit"}
        with self.db:
            self.db.execute(
                "INSERT INTO receipts VALUES (?,?,?)",
                (
                    run_id,
                    preview.digest,
                    json.dumps({"status": "running"}),
                ),
            )
        try:
            if disconnected():
                result = {"status": "cancelled", "cleanup": "not_started"}
            else:
                result = execute_approved(preview, approval, cancel=disconnected)
        except (RuntimeError, OSError, ValueError):
            # A raised launch/cleanup exception does not prove that nothing ran.
            result = {"status": "uncertain"}
        if result["status"] == "success" and result.get("cleanup") != "cgroup_removed":
            result = {"status": "uncertain"}
        with self.db:
            self.db.execute("UPDATE receipts SET result=? WHERE id=?", (json.dumps(result), run_id))
        return result

    def handle(self, connection: socket.socket) -> None:
        if peer_uid(connection) != os.getuid():
            return
        connection.settimeout(1)
        try:
            query = receive(connection)
            # One request per connection. EOF or further traffic cancels the run.
            response = self.dispatch(query, lambda: bool(select.select([connection], [], [], 0)[0]))
        except (OSError, ValueError, TypeError, RecursionError):
            response = {"status": "invalid_request"}
        try:
            send(connection, response)
        except OSError:
            pass  # The committed receipt is authoritative after lost delivery.

    def serve(self, stop) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
            listener.bind(str(self.path))
            self.path.chmod(0o600)
            try:
                listener.listen(2)
                listener.settimeout(0.1)
                while not stop():
                    try:
                        connection, _ = listener.accept()
                    except TimeoutError:
                        continue
                    with connection:
                        self.handle(connection)
            finally:
                self.path.unlink()
