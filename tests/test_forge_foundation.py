import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from textual.widgets import Input, Static

from genesis.app import GenesisApp
from genesis.forge import DISABLED_MESSAGE
from genesis.forge.plan import Operation, manifest
from genesis.forge.preflight import inspect
from genesis.preferences import Preferences
from genesis.providers.base import ToolCall
from genesis.providers.setup import Providers
from genesis.tools.agent import Agent
from genesis.tools.executor import Executor
from genesis.tools.policy import Policy


def test_manifest_binds_exact_bytes_entry_path_operation_and_dependencies():
    body = b"print('Hello')\n"
    inputs = {"main.py": body, "pkg/lib.py": b"# dependency\n"}
    original = manifest(Operation.RUN, "main.py", inputs)
    assert original == manifest(Operation.RUN, "main.py", dict(reversed(list(inputs.items()))))
    assert original.files[0].sha256 == hashlib.sha256(body).hexdigest()
    assert original.sha256 != manifest(Operation.CHECK, "main.py", inputs).sha256
    assert original.sha256 != manifest(Operation.RUN, "pkg/lib.py", inputs).sha256
    for changed in ({"main.py": body + b"\n"}, {"pkg/lib.py": b"# changed\n"}):
        assert original.sha256 != manifest(Operation.RUN, "main.py", inputs | changed).sha256
    assert "print" not in repr(original)


@pytest.mark.parametrize(
    "path",
    [
        "../main.py",
        "/main.py",
        "a/../main.py",
        "secret.py",
        "a//main.py",
        "main.sh",
        "a\\main.py",
        "a/b/c/d/main.py",
    ],
)
def test_manifest_path_contract(path):
    with pytest.raises(ValueError):
        manifest(Operation.RUN, path, {path: b""})


@pytest.mark.parametrize(
    "inputs",
    [
        {"other.py": b""},
        {"main.py": b"a" * 2049},
        {"main.py": b"\xff"},
        {"main.py": b"\x00"},
        {"main.py": bytearray()},
        {"main.py": b"\n", **{f"file{i}.py": b"" for i in range(8)}},
        {"main.py": b"\n", **{f"file{i}.py": b"a" * 2048 for i in range(4)}},
    ],
)
def test_manifest_rejects_missing_entry_non_text_and_excess_input(inputs):
    with pytest.raises(ValueError):
        manifest(Operation.RUN, "main.py", inputs)


def test_preflight_hints_never_qualify_forge(tmp_path):
    proc = tmp_path / "proc"
    group = tmp_path / "cgroup" / "unit"
    group.mkdir(parents=True)
    (proc / "self/ns").mkdir(parents=True)
    (proc / "self/ns/net").touch()
    (proc / "self/status").write_text("NoNewPrivs:\t1\nSeccomp:\t2\nCapEff:\t000\n")
    (proc / "self/cgroup").write_text("0::/unit\n")
    for name in ("cgroup.type", "cgroup.kill", "cgroup.controllers", "cgroup.subtree_control"):
        (group / name).write_text("cpu memory pids\n")
    report = inspect(proc, group.parent)
    assert report["forge"] == "disabled" and report["qualification"] == "not_run"
    assert all(report["cgroup_v2"]["subtree_controllers_enabled"].values())
    assert report["cgroup_v2"]["cgroup_kill_present_here"]
    assert report["calling_process"]["NoNewPrivs"] == "1"
    assert "unit" not in json.dumps(report)
    (proc / "self/cgroup").write_text("0::/../unit\n")
    assert not inspect(proc, group.parent)["cgroup_v2"]["membership_visible"]


def test_no_execution_tools_or_activation():
    async def run():
        class NoDispatch:
            async def execute(self, *_):
                pytest.fail("Execution commands must never reach an executor")

        names = {"check_python", "run_python", "run_tests", "run_command"}
        for policy in (Policy(), Policy(workspace=True, builder=True)):
            assert names.isdisjoint(tool["name"] for tool in policy.definitions())
            for name in names:
                item = await Agent(policy, NoDispatch()).handle(
                    ToolCall("test", name, "{}"),
                    set(),
                    1024,
                )
                assert item.status == "denied"

    asyncio.run(run())


def test_forge_on_is_only_an_availability_message(tmp_path):
    async def run():
        app = GenesisApp(Providers({}), Preferences(tmp_path / "prefs"))
        async with app.run_test(size=(80, 25)) as pilot:
            await pilot.pause()
            app.query_one(Input).value = "/forge on"
            await pilot.press("enter")
            await pilot.pause()
            rows = app.query("#messages Static").results(Static)
            assert any(row.renderable.plain == DISABLED_MESSAGE for row in rows)
            assert not app.policy.builder

    asyncio.run(run())


