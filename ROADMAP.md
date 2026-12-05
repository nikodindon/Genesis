# Genesis Roadmap

The roadmap describes intended milestones. A checkbox should only be marked complete when the feature is implemented and its completion criteria are met.

## Phase 0 — Repository and development environment
- [ ] Create the public GitHub repository.
- [ ] Publish the initial scaffold and MIT license.
- [ ] Install QEMU on the Windows 11 development host.
- [ ] Enable and verify WHPX.
- [ ] Download and verify the Debian Stable AMD64 netinst ISO.
- [ ] Create the first QCOW2 virtual disk.
- [ ] Install a minimal Debian guest.
- [ ] Verify persistent VM boot and document the exact host setup.
- [x] Prepare the Windows First Boot guide, Debian installer, and headless OAuth UI.
- [x] Owner verified Windows 11 / WHPX boot, manual SSH OAuth and live Luna in QEMU.
- [ ] Run the Windows OAuth assistant and native console polish acceptance, then create Day Zero.

**Exit criteria:** Debian boots reliably in QEMU from the Windows host.

## Phase 1 — Linux foundation
- [ ] Configure hostname and normal user.
- [ ] Configure network connectivity.
- [ ] Install and enable OpenSSH.
- [ ] Verify host-to-guest SSH port forwarding.
- [ ] Install essential development tools.
- [ ] Install tmux.
- [ ] Verify independent virtual terminals.
- [ ] Define VM backup and snapshot procedures.

**Exit criteria:** the guest is usable through its local console and SSH.

## Phase 2 — Genesis TUI
- [ ] Establish visual identity and layout.
- [x] Build the Textual conversation interface.
- [x] Add system/provider status panels.
- [x] Add streaming display, cancellation, and in-memory conversation history (Awakening).
- [x] Add model/provider pickers and persist their explicit selections independently of history.
- [ ] Configure Genesis to launch on TTY1.
- [ ] Keep TTY2 and other consoles available for normal logins.
- [x] Support exiting to the launching shell and manually relaunching Genesis.

**Exit criteria:** booting the guest presents Genesis while preserving normal Linux access.

## Phase 3A — First Contact: first real conversation
- [x] Define a shared streaming provider interface, normalized errors, and cancellation.
- [x] Add a Linux diagnostic for official Sign in with ChatGPT, private credential storage, refresh, and logout.
- [x] Implement authenticated model discovery, a CLI picker, and completion-checked Responses streaming.
- [x] Confirm live login, consent, catalog, credential reuse, and completed responses (GPT-6 Luna and GPT-6.2 Sol, December 5, 2026).
- [x] Observe automatic token renewal against the live service without signing out (Remembrance recipe).
- [ ] Verify revocation against the live service.

**Exit criteria:** Genesis streams and completes a real response using the signed-in user's ChatGPT plan, without any paid API-key fallback.

## Phase 3B — Three interchangeable providers
- [x] Add per-provider environment configuration and expose selection to the TUI.
- [ ] Validate the official OAuth transfer flow on a self-hosted VM.
- [x] Add a shared OpenAI-compatible Chat Completions adapter in Python.
- [ ] Connect to LiteLLM.
- [ ] Support model aliases and streaming.
- [ ] Handle network errors, rate limits, and unavailable models.
- [ ] Add direct llama-server compatibility for local and LAN endpoints.
- [x] Add explicit provider switching without losing local conversation history (tested with fake providers).
- [x] Verify startup, real ChatGPT conversation, context, model switching, `/new`, and return to Bash on a Linux laptop (`8658f36`).
- [ ] Verify both LAN endpoints in the live TUI.
- [ ] Test all three backends with mocked responses and separately with real credentials/endpoints; never silently fall back to billed API usage.
- [ ] Keep credentials out of source control.

**Exit criteria:** all three providers work against real endpoints, and the user can explicitly switch provider and model within one session without losing its Genesis history.

