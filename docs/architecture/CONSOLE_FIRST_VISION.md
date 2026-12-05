# Genesis — Console-first computing and portable evolution

> Vision and experimental roadmap, 2026-12-05. Inspired by the owner's earlier Hermes OS idea, MS-DOS-era direct keyboard interaction, and the conversational computer in Her. These are proposals, not implemented capabilities.

## Principles

Console first, keyboard first, local first where practical, AI native, graphics on demand.
The agent is an interface, not a mandatory dependency. Bash, SSH and ordinary Linux
tools remain available without inference. Prefer fast deterministic commands for simple
actions. Build applications through real usage rather than preinstalling an entire desktop.
Preserve Day Zero and the ability to reproduce or roll back each change.

## Current baseline and gates

Windows 11 / Ryzen 5 5500U / QEMU WHPX / Debian 13 minimal; 4 vCPU, 4 GiB RAM,
30 GiB QCOW2. Owner reports working SSH key access, Windows OAuth assistant successful
sign-in with vm-recipe, Luna and Sol native tool rounds, long prompt test successful
(earlier truncation not reproduced), read-only Bubblewrap probe PASS, independent TTY2–6
via chvt, and restored SQLite after an accidental VM closure. Console setup:
TerminusBold 24x12, Lat15, UTF-8, Full HD framebuffer 1920x1080, 160x45 cells;
GRUB video mode correction confirmed by owner. These observations are not a complete
acceptance campaign. Autostart, clean reboot recipe, OAuth cancellation/renewal in VM,
and Day Zero backup remain to be confirmed. See [Day Zero](../development/DAY_ZERO.md).
No model-driven file writes or command execution until The Builder passes its separate
confinement, cancellation, approval and recovery gates. No unrestricted root access.

## Console Workspace

Proposed configurable assignments, not hardcoded reservations:

| VT | Example |
|---|---|
| tty1 | Genesis Core, conversation, commands |
| tty2 | OpenCode / development, last project |
| tty3 | Nova-Atlas news and radio |
| tty4 | Games, on demand |
| tty5 | Jellyfin / cinema, on demand |
| tty6 | Monitoring, logs and services |

Keep getty and SSH independent; do not commandeer another user's active VT. Investigate
a keyboard command palette, workspace switching, shared clipboard and notifications.
Use systemd user services or supervised processes for background playback/jobs; tmux
for interactive sessions. A future narrow VT broker must authenticate the local user,
allow only intended actions and targets, and never expose generic sudo, arbitrary
commands or unrestricted device access to the agent. Windows Alt+F4 closes QEMU;
owner verified sudo chvt from SSH as a manual alternative, not a model tool.

The proposed **Genesis Workspace Manager** and **Genesis Sentinel** are detailed in
[Workspace and Sentinel](WORKSPACE_AND_SENTINEL.md). Bash remains accessible from
workspaces and independent SSH; assignments are configurable.

## Applications that grow with use

- Nova-Atlas TUI: independent Textual client of https://github.com/nikodindon/Nova-Atlas
  (dev APIs documented in docs/FRONTEND_V2.md). Public read-only site/articles/events/
  archives/documents and configured radio streams first; no admin credentials or
  backend deployment needed. Keep server on existing trusted LAN. Treat retrieved
  article content as untrusted data, never agent instructions. Bounded HTTP, safe
  terminal rendering, explicit disclosure to model, no automatic publication.
  Search across archives and radio control are future extensions.
- Jellyfin / music: search catalog via scoped client, MPV or equivalent playback,
  independent local playback controls and persistence across VT changes.
- Development, documents, files, RSS, email and web: adopt keyboard-driven tools
  before building missing clients. A console browser can start with text and links;
  modern JavaScript sites require a real engine, not a promise of universal support.
- Daily Driver Challenge: a day of actual work; record missing capabilities, friction,
  latency, failures and manual fallbacks. Build only what proves useful.

## Direct Graphics — before desktop

Three display tiers: kernel text VT; exclusive direct graphics via DRM/KMS (or
legacy framebuffer where supported); optional X11/Wayland session only for apps that
need it. SDL2 KMSDRM, MPV DRM and RetroArch KMS are candidates, not guarantees of
installed build compatibility. A framebuffer console at Full HD does not prove
accelerated rendering, EGL/GBM, sound or DRM master access.

Use a separate copy of the stopped Day Zero QCOW2. Begin with operator-run tests,
not agent privileges. Inventory /dev/dri, driver, connector/modes, SDL video drivers,
Mesa capabilities, ALSA devices and QEMU host audio backend. WHPX accelerates CPU,
not automatically guest GPU. Existing virtio-vga may lack usable 3D acceleration;
software rendering is acceptable for initial low-resolution tests, measure it.
Do not require Windows GPU passthrough. Configure QEMU audio explicitly if needed,
checking actual supported devices/backends; test sound before multimedia.

