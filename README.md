# Genesis

### An operating system that grows with you.

Genesis is an experimental AI-native computing environment. It starts from a minimal Linux system and progressively builds, adapts, and evolves through interaction with its user.

Rather than providing a predefined desktop full of applications, Genesis explores a different model: a small Linux foundation, an AI agent as the primary interface, persistent memory, and tools that let the user build their own computing environment over time.

> Start with almost nothing. Build everything together.

**Project status:** early scaffold / prototype preparation. The repository currently contains a small Python TUI shell and development scripts. It does not yet install or manage Linux, execute agent tools, or connect to an LLM.

## Principles

- **Minimal foundation:** begin with a small, reliable Linux installation.
- **AI as an interface, not a dependency:** Genesis should remain usable through Bash and SSH if the agent is unavailable.
- **Provider independence:** support ChatGPT plan usage via official OpenAI OAuth, LiteLLM (including OpenRouter), and local or remote llama.cpp.
- **Persistent evolution:** remember sessions, projects, decisions, and system state.
- **User control:** sensitive system changes require explicit approval.
- **Reproducibility:** record changes and make recovery possible.

## Initial architecture

```text
Windows 11 / Linux host
        |
       QEMU
        |
  Minimal Debian guest
        |
  +-----+-------------------+
  |                         |
TTY1: Genesis TUI       SSH / Bash
  |                         |
  +-----------+-------------+
              |
       Genesis runtime
       (future component)
              |
       Provider interface
       OpenAI OAuth / LiteLLM / llama.cpp
              |
       Persistent memory
          (SQLite)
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

## Quick start: run the current TUI prototype

Requirements: Python 3.11 or newer.

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
python -m genesis
```

### Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
python -m genesis
```

The current interface is deliberately a shell prototype. It demonstrates the visual entry point and input loop; the agent runtime and LLM integration are not implemented yet.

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

The future agent will expose three interchangeable providers through a common runtime interface:

| Provider | Transport | Authentication |
| --- | --- | --- |
| `openai_oauth` (first priority) | Official OpenAI Responses API | Sign in with ChatGPT, eligible plan usage |
| `litellm` | OpenAI-compatible Chat Completions | Configurable LAN URL and API key |
| `llama_cpp` | OpenAI-compatible Chat Completions | Configurable local/LAN llama-server URL, optional key |

OpenAI OAuth will follow the official [open-source integration](https://developers.openai.com/siwc/token-sharing-open-source), including the self-hosted VM flow. Discover models from the authenticated account rather than hardcoding GPT-6 Luna or any other model. ChatGPT plan usage is subject to eligibility and quotas; it is not ordinary API-key billing. No automatic fallback to a paid API or another provider. See [provider architecture](docs/architecture/OVERVIEW.md#model-providers).

Copy `.env.example` to `.env` when provider integration is implemented:

```bash
cp .env.example .env
```

Never commit `.env`, API keys, tokens, or other credentials. The current scaffold does not read these settings yet.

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
