"""Read-only Bubblewrap worker, with no Genesis data or credential mounts."""

import asyncio
import json
import os
import stat
import sys
from contextlib import suppress
from pathlib import Path

from genesis.tools.schema import workspace_path

_SYSTEM_MOUNTS = (Path("/usr"), Path("/lib"), Path("/lib64"))

_WORKER = r"""
import json, os, stat, sys

def mount(fd):
    with open(f"/proc/self/fdinfo/{fd}") as f:
        return next(line for line in f if line.startswith("mnt_id:"))

def walk(fd, parts, flags):
    expected = mount(fd)
    for i, part in enumerate(parts):
        next_fd = os.open(part, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW |
                          (flags if i == len(parts)-1 else os.O_DIRECTORY), dir_fd=fd)
        os.close(fd)
        fd = next_fd
        if mount(fd) != expected:
            raise OSError("mount boundary")
    return fd

def safe(name):
    import re
    return (re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_. -]{0,100}", name)
            and not re.search(r"secret|credential|token|password|private|api[_-]?key", name, re.I))

try:
    action, path, python_text = sys.argv[1:]
    parts = [] if path == '.' else path.split('/')
    if not all(safe(part) for part in parts):
        raise ValueError()
    root = os.open('/workspace', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    if action == 'list_files':
        fd = walk(root, parts, os.O_DIRECTORY)
        entries = []
        bounded = False
        with os.scandir(fd) as directory:
            for i, item in enumerate(directory):
                if i >= 512 or len(entries) >= 24:
                    bounded = True
                    break
                if safe(item.name) and not item.is_symlink():
                    info = item.stat(follow_symlinks=False)
                    regular = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    if stat.S_ISDIR(info.st_mode) or regular:
                        entries.append(item.name)
        result = {'entries': sorted(entries), 'truncated': bounded}
    elif action == 'read_file' and parts and parts[-1].lower().endswith(
        ('.txt', '.md', '.rst', '.csv') + (('.py',) if python_text == 'yes' else ())
    ):
        fd = walk(root, parts, os.O_PATH)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError()
        with open(f'/proc/self/fd/{fd}', 'rb', buffering=0) as stream:
            data = stream.read(2049)
        text = data[:2048].decode('utf-8', errors=('ignore' if len(data) > 2048 else 'strict'))
        if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
            raise ValueError()
        result = {'text': text, 'truncated': len(data) > 2048}
    else:
        raise ValueError()
    print(json.dumps(result, ensure_ascii=False))
except (OSError, ValueError, UnicodeError, StopIteration):
    sys.exit(2)
"""


class WorkspaceUnavailable(ValueError):
    """The worker was not launched."""


class Workspace:
    def __init__(self, path: Path, forbidden: tuple[Path, ...], *, python_text: bool = False):
        self.path = path.absolute()
        self.python_text = python_text
        protected = tuple(root.resolve() for root in forbidden)
        mounted = tuple(root.resolve() for root in _SYSTEM_MOUNTS)
        if (
            not sys.platform.startswith("linux")
            or not Path("/usr/bin/bwrap").is_file()
            or self.path.resolve() != self.path
            or any(p.startswith(".") for p in self.path.parts)
            or self.path in {Path("/"), Path.home().resolve()}
            or any(self.path.is_relative_to(p) or p.is_relative_to(self.path) for p in protected)
            or any(p.is_relative_to(root) for p in protected for root in mounted)
        ):
            raise ValueError("Workspace overlaps protected data or cannot be isolated")
        fd = self._open_root()
        try:
            self.identity = self._identity(fd)
        finally:
            os.close(fd)

    def _open_root(self) -> int:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open("/", flags)
        try:
            for part in self.path.parts[1:]:
                next_fd = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            return fd
        except BaseException:
            os.close(fd)
            raise

    @staticmethod
    def _identity(fd: int) -> tuple[int, int]:
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Workspace must be private and owner-only")
        return info.st_dev, info.st_ino

    async def execute(self, name: str, path: str) -> dict:
        if len(path) > 256 or not workspace_path(path):
            raise ValueError("Invalid workspace path")
        return await self._sandbox(_WORKER, (name, path, "yes" if self.python_text else "no"))

    async def _sandbox(
        self,
        program: str,
        arguments: tuple[str, ...] = (),
        *,
        payload: bytes | None = None,
        writable: bool = False,
    ) -> dict:
        try:
            fd = self._open_root()
        except OSError as error:
            raise WorkspaceUnavailable("Workspace root unavailable") from error
        try:
            try:
                if self._identity(fd) != self.identity:
                    raise ValueError("Workspace identity changed")
            except (OSError, ValueError) as error:
                raise WorkspaceUnavailable("Workspace identity check failed") from error
            args = [
                "/usr/bin/bwrap",
                "--unshare-all",
                "--die-with-parent",
                "--new-session",
                "--cap-drop",
                "ALL",
                "--clearenv",
                "--ro-bind",
                "/usr",
                "/usr",
            ]
            for library in _SYSTEM_MOUNTS[1:]:
                if library.exists():
                    args += ["--ro-bind", str(library), str(library)]
            args += [
                "--bind" if writable else "--ro-bind",
                f"/proc/self/fd/{fd}",
                "/workspace",
                "--proc",
                "/proc",
                "--chdir",
                "/workspace",
                "--",
                "/usr/bin/python3",
                "-I",
                "-S",
                "-X",
                "utf8",
                "-c",
                program,
                *arguments,
            ]
            spawn = asyncio.create_task(
                asyncio.create_subprocess_exec(
                    *args,
                    pass_fds=(fd,),
                    env={},
                    stdin=asyncio.subprocess.PIPE
                    if payload is not None
                    else asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
            )
            try:
                proc = await asyncio.shield(spawn)
            except OSError as error:
                raise WorkspaceUnavailable("Could not launch Bubblewrap") from error
            except asyncio.CancelledError:
                with suppress(OSError):
                    await self._stop(await spawn)
                raise
        finally:
            os.close(fd)
        try:
            if payload is not None:
                proc.stdin.write(payload)
                await proc.stdin.drain()
                proc.stdin.close()
            chunks = bytearray()
            while chunk := await proc.stdout.read(4096):
                chunks.extend(chunk)
                if len(chunks) > 8192:
                    raise ValueError("Workspace worker output limit exceeded")
            if await proc.wait():
                raise ValueError("Path denied, or workspace sandbox unavailable")
            return json.loads(chunks)
        finally:
            await self._stop(proc)

    @staticmethod
    async def _stop(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            # Drain the bounded pipe so Process.wait cannot hang on an open transport.
            while await proc.stdout.read(4096):
                pass
            await proc.wait()
