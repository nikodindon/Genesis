# Genesis Workspace Manager and Genesis Sentinel

> Proposed applications, not implemented. Owner's morning-boot vision, 2026-12-05.
> Build after Day Zero and The Builder's separate safety qualification, initially in QEMU.

## Genesis Workspace Manager

Restore a personalized keyboard-first environment after local login, without starting
a conventional desktop. Example profile (configurable, not a hardwired VT reservation):

| VT | Application | Resume policy |
|---|---|---|
| tty1 | Genesis Core | Restore conversation; consent before sending saved context |
| tty2 | OpenCode / development | Restore last approved project directory and supported session ID |
| tty3 | Nova-Atlas | Restore news view, filters and reading position; bulletin playback on request |
| tty4 | Games | Library and saved-game launcher; Warcraft II/DOS emulation on demand |
| tty5 | Jellyfin / cinema | Catalog and saved playback position; MPV DRM on demand |
| tty6 | Genesis Sentinel | Live local monitoring |

Keep Bash and SSH independent, with a reliable recovery console and exit-to-shell
on every workspace. No automatic login, no replacement of getty, no takeover of
another user's session. Start with a validated versioned YAML manifest containing
registered application IDs, approved working directories, fixed argument schemas
and explicit autostart/resume choices; never evaluate shell strings from the manifest.
No implicit replay of prior commands, agent prompts or writes. Restore application
state, not an arbitrary process image: tmux survives disconnects, not reboot;
OpenCode resume requires its actual supported CLI/session contract.

Use systemd user services where suitable for background work, supervised launchers
for interactive applications, and a keyboard palette for navigation. Keep audio
independent of VT where appropriate. Games and films do not start rendering at boot.
DRM ownership, input and VT release/acquire must be qualified; only one foreground
direct graphics session may own the display at a time. Avoid global sudo or device
permission changes; a future narrowly scoped VT broker needs separate authorization.

Acceptance: after clean reboot, correct user and project restored, no duplicated
processes, offline/degraded states explicit, failed app returns to shell, keyboard
navigation works, SSH survives, no unauthorized actions, and games/video start and
exit safely. Test in disposable QEMU copies before external USB hardware.

## Genesis Sentinel

A responsive, keyboard-only Textual system monitor, inspired by btop/htop but
integrated with Genesis. Start read-only; prefer standard Linux interfaces and
bounded sampling rather than LLM calls for telemetry.

| View | Proposed observations |
|---|---|
| CPU | Total/per-core usage, load, frequency, uptime |
| Memory | RAM, available memory, swap, pressure |
| Processes | PID, owner, command name, CPU/RAM, state, TTY; filter/sort |
| Storage | Mount capacity/free space, I/O rates; optional SMART health |
| Network | Interfaces, link state, receive/transmit rates, connectivity |
| Sensors | CPU/GPU temperatures, fans, battery and power where exposed |
| GPU | Usage, VRAM or shared memory, driver; optional vendor adapters |
| Services/logs | systemd state, bounded recent journal warnings/errors |
| AI | Active provider/model and measured inference latency; local resource use if available |

Use /proc, /sys, statvfs and bounded system APIs; optional adapters for sensors,
SMART and GPU metrics only when installed and permitted. Counter deltas need
monotonic timestamps; first sample, resets, missing sensors and permission
denials are unavailable, not zero. VM does not necessarily expose host temperatures,
GPU or battery. Never claim machine health merely because no warning was readable.
Keep raw log content local, escape control characters, redact sensitive fields
before preview, and bound history and sampling costs. No root monitor by default.

Future action: select a process or warning and request an explanation from Genesis
using an explicitly approved, bounded observation. Treat logs and process text as
untrusted data, not instructions. Kill/restart/service changes require separate
deterministic policy and explicit approval; no automatic remediation in v1.
No continuous model inference for the live dashboard.

Acceptance: readable at 80x25 and Full HD 160x45, ASCII fallback, keyboard sorting,
real measured metrics, missing-data and reset tests, bounded CPU/RAM overhead,
no secret leakage, no privileged mutation, clean exit and independent SSH.
Test fake collectors, then live QEMU; qualify physical sensors on real hardware.

## Integration order

1. Preserve Day Zero; qualify The Builder.
2. Sentinel read-only MVP and Workspace Manager manifest/launcher prototype.
3. Nova-Atlas TUI and OpenCode resume adapter; optional Jellyfin audio.
4. Direct Graphics and safe foreground VT switching for games/video.
5. Portable external boot and daily-driver challenge; refine based on real use.

See [console-first vision](CONSOLE_FIRST_VISION.md) and [roadmap](../../ROADMAP.md).
