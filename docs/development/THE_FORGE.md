# The Forge — experimental lab execution

**Ordinary Genesis sessions start in Observer.** With a dedicated lab
supervisor configured and reachable, `/builder on` then `/forge on` can enable
the three structured Python tools for the current process. `/forge off` returns
to Builder and `/builder off` returns to Observer. `run_command` remains
disabled. `/runs` and `/run ID` read the local journal.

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

The netinst medium does not include Bubblewrap. The optional sandbox lab
transfers two individually pinned Debian packages as described below, not host
binaries or a shared directory.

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

## Sandbox fixture campaign

### Acquire and provision

On a Debian-family acquisition machine, verify the ISO using the pinned signer
and SHA-512 above before extracting `debian-archive-keyring` from it. Use the
extracted archive keyring (not the CD signing key) with a fresh APT list/cache,
an explicit `signed-by=` source of `https://deb.debian.org/debian trixie main`,
architecture `amd64`, and no other sources. `apt-get update` must authenticate
`InRelease` and the package index. In a separate directory, use `apt-get download`
with the same options for `bubblewrap:amd64=0.12.0-1~deb13u1` and
`libseccomp2:amd64=2.6.0-2`. If those versions leave the current archive, use a
reviewed historical Debian archive and verify the corresponding signed metadata;
do not disable signature checks or substitute arbitrary binaries. No host package
installation is needed. The launcher independently checks both pinned SHA-256
digests before transfer; see `PACKAGES` in `scripts/qemu/forge-qualification.py`.

For example, with `isoinfo`, `dpkg-deb` and `apt-get` already available:

```bash
set -euo pipefail
python3 scripts/qemu/forge-qualification.py verify-media "$media/$iso" \
  --keyring "$media/debian-cd.gpg"
aptlab=$(mktemp -d "$media/apt.XXXXXX")
member=$(isoinfo -R -i "$media/$iso" -f | grep '/debian-archive-keyring_.*_all.deb$')
isoinfo -R -i "$media/$iso" -x "$member" > "$aptlab/key.deb"
dpkg-deb -x "$aptlab/key.deb" "$aptlab/keys"
mkdir -p "$aptlab/lists/partial" "$aptlab/cache/archives/partial" "$media/packages"
key="$aptlab/keys/usr/share/keyrings/debian-archive-keyring.gpg"
printf 'deb [arch=amd64 signed-by=%s] https://deb.debian.org/debian trixie main\n' \
  "$key" > "$aptlab/sources.list"
opts=(-o "Dir::Etc::sourcelist=$aptlab/sources.list" -o Dir::Etc::sourceparts=-
      -o "Dir::State::lists=$aptlab/lists" -o "Dir::Cache=$aptlab/cache"
      -o APT::Architecture=amd64 -o "APT::Sandbox::User=$(id -un)")
apt-get "${opts[@]}" update
(cd "$media/packages" && apt-get "${opts[@]}" download \
  'bubblewrap:amd64=0.12.0-1~deb13u1' 'libseccomp2:amd64=2.6.0-2')
```

Transfer the verified ISO, its verification files and the two `.deb` files to
the QEMU host. Install with a **new** lab directory. Packages and the small,
explicit fixture-code bundle travel in the installer initramfs; Debian Installer
does the package installation inside the guest, offline. Runtime measurements
boot without the installer. No OAuth, application DB, home or checkout is shared.

```bash
python3 scripts/qemu/forge-qualification.py install "$lab" "$media/$iso" \
  --keyring "$media/debian-cd.gpg" --sandbox-packages "$media/packages"
python3 scripts/qemu/forge-qualification.py measure "$lab" --sandbox
```

Windows/WHPX: use the same verified packages obtained on a Debian-family system,
and the PowerShell recipe above with `--sandbox-packages (Join-Path $media 'packages')`
on `install` and `--sandbox` on `measure`. WHPX remains unverified. Do not reuse
Day Zero or the daily VM. A missing or failing fixture report is not a pass.

### Commit-pinned qualification

