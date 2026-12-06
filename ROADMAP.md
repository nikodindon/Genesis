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
- [x] Verify Windows OAuth assistant sign-in/cancellation, native console and clean reboot; create and structurally check private Day Zero backup (2026-12-05).
- [ ] Observe effective OAuth renewal in QEMU and test isolated backup restoration.

**Exit criteria:** Debian boots reliably in QEMU from the Windows host.

## Phase 1 — Linux foundation
- [ ] Configure hostname and normal user.
- [ ] Configure network connectivity.
- [ ] Install and enable OpenSSH.
- [ ] Verify host-to-guest SSH port forwarding.
- [ ] Install essential development tools.
- [ ] Install tmux.
- [x] Verify independent virtual terminals.
- [ ] Define VM backup and snapshot procedures.

**Exit criteria:** the guest is usable through its local console and SSH.

## Phase 2 — Genesis TUI
- [ ] Establish visual identity and layout.
- [x] Build the Textual conversation interface.
- [x] Add system/provider status panels.
- [x] Add streaming display, cancellation, and in-memory conversation history (Awakening).
- [x] Add model/provider pickers and persist their explicit selections independently of history.
- [x] Configure Genesis to launch on TTY1 after local login.
- [x] Keep TTY2 and other consoles available for normal logins.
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
- [x] Recover context after VM reboot (physical hardware still pending).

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

## Phase 7B — The Builder acceptance / Day Zero gate
- [x] Preserve offline private Day Zero backup; source and copy QCOW2 checks passed. See [results](docs/development/DAY_ZERO.md) for remaining qualification items.
- [ ] Preserve the archive untouched; qualify experimental execution on a separate disk with independent credentials, and verify recovery.
- [x] Implement Workshop preview: explicitly enabled text mutations, local diff and approval, SQLite audit and controlled restore.
- [x] Owner verified Workshop creation with Luna and Sol, approvals, editing and restore in Debian/QEMU without executing the files.
- [x] Add deterministic repeat blocking and automated Workshop concurrency coverage.
- [x] Owner verified restored transcript, colored diffs and ASCII approvals in native QEMU.
- [x] Add an inert Forge source manifest, prerequisite inventory and disposable VM recipe.
- [x] Automate signed Debian installer verification, offline provisioning and capture of bounded cgroup measurements.
- [x] Add an experimental lab-only Bubblewrap/seccomp launcher and fixed Python fixtures.
- [x] Prepare descriptor-relative workspace snapshots and commit-pinned laboratory evidence.
- [x] Add an opt-in unit-loss and task-saturation lab and bind local test previews to the measured runtime.
- [ ] Qualify the production lifecycle and dependency binding outside the disposable lab.
- [x] Measure supervisor `SIGKILL`, live task saturation and systemd restart with an independent witness in the KVM lab.
- [x] Implement the private lab link, non-replayable supervisor receipts and a read-only Genesis diagnostic.
- [x] Qualify supervisor loss through the real link; keep its recovered receipt uncertain and reject replay.
- [x] Add the Genesis run journal and receipt-only reconciliation.
- [x] Connect experimental local activation, structured tools and distinct execution and sharing decisions.
- [x] Run both simulated Hello Forge adapters and The First Correction through the real sandbox on a fresh KVM guest.
- [ ] Cover additional interruption points and qualify mocked integration on each target guest before enabling execution.
- [ ] Implement immutable intake, independent sandbox launcher and external supervision.
- [ ] Qualify Forge separately under an unprivileged disposable VM account; no model-driven program execution yet.

## Phase 8 — Daily-use environment / Console Workspace
- [ ] Support background tasks independent of TUI sessions.
- [ ] Recover interrupted tasks.
- [ ] Improve project continuity.
- [ ] Add health monitoring.
- [ ] Add user-controlled autonomy levels.
- [ ] Improve memory retrieval.
- [ ] Genesis Workspace Manager: validated configurable manifest, restore OpenCode project/session and Nova-Atlas view, launch media/games on demand, keyboard palette, clipboard and notifications; preserve getty and SSH.
- [ ] Genesis Sentinel: read-only live CPU/RAM/process/storage/network/sensor/GPU/systemd/journal monitor, bounded sampling and explicit missing data; later approved agent explanations.
- [ ] Qualify both against clean reboot, app failures, offline states, keyboard-only use and independent recovery. See [design](docs/architecture/WORKSPACE_AND_SENTINEL.md).
- [ ] Build a read-only Nova-Atlas Textual client against its V2 public API; add radio playback separately.
- [ ] Evaluate Jellyfin/music playback, development tools, documents and console web clients.
- [ ] Run a Daily Driver Challenge and prioritize observed friction.
- [ ] Qualify local/LAN inference, offline mode, quantized models and resource budgets; optional local STT/TTS with push-to-talk.

**Exit criteria:** Genesis can maintain ongoing projects across sessions and reboots.

## Phase 8B — Direct Graphics (QEMU first)
- [ ] Use a disposable Day Zero copy; inventory DRM/KMS, SDL, Mesa, audio and active seat capabilities.
- [ ] Test text games, SDL2 KMSDRM demo, Chocolate Doom/Freedoom, MPV DRM and RetroArch KMS; record success or limitations separately.
- [ ] Test legal DOS emulation, keyboard/gamepad, audio, frame pacing, VT recovery and SSH access without X11/Wayland.
- [ ] Qualify device permissions without root games or broad device access; keep optional graphics fallback.

**Exit criteria:** at least one direct graphics application and video/audio path tested, or explicit documented VM limitations and physical follow-up; no desktop required for ordinary use.

## Phase 9 — Graphical environment on demand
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

## Phase 11A — Genesis Portable (before internal installation)
- [ ] Compare Debian Live encrypted persistence with a full external USB SSD installation.
- [ ] Build a fresh reproducible image, without credentials, and test UEFI/OVMF boot and persistent updates in QEMU on a separate disk.
- [ ] Review external-only GPT/EFI/root layout, encryption, Secure Boot and recovery; verify target identity and protect internal Windows disk, including EFI and swap.
- [ ] Boot external media on spare hardware, then the daily laptop via one-time UEFI menu; verify persistence and return to Windows without internal disk writes.
- [ ] Qualify Wi-Fi, sound, GPU/KMS, battery, thermal behavior, suspend/resume and local/LAN models in private field trials.
- [ ] Run daily-driver tests; internal SSD installation remains a separate explicit decision.

**Exit criteria:** repeatable external boot, encrypted persistent state where configured, clean updates/recovery, and intact Windows installation. No production readiness inferred from a single boot.

## Phase 11B — Physical hardware / optional internal installation
- [ ] Produce a bootable installation image.
- [ ] Validate UEFI boot.
- [ ] Test on spare hardware.
- [ ] Validate physical network, storage, and GPU support.
- [ ] Document installation and recovery.
- [ ] Evaluate bare-metal deployment.

**Exit criteria:** Genesis boots on supported physical hardware and retains its memory and user-built environment.

See [Console-first vision and portable evolution](docs/architecture/CONSOLE_FIRST_VISION.md) for experiments, safety boundaries and acceptance details.
