# ADR 0001: Python and a terminal UI for the first prototype

- Status: Accepted for the initial prototype
- Date: 2026-12-05

## Context

Genesis needs a recognizable console interface quickly, while the agent architecture is still evolving.

## Decision

Use Python 3.11+ and Textual for the first TUI prototype.

## Consequences

- Fast iteration and a mature terminal UI ecosystem.
- Easy integration with HTTP APIs and SQLite.
- Runtime packaging and resource usage will be evaluated later.
- Critical system operations will remain separate from the UI and will not be implemented as unrestricted shell access.
