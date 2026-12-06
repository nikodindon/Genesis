"""Bounded local Forge protocol. The account owning the socket is trusted."""

import base64
import json
import os
import re
import select
import socket
import stat
import struct
import time
import uuid
from pathlib import Path

from genesis.forge.plan import MAX_FILES, MAX_TOTAL_BYTES
from genesis.forge.prepared import LocalApproval, Prepared

VERSION = 1
PACKET_LIMIT = 128 * 1024
PEER = struct.Struct("3i")


def send(connection: socket.socket, payload: dict) -> None:
    packet = json.dumps({"v": VERSION, **payload}, ensure_ascii=True).encode("ascii")
    if len(packet) > PACKET_LIMIT or connection.send(packet) != len(packet):
        raise ValueError("Invalid Forge packet size")


def receive(connection: socket.socket) -> dict:
    packet, _, flags, _ = connection.recvmsg(PACKET_LIMIT)
    if not packet or flags & socket.MSG_TRUNC:
        raise ValueError("Missing or oversized Forge packet")
    data = json.loads(packet)
    if not isinstance(data, dict) or type(data.get("v")) is not int or data.pop("v") != VERSION:
        raise ValueError("Incompatible Forge protocol")
    return data


def peer_uid(connection: socket.socket) -> int:
    return PEER.unpack(connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, PEER.size))[1]


def private_directory(path: Path, uid: int) -> None:
    info = path.lstat()
    if (
        path.resolve() != path
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != uid
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError("Forge directory must be private")


def valid_id(run_id) -> bool:
    return isinstance(run_id, str) and bool(re.fullmatch(r"[a-f0-9]{32}", run_id))


def decode_sources(sources) -> dict[str, bytes]:
    if not isinstance(sources, dict) or not 1 <= len(sources) <= MAX_FILES:
        raise ValueError("Invalid Forge source list")
    result = {}
    total = 0
    for path, body in sources.items():
        if not isinstance(body, str) or len(body) > 2732:  # Base64 for at most 2 KiB.
            raise ValueError("Invalid encoded source")
        result[path] = base64.b64decode(body, validate=True)
        total += len(result[path])
        if total > MAX_TOTAL_BYTES:
            raise ValueError("Encoded source budget exceeded")
    return result


class Client:
    def __init__(self, path: Path, runtime: str):
        self.path = path
        if not re.fullmatch(r"[a-f0-9]{64}", runtime):
            raise ValueError("A locally reviewed runtime is required")
        self.runtime = runtime

    def request(self, payload: dict, *, cancel=lambda: False) -> dict:
        uid = os.getuid()
        private_directory(self.path.parent, uid)
        info = self.path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid or info.st_mode & 0o177:
            raise ValueError("Unexpected Forge socket ownership or permissions")
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as connection:
            connection.settimeout(1)
            connection.connect(str(self.path))
            if peer_uid(connection) != uid:
                raise ValueError("Unexpected Forge supervisor account")
            send(connection, {**payload, "runtime": self.runtime})
            deadline = time.monotonic() + 14
            while time.monotonic() < deadline:
                if cancel():
                    # EOF is cancellation for the active run. Reconcile by ID.
                    return {"status": "uncertain", "reason": "cancel_requested"}
                if select.select([connection], [], [], 0.05)[0]:
                    return receive(connection)
        raise TimeoutError("Forge response not confirmed")

    def available(self) -> bool:
        try:
            return self.request({"op": "status"}) == {"status": "ready"}
        except (OSError, ValueError):
            return False

    def receipt(self, run_id: str) -> dict:
        return self.request({"op": "receipt", "id": run_id})

    def execute(
        self, preview: Prepared, approval: LocalApproval, run_id: str, *, cancel=lambda: False
    ) -> dict:
        approval.consume(preview)
        if not valid_id(run_id) or preview.runtime != self.runtime:
            raise ValueError("Invalid run ID or unreviewed runtime")
        plan = preview.snapshot.manifest
        return self.request(
            {
                "op": "run",
                "id": run_id,
                "digest": preview.digest,
                "operation": plan.operation.value,
                "entry": plan.entry,
                "sources": {
                    name: base64.b64encode(body).decode("ascii")
                    for name, body in preview.snapshot.sources.items()
                },
            },
            cancel=cancel,
        )

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex
