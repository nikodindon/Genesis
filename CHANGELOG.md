# Changelog

All notable changes to Genesis will be documented here.

## Unreleased — First Contact

- Added a Textual-independent conversation runtime with in-memory history and stream cancellation.
- Added `genesis-contact` for official ChatGPT plan OAuth on Linux, secure local credentials, account-specific model discovery, streaming, renewal, and logout. Mock-tested; live account validation is pending.
- Added a shared Python Chat Completions adapter for LiteLLM and llama-server. The adapters are not wired into the TUI.

## [0.1.0] - Initial scaffold

- Added project documentation and initial architecture.
- Added MIT license.
- Added Python package skeleton.
- Added initial Textual console prototype.
- Added Windows QEMU helper scripts.
- Added Linux QEMU helper scripts.
- Added initial roadmap and contribution guidelines.

This release does not yet include an LLM client, agent tool execution, persistent memory, or automatic TTY startup.
