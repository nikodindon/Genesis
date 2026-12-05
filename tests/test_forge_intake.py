import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from genesis.forge import intake
from genesis.forge.plan import Operation, manifest
from genesis.tools.workspace import Workspace


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "approved"
    root.mkdir(mode=0o700)
    # The test exercises descriptor handling only, not Workshop or Forge execution.
    local = SimpleNamespace(path=root, _identity=Workspace._identity)
    local._open_root = lambda: Workspace._open_root(local)
    info = root.stat()
    local.identity = (info.st_dev, info.st_ino)
    return local


def collect(workspace, *names):
    return intake.collect(workspace, Operation.RUN, "main.py", names)


def test_snapshot_is_immutable_and_binds_dependency(workspace):
    (workspace.path / "main.py").write_bytes(b"import helper\n")
    dep = workspace.path / "helper.py"
    dep.write_bytes(b"answer = 42\n")
    result = collect(workspace, "main.py", "helper.py")
    dep.write_bytes(b"answer = 99\n")
    assert result.sources["helper.py"] == b"answer = 42\n"
    assert result.manifest == manifest(Operation.RUN, "main.py", result.sources)
    assert result.manifest != collect(workspace, "main.py", "helper.py").manifest
    with pytest.raises(TypeError):
        result.sources["helper.py"] = b""


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "directory", "large"])
def test_refuses_unsafe_source(workspace, tmp_path, kind):
    path = workspace.path / "main.py"
    outside = tmp_path / "outside.py"
    outside.write_bytes(b"pass\n")
    if kind == "symlink":
        path.symlink_to(outside)
    elif kind == "hardlink":
        os.link(outside, path)
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "directory":
        path.mkdir()
    else:
        path.write_bytes(b" " * (intake.MAX_FILE_BYTES + 1))
    with pytest.raises((ValueError, OSError)):
        collect(workspace, "main.py")


@pytest.mark.parametrize(
    "names",
    [
        ("../main.py",),
        ("/main.py",),
        ("main.py", "main.py"),
        ("main.py", *[f"dep{i}.py" for i in range(8)]),
    ],
)
def test_refuses_paths_before_open(workspace, names):
    workspace._open_root = lambda: pytest.fail("Unsafe path reached the filesystem")
    with pytest.raises(ValueError):
        collect(workspace, *names)


def test_refuses_root_replacement(workspace):
    workspace.path.rename(workspace.path.with_name("old"))
    workspace.path.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="identity changed"):
        collect(workspace, "main.py")


@pytest.mark.parametrize("replace_directory", [False, True])
def test_refuses_concurrent_changes(workspace, monkeypatch, replace_directory):
    (workspace.path / "main.py").write_bytes(b"pass\n")
    sub = workspace.path / "sub"
    sub.mkdir()
    (sub / "lib.py").write_bytes(b"x = 0\n")
    original = intake.read_pinned

    def read(fd, expected):
        body = original(fd, expected)
        if body == b"x = 0\n":
            if replace_directory:
                sub.rename(sub.with_name("previous"))
                sub.mkdir()
            (sub / "lib.py").write_bytes(b"x = 1\n")
        return body

    monkeypatch.setattr(intake, "read_pinned", read)
    with pytest.raises(ValueError, match="replaced during collection"):
        collect(workspace, "main.py", "sub/lib.py")


def test_refuses_symlinked_directory(workspace, tmp_path):
    (workspace.path / "main.py").write_bytes(b"pass\n")
    (workspace.path / "sub").symlink_to(Path(tmp_path), target_is_directory=True)
    with pytest.raises(OSError):
        collect(workspace, "main.py", "sub/lib.py")
