"""Bind a local preview to a lab execution. Not a Genesis activation interface."""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from threading import Lock

from genesis.forge.intake import Snapshot, collect
from genesis.forge.plan import Operation, manifest
from genesis.forge.sandbox import OUTPUT_CAP, ResourceProfile, run
from genesis.tools.workspace import Workspace


@dataclass(frozen=True, slots=True)
class Prepared:
    snapshot: Snapshot
    runtime: str
    resources: ResourceProfile

    @property
    def digest(self) -> str:
        content = {
            "schema": "genesis-forge-local-preview-v1",
            "manifest": asdict(self.snapshot.manifest),
            "runtime_sha256": self.runtime,
            "resources": asdict(self.resources),
            "arguments": [],
            "fixed": {
                "network": "denied",
                "pids": 8,
                "swap_bytes": 0,
                "scratch_bytes": 1048576,
                "output_per_stream": OUTPUT_CAP,
                "max_open_files": 32,
            },
        }
        return hashlib.sha256(json.dumps(content, sort_keys=True).encode("ascii")).hexdigest()


def prepare(
    workspace: Workspace,
    operation: Operation,
    entry: str,
    paths,
    *,
    reviewed_runtime: str,
    resources: ResourceProfile,
) -> Prepared:
    if not re.fullmatch(r"[0-9a-f]{64}", reviewed_runtime):
        raise ValueError("Missing reviewed runtime fingerprint")
    return Prepared(collect(workspace, operation, entry, paths), reviewed_runtime, resources)


class LocalApproval:
    """In-memory permission for one dispatch, issued by a trusted local caller."""

    def __init__(self, preview: Prepared, displayed_digest: str):
        if displayed_digest != preview.digest:
            raise ValueError("Approval does not match the execution preview")
        self._preview: Prepared | None = preview
        self._lock = Lock()

    def consume(self, preview: Prepared) -> None:
        with self._lock:
            if self._preview is None:
                raise ValueError("Execution approval already used")
            if self._preview is not preview:
                raise ValueError("Approval does not match the execution preview")
            self._preview = None


def execute_approved(prepared: Prepared, approval: LocalApproval, *, cancel=lambda: False) -> dict:
    """Spend the local approval before any attempt, even if dispatch fails."""
    approval.consume(prepared)
    plan = prepared.snapshot.manifest
    sources = dict(prepared.snapshot.sources)
    if manifest(plan.operation, plan.entry, sources) != plan:
        raise ValueError("Snapshot bytes do not match the approved manifest")
    return run(
        plan,
        sources,
        expected_runtime=prepared.runtime,
        resources=prepared.resources,
        cancel=cancel,
    )
