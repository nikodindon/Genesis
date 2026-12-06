# Genesis

### An operating system that grows with you.

Genesis is an experimental AI-native computing environment. It starts from a minimal Linux system and progressively builds, adapts, and evolves through interaction with its user.

Rather than providing a predefined desktop full of applications, Genesis explores a different model: a small Linux foundation, an AI agent as the primary interface, persistent memory, and tools that let the user build their own computing environment over time.

> Start with almost nothing. Build everything together.

**Windows 11 + QEMU:** follow the [First Boot guide](docs/development/FIRST_BOOT.md) for Debian 13, SSH, browserless OAuth, and opt-in TTY1 startup.

> **Signing in from a headless VM?** Follow the [tested Windows/QEMU OAuth walkthrough (French)](docs/development/OAUTH_QEMU.md). Use `genesis-contact login` over SSH, copy the authorization URL from Bash, forward the exact dynamic callback port, then open the Windows browser. This path succeeded on December 5, 2026; TTY1 startup and clean reboot were subsequently verified.

PowerShell 5.1 users with SSH key authentication can try `scripts/qemu/windows/connect-oauth.ps1`; the owner reports successful sign-in on Windows; cancellation was also verified; effective renewal in the VM remains pending. See the [native console guide](docs/development/CONSOLE.md) and the [Day Zero acceptance checklist](docs/development/DAY_ZERO.md).

**Project status — Forge sandbox lab (disabled in Genesis):** the owner verified Workshop creation, editing, restore and the transcript hotfix in Debian/QEMU. Genesis exposes no program runner or execution tools. Observer remains the default. See [The Builder guide](docs/development/THE_BUILDER.md) and [Forge qualification plan](docs/development/THE_FORGE.md). The verified [Day Zero backup](docs/development/DAY_ZERO.md) remains private and must not be used as the working disk.

