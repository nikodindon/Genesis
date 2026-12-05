# The Builder I — The Workshop

The owner verified Workshop in Debian 13 under QEMU/WHPX: Luna and Sol created Python files (0600), overwrite protection and refusal worked, edits and reverse diffs were approved, and restore and double read/disclose approval worked. The hotfix restored the transcript; ASCII approvals and colored diffs were verified. Luna created `workshop_final.py` in one successful call (171 ms execution), then completed the response. A subsequent edit took 62 ms, excluding approval. The special final continuation after repeated calls remains unverified with live providers. No generated program ran. Do not boot or modify the private Day Zero archive.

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
- The provider receives a structured outcome (`status`, `operation`, `applied`,
  `retryable`, `message` and, on duplicates, `prior_status`), not the local preview, backup,
  absolute workspace path or file contents read for the diff. The mutation tool
  arguments are not stored in the conversation journal. Before executing an approved
  edit, Genesis saves the old text in private SQLite. `/backup` therefore includes
  that text; protect backups and do not use `/delete` as a Workshop purge.

## Automated hardening recipe

From a checkout with the project development dependencies and working Bubblewrap,
run as a normal user on Linux or a disposable guest. No real OAuth profile is used;
no fixture written by a model is executed. A Bubblewrap skip is not acceptance.

```bash
python -m pytest -q -rs tests/test_workshop.py tests/test_first_tools.py \
  tests/test_console.py tests/test_workshop_hotfix.py tests/test_terminal_exit.py
```

The concurrency tests pause on the actual approval callback, change a synthetic
target in another process, then release approval. They cover edits, reverse diffs
and no-replace creation; the identity, restart, cancellation and PTY tests are
separate. For the shortened native-console check, open an edit approval, inspect
the literal red/green diff and ASCII choices, then Page Up during a response and
press Ctrl+End to resume following. Check `/changes` and `/exit`.

For the transcript hotfix, reopen a long saved session without clearing memory.
Check that the latest text is visible, then use Page Up, Page Down and Ctrl+End.
Use `/builder on` and confirm **BUILDER ACTIVATION**; the heading should switch
to Builder. Ask to create a fresh synthetic text file. **CONTEXT SHARING**, if
shown, only permits sending the selected history; only **WORKSPACE WRITE
APPROVAL** permits creating the file. Verify the tool result and final reply are
visible, then check `/changes` and `/exit`. If the model does not propose a
write, no write approval or journal entry is expected.

### Repeated mutation proposals

An identical action/path/text is blocked within a turn even with a different call
ID, including in the same batch. This does not consume another proposal slot or
reuse approval. A genuinely different proposal still needs a fresh review. `/tool`
shows blocked attempts; `/changes` shows proposals that reached local approval.
After repeated duplicates, a mutation limit, or the turn reaching its tool budget,
Genesis can ask once for final text without tools, within the original timeout and
output budget. A provider may reject the request or fail to produce final text;
use the local journal as the source of truth. An uncertain commit stops further
mutations in that turn. Cancellation does not start a final continuation.

The original Luna run proved only that the file was created once and proposals
continued. Synthetic wire tests confirm both adapters had sent a terse status and
redacted arguments (`{}`); the OpenAI namespace also described read-only inventory.
These are plausible contributors, not proof of a Luna-specific defect. The new
wire tests show the structured outcome and actual absence of offered tools in the
final request, but cannot predict a live model's response.

### Future benchmark

Use the same fixed prompts, fixture bytes, tool limits and approval script for
Luna, Sol, Qwen and other endpoints, with a fresh workspace and turn per trial.
Run create, refuse, edit and stale-edit scenarios. Check final bytes and journal
statuses independently; score final text against confirmed outcomes, not style.
Record first text from turn start, inference across provider requests, and worker
execution separately from human approval. Keep fixtures and logs synthetic.
A provider-neutral report could be:

```json
{"schema":1,"revision":"example","provider":"fixture","model":"example","scenario":"create",
 "passed":true,"tool_calls":2,"redundant":1,"refusal_respected":null,"bytes_match":true,
 "first_text_ms":230,"inference_ms":900,"execution_ms":45,"approval_ms":200,
 "final_response_correct":true}
```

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

See [The Forge foundation and qualification plan](THE_FORGE.md) for the diagnostic
and disposable VM preparation. `/forge` is informational only.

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
