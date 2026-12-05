# Changelog

All notable changes to Genesis will be documented here.

## Unreleased — Remembrance

- Added private local SQLite sessions, automatic resume, complete turn metadata and status, Markdown/JSON exports, and consistent SQLite backups.
- Added explicit local user memories, dated Chronicle entries with provenance, rudimentary storage for future project/system records, and bounded context with permission before sharing saved turns.

## Awakening

- Connected the Textual console to the Genesis runtime: streaming, cancellation, in-memory history, model/provider pickers, and saved selections.
- Reused the First Contact OAuth store and exposed separate LiteLLM and llama-server configurations, without automatic fallback.
- Added connection status, elapsed response times, and plain-text rendering of model output. Incomplete streams are kept out of conversation history.
- Commit `8658f36` was validated on the owner's Linux GTX 1050 laptop: startup, real ChatGPT conversation, context continuity, changing models, `/new`, and exiting to Bash. LiteLLM, llama-server, and real token rotation are still unverified.

## First Contact — 2026-12-05

- Added a Textual-independent conversation runtime with in-memory history and stream cancellation.
- Added `genesis-contact` for official ChatGPT plan OAuth on Linux, secure local credentials, account-specific model discovery, streaming, renewal, and logout.
- On December 5, 2026, Genesis first communicated with GPT-6 Luna (`Hello, Genesis!`) and GPT-6.2 Sol. Longer responses completed on both models and saved OAuth credentials were reused across CLI calls on a Linux laptop. Real token rotation and the two LAN providers were not validated.
- Added a shared Python Chat Completions adapter for LiteLLM and llama-server.

## [0.1.0] - Initial scaffold

- Added project documentation and initial architecture.
- Added MIT license.
- Added Python package skeleton.
- Added initial Textual console prototype.
- Added Windows QEMU helper scripts.
- Added Linux QEMU helper scripts.
- Added initial roadmap and contribution guidelines.

This release does not yet include an LLM client, agent tool execution, persistent memory, or automatic TTY startup.