Suggested ordered experiments:
1. Text games (e.g. nethack-console, bastet) and terminal input.
2. Minimal SDL2 KMSDRM drawing/input demo using a supported build and local active VT.
3. Chocolate Doom with freely licensed Freedoom data, if KMSDRM works.
4. MPV DRM output with a local licensed/test clip and ALSA or PipeWire audio.
5. RetroArch KMS with legally obtained content; DOSBox SDL2-compatible build or
   alternative port for DOS games (Warcraft II, Duke Nukem, Quake as later examples).
6. Evaluate keyboard/gamepad, audio continuity, resolution, CPU/RAM, frame pacing,
   exit to original VT, switching, interrupted process recovery and independent SSH.
7. Only then assess a minimal on-demand compositor (e.g. Sway/Cage if supported),
   browser, Steam/Proton and graphical video fallback.

Record exact versions, host/guest renderer, command, outcome and limitations.
No blanket chmod on /dev/dri or /dev/input, no root game processes, no setuid
workaround; use legitimate local seat/session device permissions. No model access
to GPU/input devices by default. Keep recovery SSH available. Do not redistribute
proprietary game data. VM failures do not prove physical hardware incompatibility.
References: https://docs.libretro.com/guides/kms-mode/ ;
https://wiki.libsdl.org/SDL2/SDL_HINT_KMSDRM_REQUIRE_DRM_MASTER ;
https://mpv.io/manual/master/ .

## Local Intelligence and Voice

Keep provider-neutral runtime; qualify actual local/LAN llama-server and LiteLLM
endpoints, native tool calls, cancellation, context, latency, throughput, memory
and energy. Emerging sparse 35B-class models (including Qwen family) and high-memory
unified-memory laptops motivate this direction, but exact checkpoint, quantization,
total weights (not just active parameters), KV cache and hardware support must be
measured. No claim of Luna equivalence or RTX Spark Linux readiness. Local-only
mode must avoid cloud fallback and work without internet after provisioning.
Optional small routing model, larger agent/coding model, embeddings and speech.
Push-to-talk first, local STT/TTS candidates, explicit microphone permission,
visible recording status, no always-on capture by default. ARM64 and unified
memory hardware are separate qualification targets.

## Portable and physical path

Compare Debian live-build hybrid image with encrypted persistence (overlay) versus
a complete Debian installation on an external USB SSD. Prefer full external SSD
for iterative package upgrades, SQLite, compilation and durability; a 64–128 GB
USB stick is a possible early experiment, not a requirement or performance promise.
Start with a NEW virtual disk/image in QEMU using UEFI/OVMF; validate boot, update,
persistence, rollback and power-loss recovery. Build from versioned configuration,
not by blindly cloning the live credential-bearing Day Zero VM.

Physical first boot uses one-time UEFI boot menu. Internal Windows disk must not
be a target, mounted writable, repartitioned or used for EFI boot files or swap.
Prefer physically disconnecting/disabling internal drives for installation where
possible; otherwise stop until a reviewed procedure explicitly isolates them.
Use a dedicated external disk with its own GPT/EFI system partition and Linux root,
optionally LUKS. Validate external EFI removable-media boot and Secure Boot
compatibility; do not change firmware security settings automatically. Back up
Windows and retain BitLocker recovery key privately before firmware/boot changes.
Do not provide or execute destructive raw-device commands without a separate
operator verification of model/serial/capacity and explicit authorization.
No actual USB image or physical deployment yet.

Private persistent state: SQLite, configs, installed applications, project files.
Fresh host ID and OAuth profile per physical installation; do not copy refresh
credentials from a running VM, never distribute secrets in images. Use encrypted
storage, separate backups and test restoration. Keep Windows untouched; removing
the external drive and selecting Windows Boot Manager should restore normal boot.
Test on spare hardware first where possible, then daily laptop: Wi-Fi, GPU/KMS,
sound, microphone, keyboard, touchpad, USB, battery, thermal behavior, suspend/resume,
external boot, shutdown, updates, recovery, offline functions and LAN providers.
A successful USB boot is a private field trial, not production readiness.
Internal SSD installation only after explicit later decision, verified backup and
daily-driver qualification.

References: [Debian Live Manual](https://live-team.pages.debian.net/live-manual/html/live-manual.en.html),
[Debian Live USB persistence](https://wiki.debian.org/DebianLive/LiveUsbPersistence).
