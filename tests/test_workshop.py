import asyncio
import json
import os
import sys

import pytest

from genesis.memory.store import Store
from genesis.providers.base import ToolCall
from genesis.tools.agent import Agent
from genesis.tools.executor import Executor
from genesis.tools.policy import Policy
from genesis.tools.workshop import Workshop, apply_change
from genesis.tools.workspace import Workspace


async def setup(tmp_path):
    root = tmp_path / "workshop"
    root.mkdir(mode=0o700)
    store = Store(tmp_path / "state")
    store.initialize()
    try:
        async with asyncio.timeout(5):
            await Workspace(root, ()).execute("list_files", ".")
    except (ValueError, OSError, TimeoutError):
        pytest.skip("Bubblewrap unavailable")
    workshop = Workshop(root, (store.directory,))
    await workshop.probe()
    return root, workshop, store


def test_authorized_write_edit_restore_and_audit(tmp_path):
    async def run():
        root, workshop, store = await setup(tmp_path)
        target = root / "demo" / "hello.py"

        async def yes(*_):
            return True

        async def no(*_):
            return False

        async def change(action, path, text="", approve=yes):
            proposal = await workshop.prepare(action, path, text)
            return await apply_change(workshop, store, proposal, approve)

        assert await change("create_directory", "demo") == "success"
        assert await change("write_file", "demo/hello.py", "one\n", no) == "denied"
        assert not target.exists()
        assert await change("write_file", "demo/hello.py", "one\n") == "success"
        assert target.read_text() == "one\n"

        async def check_diff(stage, name, data):
            assert stage == "mutation" and name == "edit_file"
            assert "-one\n+two" in data["preview"]
            return True

        assert await change("edit_file", "demo/hello.py", "two\n", check_diff) == "success"
        row = store.recoverable_change(workshop.key, 4)
        approved = json.loads(row["after_fingerprint"])
        assert target.read_text() == "two\n" and row["previous"] == "one\n"
        restore = await workshop.prepare(
            "edit_file", row["path"], row["previous"], restore_target=approved
        )
        assert await apply_change(workshop, store, restore, yes, restore=True) == "success"
        assert target.read_text() == "one\n"
        with pytest.raises(ValueError):
            await workshop.prepare("edit_file", row["path"], "new\n", restore_target=approved)
        rows = store.workshop_changes(workshop.key)
        assert [row["status"] for row in rows] == ["success"] * 3 + ["denied", "success"]
        assert rows[-2]["approved_at"] is None
        assert sum(row["kind"] == "first_workshop_change" for row in store.chronicle()) == 1
        persisted = Store(store.directory)
        persisted.initialize()
        assert persisted.workshop_changes(workshop.key) == rows and target.read_text() == "one\n"

    asyncio.run(run())


def test_stale_paths_and_credential_sentinels(tmp_path):
    async def run():
        root, workshop, store = await setup(tmp_path)
        sentinel = store.directory / "fixture.txt"
        sentinel.write_text("synthetic sentinel")
        (root / "soft.txt").symlink_to(sentinel)
        os.link(sentinel, root / "hard.txt")
        os.mkfifo(root / "pipe.txt")
        for path in ("../state/fixture.txt", str(sentinel), "soft.txt", "hard.txt", "pipe.txt"):
            with pytest.raises((ValueError, OSError)):
                await workshop.prepare("edit_file", path, "no")
        with pytest.raises(ValueError):
            Workshop(store.directory, (store.directory,))
        with pytest.raises(ValueError):
            await workshop.prepare("write_file", "big.txt", "x" * 2049)
        directory = root / "dir"
        directory.mkdir(mode=0o700)
        target = directory / "demo.txt"
        target.write_text("before")
        target.chmod(0o600)
        plan = await workshop.prepare("edit_file", "dir/demo.txt", "edited")
        target.write_text("external change")
        assert (await workshop.commit(plan))["rejected"]
        assert target.read_text() == "external change"
        plan = await workshop.prepare("write_file", "dir/new.txt", "new")
        directory.rename(root / "moved")
        directory.mkdir(mode=0o700)
        assert (await workshop.commit(plan))["rejected"]
        plan = await workshop.prepare("write_file", "ok.txt", "new")
        root.rename(tmp_path / "renamed")
        root.mkdir(mode=0o700)
        with pytest.raises(ValueError):
            await workshop.commit(plan)
        assert sentinel.read_text() == "synthetic sentinel" and not list(root.iterdir())

    asyncio.run(run())


def test_cancel_before_approval_and_fail_closed(tmp_path, monkeypatch):
    async def run():
        root, workshop, store = await setup(tmp_path)
        proposal = await workshop.prepare("write_file", "safe.txt", "private draft")
        opening = asyncio.Event()

        async def wait(*_):
            opening.set()
            await asyncio.Future()

        task = asyncio.create_task(apply_change(workshop, store, proposal, wait))
        await opening.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert store.workshop_changes(workshop.key)[0]["status"] == "cancelled"
        assert not (root / "safe.txt").exists()

        async def broken(*args, **kwargs):
            raise OSError("simulated missing sandbox")

        monkeypatch.setattr(workshop.workspace, "_sandbox", broken)
        with pytest.raises(ValueError, match="confinement"):
            await workshop.prepare("write_file", "safe.txt", "content")
        assert not (root / "safe.txt").exists()

    asyncio.run(run())


