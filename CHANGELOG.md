# Changelog

All notable changes to Genesis will be documented here.

## The Forge final assembly

- Add explicit lab-only Forge activation, `check_python`, `run_python` and `run_tests` through the existing agent, and separate default-Deny execution and sharing approvals. Keep the existing sandbox, journal, turn budgets and disabled `run_command`.
- Add an offline, commit-pinned Textual qualification campaign with the real Responses and Chat Completions serializers.

## The Forge agent bridge lab

- Exercise supervisor loss during a real Unix request, then verify cleanup, an uncertain receipt and rejection of the spent ID after restart.
- Add a versioned local Forge journal, frozen-preview binding, read-only receipt reconciliation, and `/runs` and `/run ID`. Test result projection with the Responses and Chat Completions serializers without enabling provider execution.

## The Forge integration lab

- Add a versioned private Unix link and bounded supervisor-side SQLite receipts for fixed sandbox fixtures. Genesis can diagnose the link via `/forge`; activation, provider execution and sharing remain unavailable.

## The Forge activation gate lab

- Add an independent witness for forced supervisor loss and restart, a bounded task-saturation fixture, and a lab-only binding of frozen workspace bytes to a reviewed runtime and resource profile. Genesis execution and provider disclosure remain disabled.
- Record two passing fresh-disk KVM campaigns, including execution from a frozen dependency after supervisor restart. Consume lab approvals on the first dispatch attempt, even if execution is refused or fails.

## The Forge reproducibility gates

- Add commit-pinned fixture transfer and guest hash checks, runtime fingerprints and a strict task-limit startup probe. Prepare bounded, immutable, descriptor-relative workspace snapshots. None of these changes connects execution to Genesis.

## The Forge sandbox lab

- Add a lab-only CPython launcher with exact-byte staging, a cgroup startup gate, Bubblewrap, seccomp and bounded local results. Extend the Debian lab with pinned package transfer and synthetic probes. No Genesis or provider execution tools are enabled.

## The Forge cgroup lab

- Add offline Debian netinst automation with signed media verification and a dedicated non-root systemd probe for CPU, memory, task limits and subtree termination. Keep the model runner and Forge activation unavailable.

## The Forge foundation (disabled)

- Add a bounded manifest for exact Python source bytes and explicit dependencies, a read-only prerequisite diagnostic, and a fresh offline QEMU lab launcher.
- `/forge` reports unavailability; no execution tools, backend, activation, schema changes or qualification claims. The owner confirmed the Workshop hotfix in native QEMU, including a Luna write followed by a completed response.

## Workshop Hardening Hotfix

- Keep zero-width ASCII scrollbars but remove the stable gutter from the ASCII transcript. Textual 1.0 otherwise clips the transcript contents to zero columns. Modern terminals keep their existing gutter.
- Show Observer or Builder in the conversation heading and distinguish context sharing, Builder activation and write approval. Add visible-render and Bash/PTY regressions for long saved conversations at 160×45 and 80×25.

## The Workshop Hardening

- Record the owner's QEMU verification of Workshop creation, edit, restore and read/disclose approvals. The hardening itself has a separate synthetic test recipe.
- Return explicit mutation outcomes, block identical proposals per turn, and attempt one text-only continuation after a Workshop tool limit. No implicit retry or execution.
- Separate approval and execution timing in the local journal (SQLite v7), show exact restore commands, color literal diffs, and follow new transcript activity without pulling the reader out of history.

## The Workshop preview

- Added opt-in Builder mode with bounded directory and text-file creation, edit diffs, and one approval per operation. Observer remains the default; Forge and `run_command` are disabled.
- SQLite v6 records Workshop decisions and saves approved pre-edit text for a user-approved restore, bound to the exact post-edit fingerprint. No automatic replay. Linux fixture tests do not constitute owner validation in QEMU.

## Day Zero — 2026-12-05

- Owner verified native console autostart, independent TTYs/SSH, Full HD and font persistence, clean reboot and SQLite recovery.
- Verified Windows OAuth helper sign-in and cancellation without affecting the active profile; actual VM renewal remains pending.
- Clean terminal exit fix `4396ea3` verified on QEMU; 66 tests reported passing by OpenCode.
- Private standalone QCOW2 backup (2.51 GiB, 30 GiB virtual) created; source and copy passed structural checks and SHA256 was computed. Restore test still pending.
- Model writes and command execution remain disabled. See [Day Zero results](docs/development/DAY_ZERO.md).

## First Boot Polish

- Added a PowerShell 5.1 SSH OAuth assistant and a private structured CLI mode; retained the validated manual path. The assistant still requires real Windows acceptance.
- Added an ASCII border profile for `TERM=linux`, compact tool rows with `/tool` details, safe Markdown display, keyboard history navigation and a local dashboard (`F4`).
- Kept startup after login on TTY1 opt-in and documented [Day Zero acceptance and backup](docs/development/DAY_ZERO.md).