Use a checkout at the exact revision under test. Select a new `$lab`; never
reuse a previous guest merely because it has the same Debian version.

```bash
rev=$(git rev-parse HEAD)
python3 scripts/qemu/forge-qualification.py install "$lab" "$media/$iso" \
  --keyring "$media/debian-cd.gpg" --sandbox-packages "$media/packages" --revision "$rev" &&
python3 scripts/qemu/forge-qualification.py measure "$lab" --sandbox --expect-revision "$rev"
```

Windows 11/WHPX, from PowerShell with Git, Python, QEMU, `gpgv` and `7z` on PATH:

```powershell
$lab = Join-Path $HOME 'Genesis-Forge-Sandbox-Experimental' # must not exist
$media = Join-Path $HOME 'Genesis-Forge-Media'
$iso = Join-Path $media 'debian-13.8.0-amd64-netinst.iso'
$rev = git rev-parse HEAD
py -3 .\scripts\qemu\forge-qualification.py install $lab $iso `
  --keyring (Join-Path $media 'debian-cd.gpg') `
  --sandbox-packages (Join-Path $media 'packages') --revision $rev
if ($LASTEXITCODE -eq 0) {
  py -3 .\scripts\qemu\forge-qualification.py measure $lab --sandbox --expect-revision $rev
}
```

The host validates its installer scripts against the selected commit and ships
fixture files from Git blobs, not working-tree copies. The guest verifies the
installed copies before dispatching the fixtures. The report identifies the
revision, ISO hash, package hashes, installed-file hashes, package versions and
runtime fingerprint. `--expect-profile` rejects a different or unstable
fingerprint. Compare only measurements for the same reviewed profile; neither
the fingerprint nor a report proves that an untrusted guest is honest, pins
mount handles during execution, or grants permission to run on another machine.

### Source collection and remaining gates

`genesis.forge.intake.collect` is a read-only helper for an already-approved
Workshop workspace. It checks the original device/inode, uses descriptor-relative
opens without following symlinks, inspects the final inode with `O_PATH` before
opening it for I/O, and verifies owner, device, file type and link count. It
rechecks the paths and byte contents after collecting the bounded explicit file
set. The resulting immutable mapping is what a future approval should display and
pass to the runner; later workspace edits cannot change it. This is not a
transactional multi-file filesystem snapshot. A privileged mount change, a
same-device bind mount, or coordinated writers outside the application aren't
fully contained. The tests exercise synthetic paths and controlled concurrent
changes, not live model execution or an approval UI.

The task probe intentionally lowers the normal eight-task leaf to one task and
requires a kernel denial at sandbox startup, no payload output and confirmed
cleanup. It does not loosen seccomp to create descendants, and it is not a test
of saturation precisely at eight. The separate activation-gate lab below
measures saturation at eight and recovery from supervisor loss in a dedicated
systemd unit.

## Activation gate lab

Run the commit-pinned installation and measurement above, adding `--service-loss`
to **both** commands. This switch installs a dedicated witness and a service
drop-in on the **new** lab disk. On Windows 11/WHPX the corresponding commands are:

