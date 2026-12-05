"""Local-only Workshop proposals, approval binding and recovery."""

import asyncio
import difflib
import hashlib
import json
import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from genesis.memory.privacy import redact
from genesis.presentation import terminal_text
from genesis.tools.registry import MUTATIONS
from genesis.tools.schema import workspace_path
from genesis.tools.workspace import Workspace, WorkspaceUnavailable

WORKER = Path(__file__).with_name("workshop_worker.py")
MAX_BYTES = 2048


class ProposalRejected(ValueError):
    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def safe_text(text: str) -> bool:
    return (
        len(text.encode()) <= MAX_BYTES
        and redact(terminal_text(text)) == text
        and not any(unicodedata.category(char) in {"Cf", "Zl", "Zp"} for char in text)
    )


@dataclass(frozen=True)
class Proposal:
    action: str
    path: str
    text: str
    old: str
    chain: tuple[tuple, ...]
    target: tuple | None

    def preview(self) -> str:
        if self.action == "create_directory":
            return "Create an empty directory (0700)."
        if self.action == "write_file":
            return f"New UTF-8 file (0600), {len(self.text.encode())} bytes:\n\n{self.text}"
        diff = "\n".join(
            difflib.unified_diff(
                self.old.split("\n"),
                self.text.split("\n"),
                fromfile="current",
                tofile="proposed",
                lineterm="",
            )
        )
        return "Save old text in private SQLite, then replace the file (0600).\n\n" + diff


class Workshop:
    def __init__(self, path: Path, forbidden: tuple[Path, ...]):
        if (
            os.getuid() == 0
            or not path.is_absolute()
            or not str(path).isprintable()
            or not safe_text(str(path))
        ):
            raise ValueError("Choose an absolute private workspace as a non-root user")
        if any(
            path.is_relative_to(Path(p))
            for p in ("/usr", "/lib", "/lib64", "/dev", "/sys", "/proc")
        ):
            raise ValueError("System trees cannot contain a Workshop workspace")
        # Also reject checkouts other than the one the application is running from.
        if any(
            (parent / marker).exists()
            for parent in (path, *path.parents)
            for marker in (".git", ".hg", ".svn")
        ):
            raise ValueError("A repository is not a Workshop workspace")
        self.workspace = Workspace(path, forbidden, python_text=True)
        self.key = f"{path}:{self.workspace.identity[0]}:{self.workspace.identity[1]}"
        self._program = WORKER.read_text(encoding="utf-8")

    async def probe(self) -> None:
        if not (await self._invoke("probe", {})).get("ready"):
            raise ValueError("Workshop workspace rejected")

    async def _invoke(self, mode: str, values: dict) -> dict:
        async with asyncio.timeout(5):
            return await self.workspace._sandbox(
                self._program,
                (mode,),
                payload=json.dumps(values).encode(),
                writable=mode == "commit",
            )

    async def prepare(
        self,
        action: str,
        path: str,
        text: str = "",
        *,
        expected: str = "",
        restore_target: list | None = None,
    ) -> Proposal:
        if (
            action not in MUTATIONS
            or not workspace_path(path)
            or path == "."
            or not safe_text(text)
        ):
            raise ValueError("Invalid or sensitive proposal")
        try:
            observed = await self._invoke("preview", {"action": action, "path": path})
        except (OSError, ValueError, TimeoutError) as error:
            raise ProposalRejected("confinement") from error
        if observed.get("rejected"):
            raise ProposalRejected(observed.get("reason", "conflict"))
        old, target = observed["old"], observed["target"]
        if not safe_text(old) or (
            action == "edit_file"
            and (
                old == text
                or (restore_target is not None and target != restore_target)
                or (expected and sha(old) != expected)
            )
        ):
            raise ValueError("Stale, unchanged or sensitive file")
        return Proposal(
            action,
            path,
            text,
            old,
            tuple(map(tuple, observed["chain"])),
            tuple(target) if target is not None else None,
        )

    async def commit(self, proposal: Proposal) -> dict:
        return await self._invoke(
            "commit",
            {
                "action": proposal.action,
                "path": proposal.path,
                "text": proposal.text,
                "target": proposal.target,
                "chain": proposal.chain,
            },
        )

    async def prepare_restore(self, store, change: int) -> Proposal:
        row = await asyncio.to_thread(store.recoverable_change, self.key, change)
        return await self.prepare(
            "edit_file",
            row["path"],
            row["previous"],
            restore_target=json.loads(row["after_fingerprint"]),
        )


async def apply_change(workshop, store, proposal, confirm, *, turn=None, restore=False) -> str:
    async def settle(task):
        # Repeated Ctrl+C (or an overlapping turn deadline) must not cancel the
        # journal/commit task while the caller waits for the durable outcome.
        interrupted = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                interrupted = True
        return task.result(), interrupted

    async def durable(fn, *args):
        _, interrupted = await settle(asyncio.create_task(asyncio.to_thread(fn, *args)))
        if interrupted:
            raise asyncio.CancelledError

    created = asyncio.create_task(
        asyncio.to_thread(
            store.propose_change,
            workshop.key,
            proposal.path,
            "restore" if restore else proposal.action,
            turn,
        )
    )
    change, interrupted = await settle(created)
    if interrupted:
        await durable(store.finish_change, change, "cancelled")
        raise asyncio.CancelledError
    try:
        allowed = await confirm(
            "mutation",
            "restore" if restore else proposal.action,
            {
                "workspace": str(workshop.workspace.path),
                "path": proposal.path,
                "preview": proposal.preview(),
            },
        )
        await asyncio.sleep(0)
    except asyncio.CancelledError:
        await durable(store.finish_change, change, "cancelled")
        raise
    if not allowed:
        await durable(store.finish_change, change, "denied")
        return "denied"

    async def execute():
        await asyncio.to_thread(
            store.authorize_change, change, proposal.old if proposal.target is not None else None
        )
        start = perf_counter()
        try:
            result = await workshop.commit(proposal)
        except WorkspaceUnavailable:
            result = {"rejected": True, "reason": "confinement"}
        except (OSError, ValueError, TimeoutError):
            result = {}
        status = (
            "success"
            if result.get("committed")
            else result.get("reason", "conflict")
            if result.get("rejected")
            else "uncertain"
        )
        await asyncio.to_thread(
            store.finish_change,
            change,
            status,
            result.get("after"),
            round((perf_counter() - start) * 1000),
        )
        return status

    status, interrupted = await settle(asyncio.create_task(execute()))
    if interrupted:
        raise asyncio.CancelledError
    return status
