# The Builder I — The Workshop

**Preview.** Tested on Linux with synthetic files and Bubblewrap; owner acceptance in QEMU is pending. Do not boot or modify the private Day Zero archive. Use a separate working QCOW2 (or a disposable copy), and do not let two guests refresh the same OAuth profile.

## Install and activate

In the guest, close Genesis and optionally use `/backup` before upgrading its store. Then, as the normal user:

```bash
cd "$HOME/Genesis"
git pull --ff-only origin main
bash scripts/qemu/install-genesis-debian.sh
bash scripts/qemu/install-genesis-debian.sh --check
mkdir -m 700 -- "$HOME/Genesis-Workspace"  # for a fresh demo directory
GENESIS_BUILDER_WORKSPACE="$HOME/Genesis-Workspace" \
  GENESIS_OAUTH_HEADLESS=1 "$HOME/.local/bin/genesis"
```

`/workspace` shows the active and candidate workspaces. Start in **Observer**;
existing `GENESIS_WORKSPACE` read configuration is independent. `/builder on`
shows the candidate path and requires a deliberate confirmation before it probes
the workspace. `/builder off` restores Observer immediately when idle. Activation
is not persisted. `/permissions` and `/tools` show the active policy. Model tool
availability still depends on the selected provider and model. The coarse-only
profile does not enable Builder. SQLite is required for mutation and recovery.

## Recipe on a non-Day-Zero working disk

1. In Observer, confirm `/tools` does not advertise any mutation. Enable Builder.
   Ask: « Crée dans ton workspace un programme Python nommé `hello_genesis.py`
   qui affiche `Hello, Genesis Builder!` ». Cancel or refuse the first proposal;
   verify no file exists. Retry and inspect the whole preview before approving.
2. Verify from a separate Bash session **without executing the file**:
   `cat "$HOME/Genesis-Workspace/hello_genesis.py"`. Request a small textual edit,
   inspect the diff, approve, and note the edit ID in `/changes`.
3. Use `/restore ID` for that edit, inspect the reverse diff and confirm. To test
   staleness, change the file manually **between** preview and approval, or try
   to restore an older edit after a newer write. The stale proposal must refuse.
   Do not run external editors during normal Workshop operation.
4. Ask Genesis to propose a tiny module and a test file, as two separate text
   creations. Review each and check the files from Bash. Do not run the proposed
   code as part of this recipe. Quit and reopen: no saved operations are replayed,
   and Builder must be enabled again. Verify `/exit` returns to Bash.

## Boundaries

- The model proposes `create_directory`, `write_file` (create only) or `edit_file`
  (full text replacement); the local modal supplies the diff for edits. No delete,
  recursive mkdir, move, shell, Python execution, packages or services. `list_files`
  and `read_file` still use the read-only worker; `.py` is treated as text only.
- The host validates the workspace and runs a **fixed trusted program** in Bubblewrap.
  Preview uses a read-only mount; commit mounts only the workspace writable. No
  inherited environment, host home, credentials, SQLite, host network, or device
  mounts. Runtime libraries are read-only; proposal data goes through stdin, never
  through the shell or interpreter source. A namespace or launch error never falls
  back to unsandboxed I/O. Use a fresh private workspace, not a checkout or home.
- Relative path validation is not the security boundary. The worker uses directory
  descriptors, no symlink following, mount identity checks, file type and link-count
  checks, and post-approval parent and file fingerprints. `write_file` uses
  no-replace publication; edits stage, sync and rename a temporary file. The edit
  precondition is not a kernel-level compare-and-swap against a hostile concurrent
  same-UID writer. The lock coordinates cooperating Workshop workers only; no
  concurrent editors, mounts or renames of the workspace during operations. Do not
  authorize a workspace shared with another process, user or network filesystem.
- Each file is limited to 2 KiB in UTF-8. At most three mutation proposals and
  4 KiB of proposed text per model turn, 256 existing workspace entries for growth,
  and 512 Workshop journal records per store. Control text and recognizable secrets
  are rejected; pattern detection is not data-loss prevention. Use synthetic data.
  Approved edits replace the file with a non-executable owner-only file (`0600`);
  directories are `0700`. This is not a permission-preserving code editor.
- The provider receives only a mutation status, not the local preview, backup,
  absolute workspace path or file contents read for the diff. The mutation tool
  arguments are not stored in the conversation journal. Before executing an approved
  edit, Genesis saves the old text in private SQLite. `/backup` therefore includes
  that text; protect backups and do not use `/delete` as a Workshop purge.

## Recovery

`/changes` lists numbered local entries (separate from chat exports). `/restore ID`
accepts a successful edit only when the exact recorded post-edit fingerprint still
matches. It creates a new proposal and needs a fresh approval. It never removes a
created file or directory. No action replays on startup, restore or `/resume`.

Ctrl+C before approval cancels without writing. Once commit starts, Genesis waits
for the bounded operation and its journal update; cancellation does not undo a commit.
If the turn is cancelled during commit, consult `/changes` for the actual disk outcome;
the conversation tool log can report the interrupted call as cancelled.
SQLite and the filesystem are not a single transaction. After a kill, power loss or
lost worker receipt, `proposed`, `executing` or `uncertain` may remain. Close Genesis,
inspect the target and journal locally, and do not retry blindly. Preserve a data
backup before manual recovery. A process killed during staging may leave a hidden
`.genesis-tmp-*` file; remove it manually only when no Workshop is running. Nothing
reads those files as recovery instructions. Creation and edit are not atomic across
multiple calls.

## The Builder II — The Forge (not available)

The trusted reader/writer is **not** a sandbox qualified for arbitrary programs.
There is no executor entry, capability flag, syntax-check tool or Python test-runner
for model output shipped here. Separate qualification must use a disposable VM and
synthetic sentinels. First measure whether the normal guest user actually has
delegated cgroup v2 controllers and reliable subtree termination; no assumptions
from root tests or from the read-only Bubblewrap probe.

A future runner needs its own disposable inputs and bounded scratch space, a minimal
read-only runtime, no host devices/home/credentials/service sockets/network, and
limits for wall time, CPU, memory, processes, open files, scratch size and output.
Qualification must repeat denial and cancellation tests with descendants, resource
exhaustion, output saturation, worker failure and crash cleanup. No shell is needed
for an initial structured interface. Keep execution disabled unless every required
control is demonstrated under the real unprivileged guest account. Sentinel is out
of scope for this milestone.