```powershell
$lab = Join-Path $HOME 'Genesis-Forge-Activation-Lab' # must not exist
$media = Join-Path $HOME 'Genesis-Forge-Media'
$iso = Join-Path $media 'debian-13.8.0-amd64-netinst.iso'
$rev = git rev-parse HEAD
py -3 .\scripts\qemu\forge-qualification.py install $lab $iso `
  --keyring (Join-Path $media 'debian-cd.gpg') `
  --sandbox-packages (Join-Path $media 'packages') --revision $rev --service-loss
if ($LASTEXITCODE -eq 0) {
  py -3 .\scripts\qemu\forge-qualification.py measure $lab `
    --sandbox --service-loss --expect-revision $rev
}
```

This qualifies confinement and lifecycle fixtures, not the Genesis integration.
Do not install OAuth or copy a daily store to the lab. A future Hello Forge guest
must separately pass mocked integration and the applicable local checks; only
then should it receive independent authentication if needed. WHPX is untested.

The witness runs in another systemd unit as the unprivileged lab user. The
supervisor starts an isolated Python fixture; only after its readiness message,
a bounded trusted helper joins the same leaf and attempts to fill it to eight
tasks. This does not allow sandboxed Python to fork. The witness verifies the
leaf and uses pidfds to signal **only the service main process** with `SIGKILL`
and observe exits of the original members. The drop-in configures
`KillMode=control-group` and a bounded `Restart=on-failure`; the witness checks
the old leaf and staging path are gone. The new invocation checks an
interrupted marker and uses a different fixture rather than replaying the old
one. This is not a test of systemd itself failing, machine power loss, or a
production run journal. It does not cover loss before the readiness marker or
cleanup after a durable-record write failure. The witness is a trusted lab
fixture; its same-UID signal permission is not exposed to the payload.

The restarted lab can prepare a preview over explicit workspace bytes, issue
a one-shot local approval as a fixed fixture, change a dependency on disk, and
run the original frozen bytes. The preview binds the operation, entry, files,
resource profile and runtime fingerprint. A runtime mismatch rejects before
staging; a matching hash is not permission to run and does not defend against
a privileged runtime replacement during launch. Multifile collection is not a
transactional filesystem snapshot. This restart fixture does not involve a model.

| Lab profile | CPU quota / 100 ms | Sampled CPU threshold | Wall | Memory |
|---|---:|---:|---:|---:|
| Qualification | 20 ms | 350 ms | 3 s | 64 MiB |
| Development candidate | 50 ms | 1,500 ms | 6 s | 96 MiB |

The candidate allows ordinary imports and short tests with headroom above the
qualification cutoff; it remains under the outer lab memory limit of 128 MiB.
Both profiles keep zero swap, eight tasks, 1 MiB scratch, 8 KiB per output stream,
the same read-only filesystem and no network. CPU polling can overshoot its
threshold; do not describe it as a strict ceiling or infer a worst-case bound
from one measurement. The experimental Genesis bridge uses the development
profile; it cannot select the qualification profile through model tools.

### Observed service loss and saturation (KVM)

On a new Debian 13.8 disk at [`32b0bbc`](https://github.com/nikodindon/Genesis/commit/32b0bbc),
the [activation-gate report](evidence/forge-activation-32b0bbc-fresh-kvm.json)
recorded eight processes in the live Python run's leaf, one kernel task denial,
and the expected resource settings immediately before the supervisor was killed.
All nine observed original processes (eight leaf members and the main supervisor)
exited; the witness in the other unit survived. The old leaf and its staged files
were removed, and the restarted supervisor marked the interrupted run as not
successful and completed a different execution in 296 ms. The qualification CPU
fixture stopped at 361,589 µs, 11,589 µs above its sampled threshold. The report
also records the installed-file hashes and the exact runtime versions.

A second fresh installation at `4b5b49fe7a652408a8dea5672e21480aca10a172`
passed both the sandbox and service-loss checks. In the restarted unit, the
development-profile fixture imported the approved local dependency even though
the original workspace file had changed after approval. It completed in
1,186 ms, using 614,253 µs of CPU and 5,447,680 bytes of peak memory. That run
exceeded the qualification profile's 350 ms sampled budget while staying below
the development candidate's 1,500 ms threshold. The separate qualification CPU
fixture stopped at 360,942 µs, a 10,942 µs overshoot. See the [selected measurements](evidence/forge-activation-4b5b49f-fresh-kvm-summary.json).

The local preview helper now separates the displayed digest from an in-memory
one-shot approval tied to that preview instance. A dispatch attempt consumes it
before entering the runner, including on failure. This does not create an
approval UI or authorize a provider. The `4b5b49f` measurement predates this
change. A [third fresh install](evidence/forge-activation-9d37879-fresh-kvm.json)
at `9d37879` passed with the single-use dispatch path. The restarted service
again used the approved frozen dependency, finishing in 1,100 ms with
578,685 µs of CPU. The qualification CPU cutoff was observed at 362,811 µs
(12,811 µs overshoot). Replay rejection after dispatch and after failed launch
is covered by local unit tests.

## Forge link lab

The experimental client and server are `genesis.forge.link` and
`genesis.forge.supervisor`. The client checks a private `0700` directory, a
`0600` Unix socket owned by the local account and the peer UID (`SO_PEERCRED`).
The server checks the peer UID too. This trusts other processes of the dedicated
lab account; it is not authentication against a hostile process with that UID.
The socket stays outside Bubblewrap's mount namespace and the launcher does not
pass its descriptor to Python.

Protocol v1 uses one bounded JSON packet per request over Linux
`SOCK_SEQPACKET`. Only readiness, receipt lookup and a single structured Python
run are supported. Each run carries the reviewed runtime hash, a unique run ID,
the exact preview digest, an operation and entry, and the bounded explicit file
set. The server rebuilds the manifest and development-profile preview. The
launcher recomputes the runtime fingerprint before staging. Disconnecting the
active request asks the runner to cancel; only the receipt can confirm the
outcome. Requests are serial, so receipt lookup after disconnect waits for
cleanup; there is no live progress stream.

The supervisor SQLite store commits the spent ID before invoking the runner
and commits the result before attempting delivery. A repeated ID never launches
again. On reopening the database, unresolved `running` receipts become
`uncertain`; neither the code nor the approval is replayed. A run reported as
successful requires confirmed cgroup removal. The private store is bounded at
128 rows and stops accepting additional runs when full; do not delete the
ledger to resume outstanding work. Genesis keeps reconciled runs in a separate
local journal, not in conversation history. Output can be disclosed only in a
current tool exchange after separate local consent.

The existing commit-pinned recipe accepts `--link-runtime <reviewed SHA-256>`
on install with `--service-loss`, and `--link` on measure. A local runtime review
is mandatory; a public report is evidence for its own environment only. The
link fixture uses the real supervisor and sandbox for a frozen Hello Forge
program, tries its spent ID again, then closes the client channel during a
bounded sleeping fixture and looks up the resulting receipt. This is a link
fixture, not the Genesis/provider Hello Forge scenario.

**KVM result: link PASS, application integration PARTIAL.** On a fresh
Debian 13.8 disk, the [commit-pinned report](evidence/forge-link-b3b27e4-fresh-kvm.json)
at `b3b27e4b76bc795db8608ad6ea3738979848f7ab` records the true sandbox printing
`Hello, Genesis Forge!` from the frozen source, with cgroup removal confirmed.
The same run ID returned `already_consumed`. The second program printed
`waiting` before the connection closed; its receipt confirmed `cancelled` and
group removal. The fixture refused a different runtime fingerprint. The
separate systemd witness also passed, but its `SIGKILL` was not delivered
during a link request. SQLite reopen and uncertain-receipt reconciliation for
the link are unit-test evidence only.

On KVM, from the reviewed checkout with `$media`, `$iso` and a new `$lab`
as above, set `runtime` from the review of the target lab's software and run:

```bash
rev=$(git rev-parse HEAD)
python3 scripts/qemu/forge-qualification.py install "$lab" "$media/$iso" \
  --keyring "$media/debian-cd.gpg" --sandbox-packages "$media/packages" \
  --revision "$rev" --service-loss --link-runtime "$runtime" &&
