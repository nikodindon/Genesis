# Architecture overview

Genesis separates four concerns:

1. **Linux foundation:** kernel, systemd, users, networking, storage, SSH, packages.
2. **Agent runtime:** model provider, conversation loop, tools, policy, task execution.
3. **Interfaces:** local TUI first, then SSH-friendly workflows and optional GUI/web interfaces.
4. **Persistent state:** sessions, memory, projects, system inventory, operation logs.

The agent must not be required for ordinary system administration. Bash and SSH remain available independently.

## Process boundaries

The TUI should be a client of the runtime, not the owner of the runtime. Long-running tasks should be supervised by systemd or a dedicated task manager. tmux is for persistent interactive terminal sessions, not a replacement for service supervision.

## Privilege boundaries

The model proposes actions. A deterministic policy layer validates them. A restricted executor performs approved operations. Privileged operations should be exposed through narrow, auditable interfaces rather than arbitrary root shell access.
