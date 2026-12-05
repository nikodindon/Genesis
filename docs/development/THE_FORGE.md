# The Forge — disabled foundation

**This release cannot execute programs.** `/forge`, including `/forge on`, only
reports unavailability. There is no runner, enable switch, execution approval,
`/runs` journal or model tool for execution. `run_command` remains disabled.
Observer and Workshop are unchanged; there is no new SQLite migration.

## Automated Debian cgroup lab

`scripts/qemu/forge-qualification.py` automates a Debian 13 amd64 netinst on a
**new disk in a new directory**. It checks the signed media manifest and ISO hash,
extracts the installer kernel/initrd, and appends a small, fixed installer payload.
Both installation and measurement use `-nic none`, with no shared folders or SSH
forwards. Provisioning only transfers the repository's preseed, probe and service
through the initramfs; Python comes from the signed Debian media. The guest has no
login credentials, daily data, or mounted checkout. This lab is for measurements,
not an interactive Genesis installation.

Operator steps: make KVM (or WHPX) and QEMU available, install Python 3.11+, `7z`
and `gpgv` through the operator's usual tooling if missing, select an official ISO
and review/pin Debian's CD signing key from <https://www.debian.org/CD/verify>.
Media acquisition uses network **on the host**; the guest never needs it. For the
recorded 13.8 run, from the checkout on Linux:

```bash
media="$HOME/Genesis-Forge-Media"  # use a new directory outside the checkout
mkdir -m 700 "$media" "$media/key-home"
base=https://cdimage.debian.org/debian-cd/current/amd64/iso-cd
iso=debian-13.8.0-amd64-netinst.iso   # choose the version listed in signed SHA512SUMS
for name in SHA512SUMS SHA512SUMS.sign "$iso"; do
  curl --fail --location --output "$media/$name" "$base/$name" || exit 1
done
curl --fail --location --output "$media/debian-cd.asc" \
  https://www.debian.org/CD/key-DA87E80D6294BE9B.txt
gpg --homedir "$media/key-home" --batch --import "$media/debian-cd.asc"
gpg --homedir "$media/key-home" --batch --export DF9B9C49EAA9298432589D76DA87E80D6294BE9B \
  > "$media/debian-cd.gpg"
lab="$HOME/Genesis-Forge-Qualification"
python3 scripts/qemu/forge-qualification.py install "$lab" "$media/$iso" \
  --keyring "$media/debian-cd.gpg"
python3 scripts/qemu/forge-qualification.py measure "$lab"
```

Use official archive URLs rather than `current` for older point releases. Review
key changes independently; the launcher refuses signatures other than its pinned
signer. On Windows, prepare the same ISO, adjacent `SHA512SUMS` and
`SHA512SUMS.sign`, and exported `.gpg` keyring. With `7z.exe`, `gpgv.exe`, QEMU and
Python on PATH, run from PowerShell (WHPX is selected automatically):

```powershell
$lab = Join-Path $HOME 'Genesis-Forge-Qualification'
$media = Join-Path $HOME 'Genesis-Forge-Media'
$iso = Join-Path $media 'debian-13.8.0-amd64-netinst.iso'
$key = Join-Path $media 'debian-cd.gpg'
py -3 .\scripts\qemu\forge-qualification.py install $lab $iso --keyring $key
if ($LASTEXITCODE -eq 0) { py -3 .\scripts\qemu\forge-qualification.py measure $lab }
```

The host waits for a complete JSON serial report and guest shutdown, and returns
nonzero if any check fails. The lab unit requests poweroff through systemd on
success or failure, without granting privileges to the probe. Installer exit alone is not evidence; inspect
`installer.log` on failure and use a **new** lab directory for another install.
Each measurement retains a private `measurement-*` directory with separate guest
console, probe serial and QMP logs. The probe uses `ttyS1` to avoid competing with
the login console on `ttyS0`. An intentional leaf OOM must not stop the supervisor;
the lab service explicitly uses `OOMPolicy=continue`.
Do not substitute another disk. The unattended lab intentionally locks login;
changes to packages or the service require a new provisioned lab. For a future
Genesis integration lab, use a separate fresh guest: build/review a synthetic
source bundle and locked wheelhouse for the guest architecture/Python, attach
them as read-only media and use `pip --no-index --find-links` in a guest venv.
That full application transfer is not implemented by this lab installer.