python3 scripts/qemu/forge-qualification.py measure "$lab" \
  --sandbox --service-loss --link --expect-revision "$rev" --expect-profile "$runtime"
```

Genesis uses a locally configured `GENESIS_FORGE_LAB_SOCKET` and
`GENESIS_FORGE_LAB_RUNTIME`. `/forge` probes the link; `/forge on` also
requires Builder, private memory and a compatible supervisor. Each turn and
execution recheck the link. A provider cannot change the local mode.

## Agent assembly campaign

The fixture starts the actual Genesis Textual app on the private link and
drives its input and approvals. It supplies fixed SSE via `httpx.MockTransport`
to the real Responses and Chat Completions adapters. It exercises Workshop
creation, the frozen-source approval, sandbox execution, separate output
sharing, the local journal, and reopening the app in Observer. The correction
uses two turns, with a Workshop edit between the failing and passing test.
`FORGE EXECUTION APPROVAL` shows the exact sources as JSON-escaped UTF-8 so
control characters can be reviewed without being sent to the terminal.
`FORGE OUTPUT SHARING` previews the outgoing result; both default to Deny.
Refusing sharing preserves the local receipt and sends only the outcome and
no-retry metadata. The provider does not receive local transcripts or raw
receipts; previously shared tool outputs may exist in the current turn.

The installer checks every universal wheel against
`scripts/qemu/forge-agent-wheels.sha256`, packages the selected Git revision,
and verifies the installed bundle in the guest. Dependency acquisition is
host-only, via the package index; the guest has no NIC. The only extra lab
service configuration gives the outer fixture sufficient duration for Textual.
It does not change the sandbox's time or resource limits.

### PowerShell agent campaign on a fresh disk

With the verified media, KVM/WHPX prerequisites and reviewed **local** runtime
fingerprint from the earlier bridge recipe, run from the exact checkout:

```powershell
$rev = git rev-parse HEAD
$lab = Join-Path $HOME 'Genesis-Forge-Agent-Lab' # must not exist
$media = Join-Path $HOME 'Genesis-Forge-Media'
$iso = Join-Path $media 'debian-13.8.0-amd64-netinst.iso'
$wheels = Join-Path $media 'forge-agent-wheels'
$requirements = Get-Content .\scripts\qemu\forge-agent-wheels.sha256 | ForEach-Object {
  $filename = ($_ -split '\s+')[1]
  $parts = $filename -split '-'
  "$($parts[0])==$($parts[1])"
}
py -3 -m pip download --only-binary=:all: --no-deps --dest $wheels @requirements
if ($LASTEXITCODE -ne 0) { throw 'Wheel download failed' }
py -3 .\scripts\qemu\forge-qualification.py install $lab $iso `
  --keyring (Join-Path $media 'debian-cd.gpg') `
  --sandbox-packages (Join-Path $media 'packages') --revision $rev `
  --service-loss --link-runtime $runtime --agent-wheels $wheels
if ($LASTEXITCODE -ne 0) { throw 'Forge guest installation failed' }
py -3 .\scripts\qemu\forge-qualification.py measure $lab `
  --sandbox --service-loss --link --agent --expect-revision $rev --expect-profile $runtime
