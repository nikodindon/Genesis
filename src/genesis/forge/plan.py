"""Pure description of exact proposed inputs. No file I/O, approval or execution."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from genesis.tools.schema import workspace_path

MAX_FILES = 8
MAX_FILE_BYTES = 2048
MAX_TOTAL_BYTES = 8192
_COMPONENT = r"[a-zA-Z_][a-zA-Z_0-9]{0,47}"
_PYTHON_PATH = re.compile(rf"(?:{_COMPONENT}/){{0,3}}{_COMPONENT}\.py")


class Operation(StrEnum):
    CHECK = "check_python"
    RUN = "run_python"
    TEST = "run_tests"


@dataclass(frozen=True, slots=True)
class SourceDigest:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Manifest:
    operation: Operation
    entry: str
    files: tuple[SourceDigest, ...]
    sha256: str


def source_path(path: str) -> bool:
    return isinstance(path, str) and bool(_PYTHON_PATH.fullmatch(path)) and workspace_path(path)


def manifest(operation: Operation, entry: str, inputs: Mapping[str, bytes]) -> Manifest:
    """Describe literal, already-collected bytes. A match is not an approval.

    A future loader must independently pin paths, reject links/replacements and
    supply an immutable staged copy. This contract does not authenticate a loader.
    """
    operation = Operation(operation)
    if not 1 <= len(inputs) <= MAX_FILES or entry not in inputs:
        raise ValueError("An explicit bounded source set must include the entry file")
    total = 0
    files = []
    for path, body in inputs.items():
        if not source_path(path):
            raise ValueError("Invalid Python source path")
        if type(body) is not bytes or len(body) > MAX_FILE_BYTES:
            raise ValueError("Expected bounded, immutable source bytes")
        total += len(body)
        if total > MAX_TOTAL_BYTES:
            raise ValueError("Source set byte limit exceeded")
        body.decode("utf-8", errors="strict")  # Keep a versioned, text-only input contract.
        if b"\x00" in body:
            raise ValueError("NUL is not a Python source text byte")
        files.append(SourceDigest(path, len(body), hashlib.sha256(body).hexdigest()))
    files.sort(key=lambda file: file.path)
    payload = json.dumps(
        [
            "genesis-forge-source-v1",
            operation,
            entry,
            [[file.path, file.size, file.sha256] for file in files],
        ],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")
    return Manifest(operation, entry, tuple(files), hashlib.sha256(payload).hexdigest())
