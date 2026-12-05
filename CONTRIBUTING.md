# Contributing to Genesis

Genesis is an early-stage experiment. Small, testable contributions are preferred.

## Development setup

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Checks

```bash
pytest
ruff check .
ruff format --check .
```

## Guidelines

- Keep the agent runtime, terminal UI, memory, and system integration as separate modules.
- Never commit credentials, VM disks, ISO files, or personal state.
- Do not give an LLM unrestricted root access.
- Add tests for behavior and failure cases.
- Document architectural decisions that affect future compatibility.
- Do not mark roadmap items complete until their exit criteria are satisfied.

For substantial changes, open an issue or discussion before implementation.