def test_reachable_lab_diagnostic_does_not_activate_forge(tmp_path):
    class LabClient:
        def available(self):
            return True

    async def run():
        app = GenesisApp(Providers({}), Preferences(tmp_path / "prefs"), forge_client=LabClient())
        async with app.run_test(size=(80, 25)) as pilot:
            await pilot.pause()
            app.query_one(Input).value = "/forge"
            await pilot.press("enter")
            async with asyncio.timeout(5):
                while not any(
                    "Forge lab supervisor reachable" in row.renderable.plain
                    for row in app.query("#messages Static").results(Static)
                ):
                    await pilot.pause(0.02)
            assert not app.policy.builder
            assert any(
                DISABLED_MESSAGE in row.renderable.plain
                for row in app.query("#messages Static").results(Static)
            )

    asyncio.run(run())


def test_forge_tool_definitions_require_active_builder_and_validate_dependencies():
    from genesis.tools.registry import FORGE, SPECS

    for policy in (Policy(), Policy(workspace=True, builder=True), Policy(forge=True)):
        names = {definition["name"] for definition in policy.definitions()}
        assert not names & FORGE
    active = Policy(workspace=True, builder=True, forge=True)
    names = {definition["name"] for definition in active.definitions()}
    assert FORGE <= names and "run_command" not in names and "write_file" in names
    assert not {definition["name"] for definition in active.definitions(coarse_only=True)} & FORGE
    args = SPECS["run_tests"]
    assert args.validate('{"path":"test.py","dependencies":["value.py"]}')["dependencies"] == [
        "value.py"
    ]
    for invalid in (
        '{"path":"test.py","dependencies":["../value.py"]}',
        '{"path":"test.py","dependencies":"value.py"}',
        '{"path":"test.py","dependencies":[],"shell":"python"}',
    ):
        with pytest.raises(ValueError):
            args.validate(invalid)


def test_agent_bounds_forge_attempts_and_rejects_reordered_duplicate():
    async def run():
        seen = []

        async def execute(name, args, budget):
            seen.append((name, args, budget))
            return {"status": "denied"}

        agent = Agent(
            Policy(workspace=True, builder=True, forge=True), Executor(), execution=execute
        )
        proposals = (
            ToolCall("1", "run_tests", '{"path":"test.py","dependencies":["a.py","b.py"]}'),
            ToolCall("2", "run_tests", '{"path":"test.py","dependencies":["b.py","a.py"]}'),
            ToolCall("3", "check_python", '{"path":"test.py","dependencies":[]}'),
            ToolCall("4", "run_python", '{"path":"test.py","dependencies":[]}'),
        )
        advertised = {definition["name"] for definition in agent.policy.definitions()}
        results = [await agent.handle(call, advertised, 1024) for call in proposals]
        assert [item.status for item in results] == ["denied", "duplicate", "denied", "limit"]
        assert len(seen) == 2 and all(item.arguments == {} for item in results)

    asyncio.run(run())


@pytest.fixture
def launcher():
    file = Path(__file__).parents[1] / "scripts/qemu/forge-lab.py"
    spec = importlib.util.spec_from_file_location("forge_lab", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_lab_creation_refuses_existing_directory(tmp_path, launcher, monkeypatch):
    calls = []
    monkeypatch.setattr(launcher.subprocess, "run", lambda args, **_: calls.append(args))
    lab = tmp_path / "new"
    launcher.create(lab)
    with pytest.raises(FileExistsError):
        launcher.create(lab)
    assert calls == [["qemu-img", "create", "-f", "qcow2", str(lab / launcher.DISK), "20G"]]


@pytest.mark.parametrize("platform,accel", [("linux", "kvm"), ("win32", "whpx")])
def test_lab_boot_has_no_nic_and_rejects_backed_images(
    tmp_path, launcher, monkeypatch, platform, accel
):
    disk = tmp_path / launcher.DISK
    disk.touch()
    iso = tmp_path / "installer.iso"
    iso.touch()
    calls = []
    info = {"format": "qcow2"}
    monkeypatch.setattr(launcher.subprocess, "run", lambda args, **_: calls.append(args))
    monkeypatch.setattr(launcher.subprocess, "check_output", lambda _: json.dumps(info))
    launcher.boot(tmp_path, iso, platform)
    (args,) = calls
    assert args[args.index("-nic") + 1] == "none"
    assert args[args.index("-accel") + 1] == accel
    assert args[args.index("-cdrom") + 1] == str(iso)
    for fields in (
        {"backing-filename": "private.qcow2"},
        {"format-specific": {"data": {"data-file": "image.raw"}}},
    ):
        info.update(fields)
        with pytest.raises(ValueError, match="standalone"):
            launcher.boot(tmp_path, None, platform)
        for key in fields:
            del info[key]
    assert calls == [args]
