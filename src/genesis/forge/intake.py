"""Local read-only snapshot preparation. Not connected to the agent or runner."""

import os
import stat
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from types import MappingProxyType

from genesis.forge.plan import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_TOTAL_BYTES,
    Manifest,
    Operation,
    manifest,
    source_path,
)
from genesis.tools.workspace import Workspace


@dataclass(frozen=True, slots=True)
class Snapshot:
    manifest: Manifest
    sources: Mapping[str, bytes]


def fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_uid,
        info.st_nlink,
        info.st_size,
        info.st_ctime_ns,
        info.st_mtime_ns,
    )


def pin(root: int, name: str, device: int, stack: ExitStack) -> tuple[int, tuple]:
    parent = root
    components = name.split("/")
    chain = []
    for index, part in enumerate(components):
        directory = index < len(components) - 1
        flags = os.O_PATH | os.O_NOFOLLOW | (os.O_DIRECTORY if directory else 0)
        parent = os.open(part, flags, dir_fd=parent)
        stack.callback(os.close, parent)
        info = os.fstat(parent)
        if info.st_dev != device or info.st_uid != os.getuid():
            raise ValueError("Source crossed a filesystem or ownership boundary")
        if directory:
            chain.append((info.st_dev, info.st_ino))
        else:
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Source must be a regular, single-link file")
            if info.st_size > MAX_FILE_BYTES:
                raise ValueError("Source file too large")
            chain.append(fingerprint(info))
    return parent, tuple(chain)


def read_pinned(handle: int, expected: tuple[int, ...]) -> bytes:
    # O_PATH inspects a special file without opening it for I/O. This trusted
    # procfs reference opens the already-validated inode, never the source name.
    fd = os.open(f"/proc/self/fd/{handle}", os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if fingerprint(os.fstat(fd)) != expected:
            raise ValueError("Source changed before read")
        body = stream.read(MAX_FILE_BYTES + 1)
        if len(body) != expected[5] or fingerprint(os.fstat(fd)) != expected:
            raise ValueError("Source changed during read")
        return body


def collect(
    workspace: Workspace, operation: Operation, entry: str, paths: Sequence[str]
) -> Snapshot:
    """Collect explicit paths once; approval must display the resulting exact bytes."""
    if not 1 <= len(paths) <= MAX_FILES:
        raise ValueError("Invalid source count")
    names = tuple(paths)
    if not all(map(source_path, names)) or len(set(names)) != len(names) or entry not in names:
        raise ValueError("Invalid source paths or entry")
    bodies = {}
    pinned = {}
    with ExitStack() as stack:
        root = workspace._open_root()
        stack.callback(os.close, root)
        identity = workspace._identity(root)
        if identity != workspace.identity:
            raise ValueError("Workspace identity changed")
        total = 0
        for name in names:
            handle, chain = pin(root, name, identity[0], stack)
            bodies[name] = read_pinned(handle, chain[-1])
            pinned[name] = chain
            total += len(bodies[name])
            if total > MAX_TOTAL_BYTES:
                raise ValueError("Source set byte limit exceeded")
        current = workspace._open_root()
        stack.callback(os.close, current)
        if workspace._identity(current) != identity:
            raise ValueError("Workspace replaced during collection")
        for name in names:
            with ExitStack() as check:
                handle, chain = pin(current, name, identity[0], check)
                if chain != pinned[name] or read_pinned(handle, chain[-1]) != bodies[name]:
                    raise ValueError("Source replaced during collection")
    return Snapshot(manifest(operation, entry, bodies), MappingProxyType(bodies))