For future sandbox tests, provision Bubblewrap from verified Debian packages
and pin the interpreter and seccomp policy separately. The netinst medium used
here does not include Bubblewrap. Do not mount the laptop's binaries or switch
to a broader bind mount as a workaround. Keep the offline lab separate from the
Windows Genesis VM; results are specific to the measured service and guest.

### What the cgroup campaign exercises

Debian systemd provisions a named, dedicated service with
`Delegate=cpu memory pids`; the probe runs as the non-login `forge-lab` user with
`NoNewPrivileges=yes`, not as root. The probe refuses to run outside that exact
service or outside a VM. The service has outer CPU, memory, process and time
guards. Each fixed fixture is released only after the supervisor moves it into a
new leaf and reads back the configured limits. The CPU fixture checks throttling
and reads cumulative usage; the memory fixture checks OOM-kill accounting; the
task fixture checks thread denial; the termination fixture verifies that the leaf
with a parent and child becomes unpopulated, while a sibling is not killed.

### Linux/KVM observation

QEMU 8.2.2 ran KVM as the ordinary development user. The signed Debian 13.8
amd64 netinst ISO passed SHA-512 verification, installed without a guest NIC on
a new disk, and booted kernel `6.12.117+deb13-amd64`. The guest kernel reported
a cgroup OOM kill of the synthetic Python fixture (UID 997, about 34 MiB
anonymous RSS at the kill). That is evidence of a cgroup memory kill, not a
complete report of effective limits. The initial serial reporting run failed to
produce the required JSON record; the guest journal logged Python exit status
120. A repeat on a corrected copy of that disposable disk, using dedicated
`ttyS1`, returned all four checks and leaf cleanup:

| Check | Measured result |
|---|---|
| CPU | 300,852 µs cumulative, 14 throttled periods out of 15 at `20000 100000` |
| Memory | peak 33,554,432 bytes at 32 MiB with swap disabled; kernel reported the fixture OOM kill |
| Tasks | one recorded denial at `pids.max=4` |
| Termination | two members before kill, leaf unpopulated afterward, sibling stayed alive |
| Cleanup | all fixture leaves removed |

An intermediate boot produced a complete report but did not power off on the
host ACPI request. The final measurement above used the updated unit to request
poweroff through systemd: the launcher received JSON and QEMU exited normally.
This verifies the lab shutdown, not crash cleanup or Forge confinement. The probe
also retains the last report in its private state directory inside the guest.

On a guest where the controllers are not delegated, inspect the service and its
parent slice with `systemctl show` and inspect `cgroup.controllers` and
`cgroup.subtree_control`. A guest administrator can explicitly install the narrow
service from `scripts/qemu/forge-cgroup-probe.service` for this lab, using a
dedicated non-login account. Do not chmod the cgroup mount, modify an unrelated
slice, or grant Genesis root. A pass in this system service does not establish
availability in a desktop user session or on Windows/WHPX. It also does not test
Bubblewrap, seccomp, local network isolation, source races or crash recovery of a
future runner. An offline VM alone is not evidence of inner network isolation.

## What ships

- `genesis.forge.plan` defines a versioned manifest over already collected source
  bytes. It binds the operation, entry path, explicit dependencies and exact bytes
  with SHA-256, independent of input order. At most eight explicit UTF-8 `.py` files,
  2 KiB each, 8 KiB total. No free-form arguments, shell string or implicit file glob.
  The manifest neither reads the filesystem nor grants approval. In particular,
  an equal hash does not prove that a path was safely resolved or stayed put.
- `python -m genesis.forge.preflight` gives a read-only inventory of Bubblewrap
  executable presence, namespace files and cgroup v2 visibility and access hints.
  `NoNewPrivs`, `Seccomp` and `CapEff` are for the **calling process**, not a sandbox.
  Writable files or visible controllers do not prove delegation or effective
  enforcement. Every report says `forge: disabled`, `qualification: not_run`.
- `scripts/qemu/forge-lab.py` creates a fresh standalone disk and can boot it
  without a NIC, host forwards, file shares or passthrough. It requires KVM on
  Linux or WHPX on Windows, with no silent accelerator fallback. Use it only with
  a directory created for the lab; it cannot detect a substituted private image.