## First Boot — Windows QEMU trial (2026-12-05)

- Owner confirmed Debian 13.8 boot from QCOW2 on Windows 11 with QEMU 11.1.0, SSH access and the Genesis TUI at `1267e44`.
- Confirmed headless ChatGPT OAuth end to end using `genesis-contact login` in SSH Bash, a second Windows SSH tunnel on the dynamic callback port, and a Windows browser. No token transfer was required. The TUI reused the resulting credentials.
- Confirmed a completed GPT-6 Luna response with sequential native `system_info` and `disk_info` calls inside the VM; SQLite status was saved. See the [tested OAuth walkthrough](docs/development/OAUTH_QEMU.md).
- Documented copy/paste limitations, callback port mismatch and connection refusal; proposed a Windows OAuth helper as future work. Autostart, other TTYs, VM-specific renewal, reboot recovery and live LAN providers remain unverified.

## First Boot preparation

- Added an offline-safe first-run provider chooser and `/setup`.
- Added ephemeral headless OAuth instructions for the Windows browser and a loopback-only SSH tunnel, without changing code exchange or token validation.
- Added a Debian guest venv installer and optional authenticated TTY1 launch; revised QEMU helpers and documented installation and offline backups. Full Windows/QEMU acceptance remains pending; see the subsequent trial above.

## First Tools Hardening

- Enabled native tools for the exact `gpt-6.2-sol` catalog entry based on the real Responses recipe of 2026-12-05; explicit catalog declarations override verified evidence.
- SQLite v5 journals the accepted batch before dispatch, with metadata only. Cancelled and unstarted calls remain visible without arguments or observations, and confirmation and execution times are recorded separately where measured.

## Unreleased — First Tools preview

- Added bounded, provider-neutral native tool calling, deterministic read-only policy and two separate approvals for detailed reads and disclosure.
- Added four fixed Linux system collectors and two optional Bubblewrap-isolated workspace readers. Model-driven writes and program execution remain disabled.
- Added tool status and results to the Textual transcript, `/tools`, `/permissions`, and `/inventory`.
- Schema v4 stores structured calls against immutable generation identities; restoration never replays raw observations or reruns tools. Dated coarse snapshots use the existing inventory records and register the first discovery in Chronicle.
- Verified a live GPT-6 Luna `system_info` round trip through official Responses with temporary local history. Full interactive acceptance and live LAN checks are pending.

## Remembrance

- Added private local SQLite sessions, automatic resume, complete turn metadata and status, Markdown/JSON exports, and consistent SQLite backups.
- Added explicit local user memories, dated Chronicle entries with provenance, rudimentary storage for future project/system records, and bounded context with permission before sharing saved turns.
- Hardened generation finalization: SQLite schema v3 adds a stable identity to every turn, and finalization atomically requires the original row, session, generation and unfinished state. Late or duplicate results are rejected, even when SQLite reuses a numeric ID.
- Limited the TUI to one process per local data directory. An OS-held lock prevents a second instance from treating a live draft as interrupted; it is released on process exit or crash.
- Renamed Genesis' preview and transcript helpers to avoid shadowing Textual's internal flush and logging methods.
- Confirmed real automatic OpenAI OAuth token renewal without signing out during the Remembrance recipe. Rechecked a real Luna conversation and session recovery in separate processes after hardening.

## Awakening

- Connected the Textual console to the Genesis runtime: streaming, cancellation, in-memory history, model/provider pickers, and saved selections.
- Reused the First Contact OAuth store and exposed separate LiteLLM and llama-server configurations, without automatic fallback.
- Added connection status, elapsed response times, and plain-text rendering of model output. Incomplete streams are kept out of conversation history.
- Commit `8658f36` was validated on the owner's Linux GTX 1050 laptop: startup, real ChatGPT conversation, context continuity, changing models, `/new`, and exiting to Bash. LiteLLM and llama-server still need live validation.

## First Contact — 2026-12-05

- Added a Textual-independent conversation runtime with in-memory history and stream cancellation.
- Added `genesis-contact` for official ChatGPT plan OAuth on Linux, secure local credentials, account-specific model discovery, streaming, renewal, and logout.
- On December 5, 2026, Genesis first communicated with GPT-6 Luna (`Hello, Genesis!`) and GPT-6.2 Sol. Longer responses completed on both models and saved OAuth credentials were reused across CLI calls on a Linux laptop. Token renewal was verified later, during the Remembrance recipe.
- Added a shared Python Chat Completions adapter for LiteLLM and llama-server.

## [0.1.0] - Initial scaffold

- Added project documentation and initial architecture.
- Added MIT license.
- Added Python package skeleton.
- Added initial Textual console prototype.
- Added Windows QEMU helper scripts.
- Added Linux QEMU helper scripts.
- Added initial roadmap and contribution guidelines.

This release does not yet include an LLM client, agent tool execution, persistent memory, or automatic TTY startup.