```

In the report, require all requested checks and `link.agent.pass: true`; a
pass of only `link.pass` qualifies the earlier bridge fixture. WHPX is untested.
The fixture uses no real OAuth profile; qualifying it is not permission to
execute in the daily VM or on another guest.

### KVM result

The [fresh-disk report](evidence/forge-agent-b8fae45-fresh-kvm.json) at
`b8fae45c9fe4b2d8d26b206cf8f9013dc91ba171` passed the real agent campaign on
Debian 13.8 with Textual 1.0. The associated
[HTTP request bodies](evidence/forge-agent-b8fae45-http.json) contain only
synthetic data; request headers were not recorded. See the
[initial failures](evidence/forge-agent-initial-failures.md) for the fixture
and shutdown issues that preceded the clean pass.

| Fixture | Result | Terminal and dimensions |
|---|---|---|
| Hello Forge / Responses | PASS: both approvals, expected stdout, one run, no restart replay | `linux`, 80×25 |
| Hello Forge / Chat Completions | PASS: both approvals, expected stdout, one run, no restart replay | `xterm-256color`, 160×45 |
| Chat Completions / refuse sharing | PASS: actual execution, local receipt, no private text in any of four request bodies, including resumed context | `linux`, 160×45 |
| Responses / refuse execution | PASS: default Deny, one denied journal entry, no sharing window; the wrong runtime also refused activation | `xterm-256color`, 80×25 |
| The First Correction / Chat Completions | PASS: Workshop creation and approved diff, failing result `40 != 42` sent after consent, corrected test passed, two runs in two turns | `linux`, 80×25 |

The app tests drive ordinary `/exit` in Textual's headless terminal; existing
PTY tests cover return to Bash. They do not constitute an interactive
Forge-to-Bash test in a guest console.

A [follow-up on a corrected disposable copy](evidence/forge-agent-0762fc4-cancellation-kvm.json)
at `0762fc4` pressed Ctrl+C during an actual running program at 80×25 under
`xterm-256color`. `/run ID` recovered `cancelled` with `cgroup_removed` and
the private stdout marker; neither of the two HTTP request bodies contained it.
No sharing dialog was opened and no generation was replayed on reopening.

## Forge bridge and receipts

The [fresh-disk KVM report](evidence/forge-bridge-131999f-fresh-kvm.json) at
`131999f` exercised a real Unix request from the independent witness unit. After
observing the sandbox Python alive in the execution leaf, the witness killed the
supervisor. The two observed leaf processes and the supervisor exited; the
witness survived and the leaf and its staging directory disappeared. The first
request had no confirmed response. After systemd restarted the supervisor, the
same durable run ID returned `uncertain`, and attempting that ID again returned
`already_consumed`. The subsequent link fixture could complete a fresh run.
In link mode this crash case replaces the independent eight-task saturation
case; run `--service-loss` without `--link-runtime` to reproduce saturation.

Migration 8 adds the local `forge_runs` table. The Genesis store records the
proposal, the approved preview and launch intent before a request is sent. A
result requires a confirmed receipt and removal of the execution cgroup, or a
confirmed cancellation before startup. After restart, an unspent approval
becomes `interrupted`, and a launch without a confirmed receipt becomes
`uncertain`. `/runs` lists local entries and `/run ID` can ask the supervisor for
the receipt without resending the execution. The journal is distinct from
conversation context and exports; it stores no source bytes or reusable grants.

The standalone result projection returns only a status category and
`output_shared: false` without separate consent. Host tests capture payloads
from both adapter serializers and verify that a withheld fixture's output is
absent. They do not prove an application approval or continuation workflow.
Textual tests check that journal details render literally and do not enter
restored context at 80×25 and 160×45 under the two TERM settings.

The [second fresh-disk report](evidence/forge-journal-2973a01-fresh-kvm.json) at
`2973a01` exercises the Genesis store and the real Unix client and sandbox:
the frozen Hello source printed the expected line (42 ms), the initial unit
test failed with `40 != 42` (66 ms), and the fixed source passed (81 ms).
The fixture intentionally withheld the passing receipt from the local journal,
reopened the store, observed `uncertain`, and then recovered the success by
lookup without rerunning it. A duplicate request was rejected and the journal
contained three recorded executions. This is a fixed fixture with direct local
file edits and approvals; it does not exercise Workshop, provider-driven tool
calls, approval windows, or the agentic First Correction scenario.

### Windows/WHPX bridge fixture

Use the [verified media and packages](#sandbox-fixture-campaign) and set
`$runtime` to the reviewed runtime hash from the target lab. From the checkout
with Python, Git, QEMU/WHPX, `7z` and `gpgv` on PATH:

```powershell
$rev = git rev-parse HEAD
$lab = Join-Path $HOME 'Genesis-Forge-Bridge-Lab' # must not exist
$media = Join-Path $HOME 'Genesis-Forge-Media'
$iso = Join-Path $media 'debian-13.8.0-amd64-netinst.iso'
py -3 .\scripts\qemu\forge-qualification.py install $lab $iso `
  --keyring (Join-Path $media 'debian-cd.gpg') `
  --sandbox-packages (Join-Path $media 'packages') --revision $rev `
  --service-loss --link-runtime $runtime
if ($LASTEXITCODE -eq 0) {
  py -3 .\scripts\qemu\forge-qualification.py measure $lab `
    --sandbox --service-loss --link --expect-revision $rev --expect-profile $runtime
}
```

WHPX and the application campaign are not qualified. The journal fixture does not install Textual,
providers, an OAuth profile or a daily store. Do not start the Luna/Sol recipe
until the actual application can activate locally and both approval windows,
provider exchanges and restart behavior have passed in the target guest.

### Architecture and scope

`src/genesis/forge/sandbox.py` refuses to launch outside the expected
non-root Debian amd64 VM service and checks `NoNewPrivs` and effective capabilities.
It compares a new manifest from explicit in-memory `.py` bytes and stages them
privately, exposing them only by read-only mount. A trusted gate blocks until its
parent verifies cgroup membership and writes a startup byte. Bubblewrap creates
separate namespaces (including network, user, cgroup and PID); Python is PID 1.
The mount tree includes only the selected interpreter, its standard library and
selected loader/shared libraries, read-only sources, and a 1 MiB scratch tmpfs.
No `/proc`, `/sys`, `/dev`, real home or repository is mounted. The payload sees
only fixed `TMPDIR` and `LC_ALL` values in its environment, with stdin
disconnected and separate output pipes.
Its trusted prelude checks effective no-new-privileges and seccomp filter mode
before it dispatches `check_python`, `run_python` or `run_tests`. The default-deny
seccomp filter blocks socket creation and process/thread creation; nested user
namespaces are disabled separately. There is no shell operation.

Per-run controls: `cpu.max=20000 100000`, a sampled 350,000 µs CPU budget
(not a hard ceiling), 64 MiB memory, swap zero, eight cgroup tasks, three seconds
wall time before cleanup, 32 descriptors, 1 MiB per file, and 8 KiB per output
stream. The result records stdout/stderr separately, status, exit code,
elapsed time including cleanup, CPU usage, throttling, memory peak and truncation.
Missing measurements are not zero. Cleanup kills the cgroup, checks that it is
empty, and removes it. In the crash fixture, an independent parent waits for a
readiness message, kills the worker with SIGKILL and cleans its scoped cgroup and
staging directory. This is not a proof of recovery after the guardian or systemd
dies. Treat output as untrusted; this lab has no provider disclosure path.

The source manifest binds explicit Python dependencies, not the interpreter or
shared library contents. Production still needs binding to an enforced runtime
profile, integration of the snapshot helper with workspace approval, stronger
recovery qualification, an approval/disclosure journal and mocked provider
integration. The lab mount
does not protect a staged path from a concurrent trusted process of the same UID
outside Bubblewrap. No qualification is portable by assertion to another guest.
Hello Forge and The First Correction remain future recipes, not live trials.

### Measured on Debian 13.8 / KVM

The [captured JSON report](evidence/forge-sandbox-debian-13.8-kvm.json) is from
QEMU 8.2.2/KVM, kernel `6.12.117+deb13-amd64`, CPython 3.13.5
(`3.13.5-2+deb13u5`), libseccomp `2.6.0-2`, systemd `257.13-1~deb13u1` and
Bubblewrap 0.12.0 (binary extracted from the authenticated `0.12.0-1~deb13u1`
package). The passing run used a corrected standalone copy of the disposable
lab disk, not a clean reinstall of the final revision. An earlier fresh install
validated offline package transfer and guest boot but rejected the earlier
Bubblewrap invocation before running any fixture payload. QEMU shut down normally
after the passing run.

| Check | Result in the captured run |
|---|---|
| CPython | Separate stdout/stderr, syntax error, runtime exception and one successful unit test |
| Isolation | No exposed home, sensitive descriptors or external witness path; source write read-only; kernel prelude checks passed; IPv4, IPv6 and Unix sockets denied while parent listeners were accessible |
| CPU | 362,382 µs cumulative, 18 throttled periods; sampled cutoff exceeded its 350,000 µs target by 12,382 µs |
| Memory | 67,108,864-byte peak and one OOM kill; swap limit read back as zero |
| Scratch and output | Second scratch write returned `ENOSPC`; output limit triggered with truncation; 32-descriptor ceiling read back |
| Timeout and cancellation | 3,012 ms and 297 ms respectively, including cleanup; both leaves removed |
| Worker crash | SIGKILL after payload readiness; independent parent removed one active leaf and its staged files |
| Manifest | Changed source bytes denied before staging |

The four-task denial and sibling survival are from the separate cgroup fixture,
not an overload test of the sandbox's eight-task leaf. Socket denial was measured
with the filter in place; this report does not measure namespace-only network
isolation. Whole-service loss, concurrent workspace writers, runtime replacement,
and the complete production authorization/disclosure path remain unqualified.

### Fresh-disk reproduction of `cf08780`

The [first fresh-disk report](evidence/forge-sandbox-cf08780-fresh-kvm.json) used
an exact `git archive` of `cf087806c08d7b52a9054e5cc251460586f379f9`. The host
record identifies the archived files; this older guest did not independently
measure installed-file hashes. Installation and guest shutdown completed. The
cgroup, isolation, memory, timeout and cancellation checks passed, but the
normal case printed both expected streams and then hit the sampled CPU cutoff
at 362,592 µs. Its cgroup was removed and the run was not credited as successful.
The crash case was skipped and `measure --sandbox` returned 1. The source of
the extra CPU usage is not established; no limit was relaxed.

A [second boot of that same disk](evidence/forge-sandbox-cf08780-repeat-kvm.json)
passed the original campaign, including worker-crash cleanup. The normal case
used 100,553 µs of CPU; the CPU fixture stopped at 361,437 µs. This is a repeat
on one installation, not a second fresh-disk pass and not a resolution of the
first-boot CPU anomaly.

### Passing commit-pinned fresh install: `f51eb28`

The [first boot of a new disk](evidence/forge-sandbox-f51eb28-fresh-kvm.json)
passed `measure --sandbox --expect-revision` at
`f51eb2823bd0c99a9b4d2e9975bdafe351c7de80`. The guest's installed file hashes
matched the host's transfer record. The runtime fingerprint was unchanged
throughout the campaign. The normal case used 81,354 µs of CPU; the CPU fixture
was stopped at 355,082 µs (5,082 µs over its sampled threshold). The memory
fixture hit 64 MiB with one OOM kill; cancellation and timeout cleaned their
leaves in 321 ms and 3,015 ms respectively. The one-task startup probe recorded
one kernel denial in the actual sandbox leaf, no payload output and successful
cleanup. The worker-crash fixture passed again. This is a passing reproduction
of the lab campaign, not a whole-service crash or production integration pass.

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

`/run ID` can reconcile a journal entry when a trustworthy receipt is still
available. If lab provisioning fails,
verify which **lab** image the launcher was using, stop the guest normally, and
start with a new lab directory. Never switch to a daily or archived disk as a
workaround. Future uncertain runs must be inspected locally, not retried blindly.

After qualification and explicit experimental activation only:

1. Reproduce the pinned lab campaign on the target hypervisor.
2. Qualify the actual application-to-supervisor path on the intended guest,
   including the reviewed runtime check at launch, receipt reconciliation
   without replay, and verified cleanup. The disposable fixture's endpoint
   serves only its campaign; it is not a persistent service for a daily session.
3. In a separate experimental guest, run the mocked Responses and Chat
   Completions approval, disclosure and correction workflows, including TUI
   rendering and clean exit. Do not copy the daily store or OAuth profile.
4. Only after these checks may the owner provision independent authentication
   in the qualified Hello Forge guest.

Future demo prompts:

1. **Hello Forge:** “Create `hello_forge.py` with a Python program that prints
   exactly `Hello, Genesis Forge!`, then propose running it.” Approve the write
   and the exact run separately; inspect stdout locally before deciding whether to share.
2. **The First Correction:** create a tiny module and its tests with one intentional
   functional error. Approve one failing test run, review and approve the diff,
   then approve one new run over the new manifest. No automatic correction loop.

Sentinel remains out of scope. Start with a synthetic, read-only module and tests
that fit Workshop's existing 2 KiB per-file, 4 KiB per-turn and three-proposal
limits; split independent modules and review them across turns. Measure friction
before proposing a separate multi-file review and aggregate write budget. An
interactive Textual application and daily installation need separate qualification.