The [automated Forge lab](docs/development/THE_FORGE.md#automated-debian-cgroup-lab) provisions a fresh Debian guest offline and measures cgroups with fixed fixtures. Its [experimental sandbox](docs/development/THE_FORGE.md#sandbox-fixture-campaign) is lab-only and does not enable execution in Genesis.

Qualification can pin the installed code to a Git commit and report a measured runtime fingerprint. In the lab, the launcher uses frozen workspace bytes and a local one-shot approval. Genesis itself still reports Forge as unavailable.

The optional [activation-gate lab](docs/development/THE_FORGE.md#activation-gate-lab) exercises unit restart, task saturation and a frozen-source preview using fixed fixtures. It does not activate Forge in Genesis.

The [Forge link lab](docs/development/THE_FORGE.md#forge-link-lab) adds a private Unix client, a supervisor-side receipt store, and a real sandbox fixture. Genesis can diagnose this link locally; execution remains unavailable to providers.

The [Forge bridge](docs/development/THE_FORGE.md#forge-bridge-and-receipts) adds a local journal and read-only `/runs` and `/run ID` commands. Looking up an interrupted run can recover its receipt but never reruns it.

## Try First Tools on Linux

Close older Genesis instances before upgrading a store; optionally run `/backup` first.
Genesis migrates existing stores to schema v7 on startup. To try the narrow profile
with an isolated session database and preferences (reuses the existing OAuth login):

```bash
source .venv/bin/activate
python -m pip install -e '.[oauth]'
recipe=$(mktemp -d "${TMPDIR:-/tmp}/genesis-first-tools.XXXXXX")
XDG_STATE_HOME="$recipe/state" GENESIS_DATA_DIR="$recipe/data" \
  GENESIS_PROVIDER=openai_oauth GENESIS_TOOL_COARSE_ONLY=1 genesis
```

Select **GPT-6 Luna** with `/models` if needed. Run `/tools`, `/permissions`, then
ask “Use `system_info` to identify the operating system without guessing.” `/inventory`
shows dated local observations, not live state. `/chronicle` records the first inventory
and `/export json` includes tool calls and results.

- `system_info` and `disk_info` can send OS, CPU, RAM and root-filesystem capacity without an extra confirmation. The coarse profile advertises only these two tools.
- `network_info` (local interface names and link state, no addresses) and `list_packages` (up to 50 installed dpkg package names) require approval to read and approval of the preview before sharing.
- In Observer, `list_files` and `read_file` require `GENESIS_WORKSPACE` pointing to a dedicated owner-only directory and a working `/usr/bin/bwrap`. Use synthetic or intentionally shareable files only. Reads are limited to `.txt`, `.md`, `.rst` and `.csv`; the text preview is at most 2 KiB. No links or special files are followed.
- Builder uses the separate `GENESIS_BUILDER_WORKSPACE` and must be enabled per process with `/builder on`. `run_command` is unavailable in every mode; there is no shell or root mode. Don’t run Genesis as root.

OpenAI OAuth uses native Responses with GPT-6 Luna and GPT-6.2 Sol verified live; other models need an
explicit capability from the catalog. For LiteLLM and llama-server, Genesis accepts
explicit function-calling metadata or a comma-separated model list in
`GENESIS_LITELLM_TOOL_MODELS` / `GENESIS_LLAMA_CPP_TOOL_MODELS`. Only list exact model IDs
after verifying that their deployment (and llama-server template) emits native streaming
calls and accepts tool results. The LAN adapters were tested with mocks, not live servers.
Unknown capability means chat only; Genesis never switches provider automatically.

Tool limits (`GENESIS_TOOL_ROUNDS`, `GENESIS_TOOL_CALLS`, `GENESIS_TOOL_SECONDS`,
`GENESIS_TOOL_CALL_SECONDS`, `GENESIS_TOOL_OUTPUT`) default to 4 tool rounds, 6 calls,
90 seconds per agent turn including approval, 5 seconds per action and 24,000 output
characters across the turn. Ctrl+C cancels the turn; saved observations are not rerun or
shared as raw model context. Final replies may summarize them and follow the existing
saved-context consent rule. See [the security boundaries](docs/architecture/OVERVIEW.md#first-tools).

## Principles

- **Minimal foundation:** begin with a small, reliable Linux installation.
- **AI as an interface, not a dependency:** Genesis should remain usable through Bash and SSH if the agent is unavailable.
- **Provider independence:** support ChatGPT plan usage via official OpenAI OAuth, LiteLLM (including OpenRouter), and local or remote llama.cpp.
- **Persistent evolution:** remember sessions, projects, decisions, and system state.
- **User control:** sensitive system changes require explicit approval.
- **Reproducibility:** record changes and make recovery possible.

## Long-term vision

**Console first · Keyboard first · Local first · AI native · Graphics on demand.**

Genesis aims to support daily work through TTYs, optional local models, Nova-Atlas news and radio, Jellyfin/music, direct DRM/KMS games and video, and optional graphical sessions. After QEMU qualification, a persistent external USB installation is planned before any internal SSD migration. The planned [Genesis Workspace Manager and Genesis Sentinel](docs/architecture/WORKSPACE_AND_SENTINEL.md) restore keyboard-first workspaces and provide live system monitoring. See [the console-first and portable vision](docs/architecture/CONSOLE_FIRST_VISION.md) and [roadmap](ROADMAP.md). These are future experiments, not shipped features.

## Initial architecture

```text
Windows 11 / Linux host
        |
       QEMU
        |
  Minimal Debian guest
        |
  +-----------------+-----------------+
  |                 |                 |
TTY1: Genesis TUI  SSH / Bash       Diagnostic CLI
  | (planned)                         |
  +---------------+-------------------+
                  |
           Genesis runtime
                  |
                  +-- Provider interface: OpenAI OAuth / LiteLLM / llama.cpp
                  +-- Genesis memory: local SQLite
```

The TUI, agent runtime, and Linux system are separate layers. The first milestone is a working development VM with independent console and SSH access.

## Repository layout

```text
.
├── docs/
│   ├── architecture/
│   ├── development/
│   └── decisions/
├── scripts/
│   └── qemu/
│       ├── windows/
│       └── linux/
├── src/genesis/
│   ├── __init__.py
│   ├── __main__.py
│   └── app.py
├── tests/
├── .env.example
├── .gitignore
├── LICENSE
├── pyproject.toml
├── ROADMAP.md
└── README.md
```

## Quick start: Genesis

Requirements: Python 3.11 or newer.

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
python -m genesis
```

### Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[oauth]'
python -m genesis
```

On Linux, Genesis reuses the default credentials from `genesis-contact`. If you are not signed in, enter `/login` with a browser available on the same machine, or use `genesis-contact login` beforehand. A browser is not needed to chat after sign-in. On Windows, use configured LAN providers; the OAuth credential store currently requires Linux.

| Command | Action |
|---|---|
| `/help` | Show available commands |
| `/login` / `/logout` | Authorize or disconnect the ChatGPT profile |
| `/models` or **F2** | Refresh the active catalog and pick a model |
| `/providers` or **F3** | Pick a provider; confirm before carrying history to another provider |
| `/status` | Show current connection, model, and runtime state |
| `/new [TITLE]` | Start a new saved conversation without deleting the former one |
| `/exit` | Return to your shell |

**Ctrl+C** cancels a generation or exits when idle. Incomplete responses are visibly marked and excluded from subsequent conversation context. The panel shows time to first displayed text and total duration; it does not estimate token throughput. Explicit provider/model choices are saved in `~/.local/state/genesis/selection.json` (or under `$XDG_STATE_HOME`).

### Local sessions, memories, and Chronicle

| Command | Action |
|---|---|
| `/sessions`, `/resume [ID]` | Pick a saved session, or resume by unique ID/prefix |
| `/rename TITLE`, `/delete` | Rename the active session, or delete it after confirmation |
| `/export [md\|json]` | Export the entire session, with generation statuses and model/provider metadata |
| `/remember TEXT`, `/remember #ID TEXT` | Add or edit an explicit user memory |
| `/memory`, `/forget ID` | Read or delete a user memory; these are never sent to providers |
| `/chronicle`, `/chronicle add TEXT`, `/chronicle export` | Read the historical journal, add a dated manual event, or export Markdown |
| `/backup` | Write a consistent SQLite snapshot using SQLite's backup API |

Genesis resumes the last active session on launch. The TUI shows the latest 40 turns and exports the complete history. The model receives at most the latest 12 consecutive completed turns within a 24,000-character budget including the new prompt. This is a conservative character limit, not a provider token limit. Genesis reports when part of the history is omitted and asks before sending previously unshared turns to a destination, including on the first reuse after restart. A failed or cancelled turn can keep partial text; a hard interruption retains the started prompt and interruption status, but may lose buffered response text.

Data lives in `$XDG_DATA_HOME/genesis` or `~/.local/share/genesis` by default. Override with `GENESIS_DATA_DIR`, using a dedicated directory outside Git with owner-only permissions (Unix: `0700`, files `0600`). Exports and snapshots are saved under `exports/` there. Credentials remain outside SQLite. Recognizable credential patterns are redacted on save and from prompts before sending, but this is not a comprehensive secret detector: **never paste secrets into a prompt, title, memory, or Chronicle entry**. The store is private, not encrypted. Logical deletion does not erase existing backups or exports.

Use `/backup` rather than copying the open `memory.sqlite3` file: the snapshot includes committed transactions even if the source uses WAL. To restore, quit Genesis, make a **new** private data directory, copy the snapshot to `memory.sqlite3` inside it with mode `0600`, then launch with `GENESIS_DATA_DIR` pointing to that directory. Backups and exports may contain private conversations and should be protected accordingly.

**One TUI per local data directory.** A second `genesis` process using the same directory exits with a clear error; use a different `GENESIS_DATA_DIR` to run a separate instance. The OS releases the lock on exit or crash; do not remove `instance.lock` while Genesis is running. Close older Genesis processes before upgrading; pre-hardening releases did not follow this lock. Editing the live database externally and sharing it across machines or over a network filesystem are unsupported.

## QEMU development VM

The initial guest target is Debian Stable, x86-64, without a desktop environment.

Suggested starting resources:

| Resource | Initial value |
|---|---:|
| vCPU | 4 |
| RAM | 4 GiB |
| Virtual disk | 30 GiB QCOW2 |
| Network | User-mode NAT |
| Guest | Debian Stable minimal |
| Console | Text mode / Genesis on TTY1 |
| Remote access | OpenSSH |

### Windows 11 host

1. Install a 64-bit QEMU build from the [official QEMU download page](https://www.qemu.org/download/). Windows builds are also listed at [qemu.weilnetz.de](https://qemu.weilnetz.de/).
2. Make sure `qemu-system-x86_64.exe` and `qemu-img.exe` are available in `PATH`.
3. Enable **Windows Hypervisor Platform** in Windows Features (`optionalfeatures.exe`) and reboot if requested. QEMU's WHPX backend is documented in the [QEMU WHPX documentation](https://www.qemu.org/docs/master/system/whpx.html).
4. Download the Debian AMD64 netinst ISO from [debian.org/distrib](https://www.debian.org/distrib/). Verify its checksum using Debian's published checksums.
5. Create a workspace, for example `D:\Genesis\vm` and `D:\Genesis\iso`.
6. Copy the ISO to `D:\Genesis\iso\debian-netinst.iso`.
7. Run the disk creation script and then the installer script from `scripts/qemu/windows/`.

Example:

```powershell
.\scripts\qemu\windows\create-disk.ps1 -DiskPath "D:\Genesis\vm\genesis-dev.qcow2"
.\scripts\qemu\windows\install-vm.ps1 -DiskPath "D:\Genesis\vm\genesis-dev.qcow2" -IsoPath "D:\Genesis\iso\debian-netinst.iso"
```

After installing Debian, shut down the guest and launch it from the virtual disk:

```powershell
.\scripts\qemu\windows\run-vm.ps1 -DiskPath "D:\Genesis\vm\genesis-dev.qcow2"
```

The scripts forward `127.0.0.1:2222` on the host to guest port `22`, so SSH is not exposed to the LAN. Once OpenSSH Server is installed and running in Debian, connect with:

```powershell
ssh your-linux-user@127.0.0.1 -p 2222
```

The scripts use QEMU's WHPX accelerator by default. If WHPX is unavailable on a particular host, try `-Accelerator tcg` for compatibility (it will be much slower).

### Linux host

On Debian or Ubuntu:

```bash
sudo apt update
sudo apt install qemu-system-x86 qemu-utils ovmf
```

For KVM acceleration, ensure hardware virtualization is enabled and `/dev/kvm` is available. Then:

```bash
chmod +x scripts/qemu/linux/*.sh
./scripts/qemu/linux/create-disk.sh "$HOME/Genesis/vm/genesis-dev.qcow2"
./scripts/qemu/linux/install-vm.sh "$HOME/Genesis/vm/genesis-dev.qcow2" "$HOME/Genesis/iso/debian-netinst.iso"
```

After installing Debian:

```bash
./scripts/qemu/linux/run-vm.sh "$HOME/Genesis/vm/genesis-dev.qcow2"
```

The Linux scripts use KVM when `/dev/kvm` is available and otherwise fall back to QEMU's TCG software emulation.

### Debian guest installation notes

During installation:

- Choose the standard text or graphical installer.
- Set the hostname to `genesis`.
- Create a normal user.
- Use guided partitioning on the virtual disk.
- At software selection, deselect desktop environments.
- Select **SSH server** and **standard system utilities**.
- Complete installation and reboot.

Inside the guest:

```bash
sudo apt update
sudo apt install openssh-server tmux git curl wget ca-certificates \
  python3 python3-venv python3-pip build-essential sqlite3
sudo systemctl enable --now ssh
```

QEMU's user-mode network forwards host port 2222 to the guest's SSH port 22. No bridged network is required for the first prototype.

## TTYs, SSH, and tmux

Genesis is intended to use the Linux virtual console `tty1` for its welcome interface. Other virtual terminals remain ordinary Linux login consoles:

| Console | Intended use |
|---|---|
| `tty1` | Genesis TUI |
| `tty2` | Bash / administration |
| `tty3` | Development |
| `tty4` | Monitoring |
| `tty5`–`tty6` | Additional consoles |

Switching virtual terminals commonly uses `Ctrl+Alt+F1` through `Ctrl+Alt+F6`. The exact key combination can depend on the host terminal and QEMU frontend.

SSH sessions are independent pseudo-terminals; they do not consume one of the local virtual consoles.

`tmux` provides persistent terminal sessions:

```bash
tmux new -s development
# Detach: Ctrl+B, then D
tmux ls
tmux attach -t development
```

Long-running daemons should eventually be managed by `systemd`, not kept alive only inside tmux.

## Configuration and LLM providers

The TUI exposes three providers through the same runtime interface:

| Provider | Transport | Authentication |
| --- | --- | --- |
| `openai_oauth` (first priority) | Official OpenAI Responses API | Sign in with ChatGPT, eligible plan usage |
| `litellm` | OpenAI-compatible Chat Completions | Configurable LAN URL and API key |
| `llama_cpp` | OpenAI-compatible Chat Completions | Configurable local/LAN llama-server URL, optional key |

OpenAI OAuth will follow the official [open-source integration](https://developers.openai.com/siwc/token-sharing-open-source), including the self-hosted VM flow. Discover models from the authenticated account rather than hardcoding GPT-6 Luna or any other model. ChatGPT plan usage is subject to eligibility and quotas; it is not ordinary API-key billing. No automatic fallback to a paid API or another provider. See [provider architecture](docs/architecture/OVERVIEW.md#model-providers).

Set these variables in the TUI's environment (see `.env.example`; loading is not automatic):

| Provider | Settings |
|---|---|
| `openai_oauth` | `GENESIS_OPENAI_PROFILE` (default: `default`), `GENESIS_OPENAI_MODEL` (optional) |
| `litellm` | `GENESIS_LITELLM_BASE_URL`, `GENESIS_LITELLM_MODEL`, `GENESIS_LITELLM_API_KEY` (if required) |
| `llama_cpp` | `GENESIS_LLAMA_CPP_BASE_URL`, `GENESIS_LLAMA_CPP_MODEL`, `GENESIS_LLAMA_CPP_API_KEY` (if required) |

Use the API base URL reachable from Genesis (typically ending in `/v1`), not `/chat/completions`. `GENESIS_PROVIDER` optionally overrides the saved provider at launch; leave it unset to resume the last choice. An explicitly saved model takes precedence over the configured default for that provider. If neither is set, ChatGPT prefers `gpt-6-luna` **only if returned by its catalog**. There is no automatic provider fallback. Prefer HTTPS or a trusted private network and never commit keys or place OAuth tokens in the environment file.

### First Contact: ChatGPT plan diagnostic on Linux

Use a terminal on the **Linux desktop where your browser runs**, not an SSH session on a different machine. No GPU is needed. The CLI remains independently usable for diagnosis.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[oauth]'
genesis-contact login
genesis-contact status
genesis-contact models
genesis-contact ask
```

In the browser, choose your ChatGPT account and workspace, authorize **Genesis**, and consent to ChatGPT plan usage. Return to the terminal when the browser confirms the callback. If the browser does not open automatically, open the displayed authorization link **on the same desktop**. Do not copy the callback URL or credentials. If plan permission was not granted, use `genesis-contact login --consent` to explicitly request consent again. Use `genesis-contact --profile <label> login` to add a separate registration.

`ask` offers a picker populated from your account, preferring a listed Luna entry if present. For scripts, use `genesis-contact ask --model '<listed-id>' --prompt 'Say hello to Genesis.'`. Each invocation starts a separate diagnostic conversation. Ctrl+C cancels the local stream. There is no API-key or provider fallback. To manage plan or credit permissions, see [ChatGPT usage settings](https://chatgpt.com/settings/usage).

To check persistence, open a new terminal, reactivate `.venv`, and run `genesis-contact status` and `genesis-contact models` without signing in again. `genesis-contact renew` tests rotation when the authorization server allows it; if it is too early, retry later. Normal requests renew automatically near expiry. `genesis-contact logout` attempts revocation before clearing local tokens, and reports if remote revocation could not be confirmed. The private Linux store is `~/.config/genesis/auth/`; do not copy it into a workspace or back it up with project data.

On December 5, 2026, the initial Linux trial verified login, consent, catalog discovery, credential reuse, and real completed responses from GPT-6 Luna and GPT-6.2 Sol. The later Remembrance recipe verified effective automatic renewal without signing out. The diagnostic remains focused on OpenAI OAuth; select LAN providers in the TUI.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Formatting and linting:

```bash
ruff check .
ruff format --check .
```

## Safety model

Genesis must not give an LLM unrestricted root access. The planned model is:

1. Read-only inspection by default.
2. Workspace-scoped file changes.
3. Explicit approval for package, service, and system configuration changes.
4. Additional confirmation and recovery safeguards for destructive operations.
5. Auditable operation logs and independent backups.

The base Linux system must remain usable if the agent or TUI crashes.

## Roadmap

See [ROADMAP.md](ROADMAP.md) for milestones and completion criteria.

## License

Genesis is released under the MIT License. See [LICENSE](LICENSE).