def test_repeated_cancellation_waits_for_commit_receipt(tmp_path, monkeypatch):
    async def run():
        root, workshop, store = await setup(tmp_path)
        proposal = await workshop.prepare("write_file", "demo.txt", "fixture")
        started, release = asyncio.Event(), asyncio.Event()
        commit = workshop.commit

        async def hold(proposal):
            started.set()
            await release.wait()
            return await commit(proposal)

        async def yes(*_):
            return True

        monkeypatch.setattr(workshop, "commit", hold)
        task = asyncio.create_task(apply_change(workshop, store, proposal, yes))
        await started.wait()
        assert store.workshop_changes(workshop.key)[0]["status"] == "executing"
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (root / "demo.txt").read_text() == "fixture"
        assert store.workshop_changes(workshop.key)[0]["status"] == "success"

    asyncio.run(run())


def test_cancel_preview_and_recover_missing_receipt(tmp_path, monkeypatch):
    async def run():
        root, workshop, store = await setup(tmp_path)
        entered = asyncio.Event()
        invoke = workshop._invoke

        async def hold(*_):
            entered.set()
            await asyncio.Future()

        monkeypatch.setattr(workshop, "_invoke", hold)
        task = asyncio.create_task(workshop.prepare("write_file", "demo.txt", "fixture"))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not list(root.iterdir()) and not store.workshop_changes(workshop.key)

        async def lose_receipt(mode, values):
            result = await invoke(mode, values)
            if mode == "commit":
                assert result["committed"]
                raise TimeoutError
            return result

        async def yes(*_):
            return True

        monkeypatch.setattr(workshop, "_invoke", lose_receipt)
        plan = await workshop.prepare("write_file", "demo.txt", "fixture")
        assert await apply_change(workshop, store, plan, yes) == "uncertain"
        assert (root / "demo.txt").read_text() == "fixture"
        row = store.workshop_changes(workshop.key)[0]
        assert row["status"] == "uncertain" and not row["recoverable"]

    asyncio.run(run())


def test_workspace_entry_limit_is_rechecked_after_preview(tmp_path):
    async def run():
        root, workshop, _ = await setup(tmp_path)
        plan = await workshop.prepare("write_file", "overflow.txt", "fixture")
        for i in range(256):
            (root / f"item-{i}.txt").touch(mode=0o600)
        assert (await workshop.commit(plan))["rejected"]
        assert not (root / "overflow.txt").exists()
        with pytest.raises(ValueError):
            await workshop.prepare("create_directory", "overflow")

    asyncio.run(run())


def test_builder_is_an_explicit_policy_and_bounded():
    async def run():
        async def mutate(*_):
            return "success"

        observer = Agent(Policy(workspace=True), Executor(), mutation=mutate)
        builder = Agent(Policy(workspace=True, builder=True), Executor(), mutation=mutate)
        call = ToolCall("test", "write_file", '{"path":"demo.py","text":"fixture"}')
        assert not {"write_file", "edit_file", "create_directory"} & {
            item["name"] for item in observer.policy.definitions()
        }
        assert (await observer.handle(call, {"write_file"}, 1024)).status == "denied"
        assert builder.policy.availability("run_command") == "disabled"
        for i in range(3):
            distinct = ToolCall(
                str(i), "write_file", json.dumps({"path": f"demo-{i}.py", "text": "fixture"})
            )
            item = await builder.handle(distinct, {"write_file"}, 1024)
            assert item.status == "success" and item.arguments == {}
        assert (await builder.handle(call, {"write_file"}, 1024)).status == "limit"
        builder = Agent(Policy(workspace=True, builder=True), Executor(), mutation=mutate)
        for suffix in ("", "b"):
            full = ToolCall(
                "full", "write_file", json.dumps({"path": f"a{suffix}.py", "text": "a" * 2048})
            )
            assert (await builder.handle(full, {"write_file"}, 1024)).status == "success"
        assert (await builder.handle(call, {"write_file"}, 1024)).status == "limit"

    asyncio.run(run())


@pytest.mark.parametrize("scenario", ["edit", "restore-before", "restore-during", "create"])
def test_external_change_at_approval_boundary(tmp_path, scenario):
    async def run():
        root, workshop, store = await setup(tmp_path)
        target = root / "demo.txt"

        async def external():
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-c",
                "from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(b'C\\n')",
                str(target),
            )
            assert await proc.wait() == 0

        async def yes(*_):
            return True

        restore = scenario.startswith("restore")
        if scenario != "create":
            target.write_bytes(b"A\n")
            target.chmod(0o600)
        if restore:
            edit = await workshop.prepare("edit_file", "demo.txt", "B\n")
            assert await apply_change(workshop, store, edit, yes) == "success"

        async def prepare():
            if restore:
                return await workshop.prepare_restore(store, 1)
            action = "write_file" if scenario == "create" else "edit_file"
            return await workshop.prepare(action, "demo.txt", "B\n")

        if scenario == "restore-before":
            await external()
            with pytest.raises(ValueError):
                await prepare()
            assert target.read_bytes() == b"C\n"
            assert len(store.workshop_changes(workshop.key)) == 1
            return

        preview = asyncio.get_running_loop().create_future()
        approved = asyncio.Event()

        async def confirm(stage, name, data):
            preview.set_result((stage, name, data["preview"]))
            await approved.wait()
            return True

        plan = await prepare()
        task = asyncio.create_task(apply_change(workshop, store, plan, confirm, restore=restore))
        stage, _, diff = await asyncio.wait_for(preview, 5)
        assert stage == "mutation"
        if scenario == "edit":
            assert "-A\n+B" in diff
        if restore:
            assert "-B\n+A" in diff
        assert store.workshop_changes(workshop.key)[0]["status"] == "proposed"
        await external()
        identity = target.stat()
        approved.set()
        status = "exists" if scenario == "create" else "conflict"
        assert await task == status
        assert target.read_bytes() == b"C\n" and target.stat().st_ino == identity.st_ino
        row = store.workshop_changes(workshop.key)[0]
        assert row["status"] == status and row["approved_at"] and not row["recoverable"]
        assert row["execution_ms"] is not None

    asyncio.run(run())
