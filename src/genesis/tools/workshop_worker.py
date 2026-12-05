"""Fixed Workshop filesystem worker. Its source runs inside Bubblewrap, never a proposal."""

import ctypes
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
from contextlib import ExitStack
from uuid import uuid4

CAP = 2048
MAX_ENTRIES = 256


class ExistingTarget(ValueError):
    pass


def mount(fd):
    with open(f"/proc/self/fdinfo/{fd}") as stream:
        return next(line for line in stream if line.startswith("mnt_id:"))


def fingerprint(info):
    return [
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_uid,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    ]


def digest(body):
    return hashlib.sha256(body.encode()).hexdigest()


def publish_new(parent, temporary, name):
    # Linux/glibc: no fallback to a check-then-replace or two simultaneously linked names.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(parent, os.fsencode(temporary), parent, os.fsencode(name), 1):  # RENAME_NOREPLACE
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def same_mount(expected, fd):
    if mount(fd) != expected:
        raise ValueError("mount boundary")


def open_dir(path, fd, stack):
    child = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
    stack.callback(os.close, child)
    info = os.fstat(child)
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError("unsafe directory ownership")
    return child


def inventory(root, expected):
    count = 0

    def scan(fd, depth):
        nonlocal count
        if depth > 12:
            raise ValueError("workspace depth exceeded")
        with os.scandir(fd) as entries:
            for entry in entries:
                count += 1
                if count > MAX_ENTRIES:
                    raise ValueError("workspace limit exceeded")
                if entry.name in {".git", ".hg", ".svn"}:
                    raise ValueError("repository inside workspace")
                if entry.is_dir(follow_symlinks=False):
                    with ExitStack() as stack:
                        child = open_dir(entry.name, fd, stack)
                        same_mount(expected, child)
                        scan(child, depth + 1)

    scan(root, 0)
    return count


def snapshot(parent, name, expected, edit):
    try:
        fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    except FileNotFoundError:
        if not edit:
            return None, ""
        raise
    try:
        info = os.fstat(fd)
        same_mount(expected, fd)
        if not edit:
            if stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode):
                raise ExistingTarget()
            raise ValueError("unsafe target")
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.getuid()
            or info.st_mode & 0o7133
            or info.st_size > CAP
        ):
            raise ValueError("unsafe target")
        with open(f"/proc/self/fd/{fd}", "rb", buffering=0) as stream:
            data = stream.read(CAP + 1)
        if len(data) > CAP or fingerprint(os.fstat(fd)) != fingerprint(info):
            raise ValueError("target changed")
        body = data.decode("utf-8")
        return [*fingerprint(info), digest(body)], body
    finally:
        os.close(fd)


def perform(root, request, commit):
    action, path = request["action"], request["path"]
    parts = path.split("/")
    if (
        action not in {"create_directory", "write_file", "edit_file"}
        or len(path) > 256
        or len(parts) > 12
        or not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_. -]{0,100}", p) for p in parts)
        or (
            action != "create_directory"
            and not parts[-1].endswith((".txt", ".md", ".rst", ".csv", ".py"))
        )
    ):
        raise ValueError("invalid request")
    text = request.get("text", "")
    if len(text.encode()) > CAP:
        raise ValueError("file limit exceeded")
    expected = mount(root)
    fcntl.flock(root, (fcntl.LOCK_EX if commit else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    count = inventory(root, expected)
    if count >= MAX_ENTRIES and action != "edit_file":
        raise ValueError("workspace full")
    edit = action == "edit_file"
    with ExitStack() as stack:

        def directory_fingerprint(fd):
            info = os.fstat(fd)
            return [info.st_dev, info.st_ino, info.st_ctime_ns]

        def locate():
            parent = root
            chain = [directory_fingerprint(root)]
            for part in parts[:-1]:
                parent = open_dir(part, parent, stack)
                same_mount(expected, parent)
                chain.append(directory_fingerprint(parent))
            return parent, chain

        parent, chain = locate()
        target, old = snapshot(parent, parts[-1], expected, edit)
        if not commit:
            return {"chain": chain, "target": target, "old": old}
        if chain != request["chain"] or target != request["target"]:
            raise ValueError("stale approval")
        filename = parts[-1]
        if action == "create_directory":
            if locate()[1] != chain:
                raise ValueError("stale approval")
            os.mkdir(filename, mode=0o700, dir_fd=parent)
        else:
            temporary = ".genesis-tmp-" + uuid4().hex
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(temporary, flags, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(text.encode())
                    stream.flush()
                    os.fsync(stream.fileno())
                # The staging file changes the immediate parent's ctime. Recheck ancestry
                # identities and the target before committing; same-UID races aren't atomic CAS.
                again, current = locate()
                if (
                    current[:-1] != chain[:-1]
                    or current[-1][:2] != chain[-1][:2]
                    or snapshot(again, filename, expected, edit)[0] != target
                ):
                    raise ValueError("stale approval")
                if edit:
                    os.replace(temporary, filename, src_dir_fd=parent, dst_dir_fd=parent)
                else:
                    publish_new(parent, temporary, filename)
            finally:
                try:
                    os.unlink(temporary, dir_fd=parent)
                except FileNotFoundError:
                    pass
        try:
            os.fsync(parent)
            after = (
                snapshot(parent, filename, expected, True)[0]
                if action != "create_directory"
                else None
            )
            if after is not None and after[-1] != digest(text):
                return {"uncertain": True}
        except (OSError, ValueError):
            return {"uncertain": True}
        return {"committed": True, "after": after}


if __name__ == "__main__":
    try:
        value = json.loads(sys.stdin.buffer.read(16385))
        with ExitStack() as handles:
            root = open_dir("/workspace", None, handles)
            if sys.argv[1] == "probe":
                inventory(root, mount(root))
                output = {"ready": True}
            else:
                output = perform(root, value, sys.argv[1] == "commit")
        print(json.dumps(output, ensure_ascii=False))
    except (ExistingTarget, FileExistsError):
        print('{"rejected":true,"reason":"exists"}')
    except (
        ValueError,
        KeyError,
        BlockingIOError,
        FileNotFoundError,
        NotADirectoryError,
    ):
        print('{"rejected":true}')