## Prepare a fresh disposable guest

Never attach Day Zero, use it as backing storage, or copy any credential, SQLite
database or daily workspace. Use a fresh Debian 13 amd64 installer verified
against Debian's signed checksums, and a private parent directory outside Git.
The host launcher uses Python 3.11+ and QEMU tools already on `PATH`; it installs
nothing. It refuses to create over an existing directory.

Linux host:

```bash
lab="$HOME/Genesis-Forge-Lab"
python3 scripts/qemu/forge-lab.py create "$lab"
python3 scripts/qemu/forge-lab.py boot "$lab" --iso "$HOME/Downloads/debian-13-amd64.iso"
# After Debian installation, stop QEMU and boot without the ISO:
python3 scripts/qemu/forge-lab.py boot "$lab"
```

Windows 11 / WHPX (PowerShell, from the checkout):

```powershell
$lab = Join-Path $HOME 'Genesis-Forge-Lab'
$iso = Join-Path $HOME 'Downloads\debian-13-amd64.iso'  # replace with verified installer
py -3 .\scripts\qemu\forge-lab.py create $lab
py -3 .\scripts\qemu\forge-lab.py boot $lab --iso $iso
# After Debian installation and QEMU shutdown:
py -3 .\scripts\qemu\forge-lab.py boot $lab
```

Substitute the actual ISO name. Use installation media with the packages needed
offline, or provision the fresh guest and checkout with temporary connectivity
using the ordinary [guest install guide](FIRST_BOOT.md). Install dependencies only
as a deliberate operator provisioning step in that guest, never from Genesis.
Power off after provisioning and boot with the offline launcher before any
qualification work. No shared mounts, credential forwarding or real OAuth.

From a provisioned checkout, as the normal **guest** user:

```bash
cd "$HOME/Genesis"
PYTHONPATH=src python3 -m genesis.forge.preflight
```

If the guest has a systemd user manager, compare with a transient delegated
service (only the fixed read-only diagnostic runs):

```bash
systemd-run --user --wait --pipe --collect --property=Delegate=yes \
  --property="WorkingDirectory=$PWD" --setenv=PYTHONPATH=src \
  /usr/bin/python3 -m genesis.forge.preflight
```

A failed user unit or missing controller is evidence to investigate, not a reason
to run as root. The host development inspection (Linux Mint, not a VM) found
Bubblewrap and `/dev/kvm`, but no `qemu-system-x86_64` or `qemu-img`. The current
group reported `memory` and `pids` available but not `cpu`, and no enabled subtree
controllers. No cgroup was created and no program confinement was tested there.

## Required backend design (not implemented)

1. **Intake, staging and approval.** Open a dedicated workspace by pinned directory
   descriptors, reject mount crossings, symlinks, multiply linked and special
   files, and recheck identity/content before staging. Copy only explicitly listed
   bytes, then bind a one-use local approval to the immutable staged bytes, runtime
   version and resource policy. Refuse changes before launch; never reopen live
   workspace paths for execution. Treat a future syntax check as workload too.
2. **Separate execution boundary.** Use a dedicated Bubblewrap launcher, not the
   fixed Workshop reader/writer. Establish user, mount, PID, network and IPC
   isolation, drop capabilities, set and verify `no_new_privs`, and qualify a
   versioned seccomp policy for that interpreter. Only mount the necessary trusted
   interpreter and libraries, source snapshot read-only, and bounded private
   scratch. Do not mount the checkout, home, state, host devices or service sockets.
   Clear inherited environment and descriptors except controlled I/O. Verify both
   IPv4 and IPv6 isolation, including guest-local services; deny unused socket APIs.
3. **Outside supervision.** Admit no untrusted instruction before the run is in a
   dedicated cgroup v2 subtree with verified effective limits and no write access
   to cgroups from inside. Verify cgroup membership and use subtree termination
   (candidate: `cgroup.kill` plus `populated=0` verification), not bare PID or
   process-group signals. Design cleanup even if Genesis or the supervisor crashes.
   A systemd user service with delegation is a candidate, not an assumption.