## Phase 4 — Agent harness (First Tools preview)
- [x] Implement the bounded agent loop and native Responses / Chat Completions adapters.
- [x] Define typed tool schemas, permission checks, timeouts, output limits, and structured logging.
- [x] Add opt-in, sandboxed workspace reads and read-only system inspection.
- [x] Verify a live native tool call and continuation with GPT-6 Luna.
- [x] Verify GPT-6.2 Sol with standard capability selection and preserve cancelled calls.
- [ ] Complete the interactive First Tools recipe and live LiteLLM / llama-server checks.
- [ ] Evaluate write and command isolation in QEMU; both capabilities stay disabled on the laptop.

**Exit criteria:** the agent can safely inspect and modify a restricted workspace.

## Phase 5 — Persistent memory (Remembrance)
- [x] Implement versioned SQLite migrations, private local storage, and a WAL-safe backup command.
- [x] Persist and resume sessions and turn status; add rename, deletion, and Markdown/JSON export.
- [x] Store explicit, editable local-only user memories and dated Chronicle events with provenance.
- [x] Bound model context separately from stored history and confirm unshared history before sending.
- [x] Add storage foundations for system inventory, projects, decisions, tasks, and environment changes.
- [x] Verify real OpenAI TUI context recovery after full process exit and restart.
- [x] Reject stale and duplicate finalizations and enforce one TUI per data directory.
- [x] Migrate and verify a populated database from `759ae74`; test consistent backups under concurrent writes.
- [ ] Verify resume after a physical reboot.
- [ ] Store project records and decisions.
- [x] Store dated coarse system inventory snapshots, separate from live state.
- [ ] Add searchable memory and session summaries.
- [ ] Recover context after reboot.

**Exit criteria:** Genesis can resume work and accurately distinguish remembered information from current system state.

## Phase 6 — System awareness
- [ ] Detect CPU, RAM, storage, filesystems, and network.
- [ ] Inspect packages and systemd services.
- [ ] Expose structured inventory to the agent.
- [ ] Compare stored inventory with actual state.
- [ ] Add resource-aware recommendations.

**Exit criteria:** Genesis can explain the actual state and capabilities of its Linux environment.

## Phase 7 — Controlled system construction
- [ ] Propose package changes.
- [ ] Require approval for system modifications.
- [ ] Install packages through deterministic system tools.
- [ ] Create and test applications.
- [ ] Manage systemd services safely.
- [ ] Record before/after state and operation results.
- [ ] Define rollback and recovery workflows.

**Exit criteria:** Genesis can build, test, document, and safely recover a small system-level change.

## Phase 8 — Daily-use environment
- [ ] Support background tasks independent of TUI sessions.
- [ ] Recover interrupted tasks.
- [ ] Improve project continuity.
- [ ] Add health monitoring.
- [ ] Add user-controlled autonomy levels.
- [ ] Improve memory retrieval.

**Exit criteria:** Genesis can maintain ongoing projects across sessions and reboots.

## Phase 9 — Graphical environment
- [ ] Evaluate Wayland compositors.
- [ ] Define graphical session management.
- [ ] Build a minimal graphical session.
- [ ] Create a Genesis dashboard.
- [ ] Evaluate browser-based access.
- [ ] Evaluate Sunshine/Moonlight streaming.

**Exit criteria:** a graphical environment is available without removing console and SSH access.

## Phase 10 — Adaptive and reproducible system
- [ ] Define declarative system state.
- [ ] Investigate Nix/Guix and OSTree-style deployments.
- [ ] Investigate Btrfs snapshots.
- [ ] Create reproducible system profiles.
- [ ] Add transactional updates and rollback.
- [ ] Allow the agent to create new capabilities under policy.

**Exit criteria:** system evolution is auditable, reproducible, and recoverable.

## Phase 11 — Physical hardware
- [ ] Produce a bootable installation image.
- [ ] Validate UEFI boot.
- [ ] Test on spare hardware.
- [ ] Validate physical network, storage, and GPU support.
- [ ] Document installation and recovery.
- [ ] Evaluate bare-metal deployment.

**Exit criteria:** Genesis boots on supported physical hardware and retains its memory and user-built environment.
