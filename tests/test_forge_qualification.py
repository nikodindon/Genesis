import gzip
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts/qemu/forge-qualification.py"


@pytest.fixture
def qualification():
    spec = importlib.util.spec_from_file_location("forge_qualification", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_initramfs_overlay_has_complete_aligned_newc_records(qualification):
    files = {"preseed.cfg": b"seed", "probe.py": b"trusted fixture\n"}
    archive = gzip.decompress(qualification.archive(files))
    index = 0
    found = {}
    while True:
        assert archive[index : index + 6] == b"070701"
        fields = [int(archive[i : i + 8], 16) for i in range(index + 6, index + 110, 8)]
        length, namesize = fields[6], fields[11]
        start = index + 110
        name = archive[start : start + namesize - 1].decode("ascii")
        index = (start + namesize + 3) & ~3
        if name == "TRAILER!!!":
            break
        found[name] = archive[index : index + length]
        index = (index + length + 3) & ~3
    assert found == files


def test_installer_rejects_an_existing_directory_before_accessing_media(qualification, tmp_path):
    with pytest.raises(ValueError, match="existing"):
        qualification.install(tmp_path, tmp_path / "missing.iso", tmp_path / "missing.gpg")


def test_measure_requires_an_installed_lab_before_accessing_the_disk(qualification, tmp_path):
    with pytest.raises(ValueError, match="installer"):
        qualification.measure(tmp_path)


def test_report_requires_a_complete_line(qualification, tmp_path):
    log = tmp_path / "serial"
    report = {"schema": 1, "blocked": "test fixture"}
    log.write_bytes(b"Booting\n" + qualification.PREFIX + json.dumps(report).encode("ascii"))
    assert qualification.measurement(log) is None
    with log.open("ab") as stream:
        stream.write(b"\r\n")
    assert qualification.measurement(log) == report


def test_modified_sandbox_package_is_rejected(qualification, tmp_path):
    name = next(iter(qualification.PACKAGES))
    (tmp_path / name).write_bytes(b"not an authenticated package")
    with pytest.raises(ValueError, match="package digest mismatch"):
        qualification.sandbox_bundle(tmp_path)


def test_service_loss_requires_pinned_revision(qualification, tmp_path):
    with pytest.raises(ValueError, match="requires a pinned revision"):
        qualification.install(
            tmp_path / "new", tmp_path / "iso", tmp_path / "key", service_loss=True
        )


def test_evidence_requires_same_revision_and_profile(qualification, tmp_path):
    provenance = {"revision": "a" * 40, "installed_sha256": {"sandbox.py": "aa"}}
    (tmp_path / qualification.PROVENANCE).write_text(json.dumps(provenance))
    report = {
        "provenance": provenance,
        "sandbox": {
            "runtime_profile": {"sha256": "bb"},
            "runtime_profile_stable": True,
        },
    }
    qualification.verify_evidence(tmp_path, report, "a" * 40, "bb")
    with pytest.raises(ValueError, match="revisions differ"):
        qualification.verify_evidence(tmp_path, report, "c" * 40, "bb")
    with pytest.raises(ValueError, match="reviewed profile"):
        qualification.verify_evidence(tmp_path, report, "a" * 40, "cc")
    report["sandbox"]["runtime_profile_stable"] = False
    with pytest.raises(ValueError, match="reviewed profile"):
        qualification.verify_evidence(tmp_path, report, "a" * 40, "bb")


def test_fixture_bytes_are_requested_from_commit_not_the_worktree(qualification, monkeypatch):
    local = qualification.HERE / "forge-sandbox-probe.py"
    revision = "a" * 40
    requests = []

    def show(argv, timeout):
        requests.append(argv)
        return b"committed fixture\n"

    monkeypatch.setattr(qualification.subprocess, "check_output", show)
    assert qualification.source_bytes(local, revision) == b"committed fixture\n"
    assert requests[0][-2:] == ["show", f"{revision}:scripts/qemu/forge-sandbox-probe.py"]


def test_media_requires_both_pinned_signer_and_exact_digest(qualification, tmp_path, monkeypatch):
    iso = tmp_path / "debian-13.8.0-amd64-netinst.iso"
    iso.write_bytes(b"trusted sample")
    digest = hashlib.sha512(iso.read_bytes()).hexdigest()
    (tmp_path / "SHA512SUMS").write_text(f"{digest}  {iso.name}\n")
    keyring = tmp_path / "keyring"
    signer = qualification.SIGNER
    monkeypatch.setattr(
        qualification.subprocess,
        "check_output",
        lambda *_, **__: f"[GNUPG:] VALIDSIG {signer} assertion\n".encode(),
    )
    qualification.verify(iso, keyring)
    iso.write_bytes(b"altered sample")
    with pytest.raises(ValueError, match="digest mismatch"):
        qualification.verify(iso, keyring)
    signer = "unexpected"
    with pytest.raises(ValueError, match="Unexpected Debian media signer"):
        qualification.verify(iso, keyring)