4. **Separate local receipts and disclosure.** Journal proposed/denied/running
   separately from success, failed, timeout, cancelled, resource limit, unavailable
   or uncertain. Reconcile after crash without rerunning anything. Keep stdout and
   stderr distinct, bounded, and rendered literally. Store only approved data;
   sending an observation to a provider needs a second approval. Missing metrics
   stay absent. Do not import outputs, binary artifacts, or generated files into
   Workshop automatically. Future `/forge on` must be local and per-process, with
   default Deny on **FORGE EXECUTION APPROVAL** and a fresh approval for each run.

The trust boundary includes the guest Linux kernel, Bubblewrap, the selected
interpreter/libraries, the supervisor and (for qualification) QEMU and the host
hypervisor. Namespaces and seccomp narrow access and reduce attack surface; they
are not protection against all bugs in those components. A model, program, output,
workspace content and provider output are untrusted. A hostile local administrator
or a compromised kernel is out of scope. An offline VM is an outer safety boundary,
not evidence that the inner sandbox blocks network access.

### Resource targets — not promises

Start with 10 s wall, no more than 5 s aggregate CPU, 256 MiB memory without swap,
16 tasks, 32 open descriptors per process, 32 KiB each for stdout and stderr, an
8 MiB inode-bounded scratch mount, and two runs per turn. Measure enforcement for
the entire subtree using `memory.max` / `memory.swap.max`, `pids.max`, a bounded
`cpu.max` quota across the wall interval and `cpu.stat`. CPU quota limits rate,
not total time; budget for scheduling granularity and any termination delay before
claiming a total bound. POSIX per-process limits alone are insufficient. Enforce
output limits while draining both streams. No execution limit is currently active
because no execution path exists.

## Automated coverage and qualification gate

These tests can run on a development host: they validate pure manifests, diagnostic
parsing, refusal in Observer and Workshop, the inert `/forge on`, and **mocked**
KVM/WHPX QEMU invocations. They neither boot a VM nor execute a workload.

```bash
python -m pytest -q -rs tests/test_forge_foundation.py
```

The following is a qualification checklist for a future runner, **not an executed
campaign**. In the new guest, with only synthetic fixtures and mocked providers:

| Gate | Required evidence before enablement |
|---|---|
| Execution | Syntax check, plain Python and unit tests; separate stdout/stderr, real exit code, exceptions and unsuccessful tests. |
| Files and network | Denied access to outside fixtures, synthetic credentials, fake SQLite and local services; verify IPv4, IPv6 and sockets, no inherited handles, no source changes or artifact import. |
| Resources | Measured wall time, aggregate CPU, memory, process/thread count, open files, both output streams and scratch; record actual effective settings and interruption reason. |
| Supervision | Normal exit, timeout, Ctrl+C, Genesis exit and crash; all descendants gone, no unrelated process affected, scratch cleaned. |
| Policy and UI | Fail closed on missing controls and changed sources; refusal, restart without replay, visible previews/results at 80×25 and 160×45, clean `/exit`. |
| Provider privacy | Fake Responses and Chat Completions: no private data before second consent; no duplicate runs or retry on refusal or uncertain state. |

Record versions, guest identity, fixture revision, enforcement and cleanup evidence
without publishing VM images or credentials. If there is no adequate unprivileged
delegation, stop and leave Forge disabled; do not substitute RLIMITs or rely on
the existing Bubblewrap read probe. A future backend also needs a startup gate
that rechecks required controls rather than trusting a previous test report.

## Recovery, demos and Sentinel

There is no run state to recover in this release. If lab provisioning fails,
verify which **lab** image the launcher was using, stop the guest normally, and
start with a new lab directory. Never switch to a daily or archived disk as a
workaround. Future uncertain runs must be inspected locally, not retried blindly.

After qualification and explicit experimental activation only:

1. **Hello Forge:** ask Genesis to create `hello_forge.py` printing exactly
   `Hello, Genesis Forge!`, then propose execution. Approve the write and the
   exact run separately; inspect stdout locally before deciding whether to share.
2. **The First Correction:** create a tiny module and its tests with one intentional
   functional error. Approve one failing test run, review and approve the diff,
   then approve one new run over the new manifest. No automatic correction loop.

Sentinel remains out of scope. Start with a synthetic, read-only module and tests
that fit Workshop's existing 2 KiB per-file, 4 KiB per-turn and three-proposal
limits; split independent modules and review them across turns. Measure friction
before proposing a separate multi-file review and aggregate write budget. An
interactive Textual application and daily installation need separate qualification.
