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

The model proposes actions. A deterministic policy layer validates them. A restricted executor performs approved operations. Privileged operations should be exposed through narrow, auditable interfaces rather than arbitrary root shell access. First Contact does not execute tools. Before adding execution, run it behind a separate OS identity or an equivalent sandbox with an explicit workspace mount and no access to credentials, the runtime's home directory, or its inherited secret environment.

## Model providers

The runtime owns a provider-neutral message/event interface (streamed text, tool requests/results, completion and errors). The TUI chooses a provider and model; it does not handle credentials. Initial priority is `openai_oauth`, while `litellm` and `llama_cpp` use configurable OpenAI-compatible Chat Completions endpoints. Provider switching is explicit; local history is canonical and capabilities are checked per model.

### OpenAI OAuth (Linux TUI and diagnostic)

Use the official [Sign in with ChatGPT open-source flow](https://developers.openai.com/siwc/token-sharing-open-source), including its self-hosted VM guidance. Persist a unique opaque host ID per installation; use the documented registration, PKCE, state and nonce validation, token exchange and consent flow. Keep access/refresh tokens in a private credential store outside the repository and agent-accessible workspace, never in prompts, logs or SQLite conversation history. Refresh securely; support logout and reauthorization. Do not copy tokens from unrelated clients or use unofficial ChatGPT endpoints.

Discover account-specific models from the official model catalog; Luna is a preference, not a hardcoded identifier. Send eligible requests only to `https://api.openai.com/v1/responses`, with streaming enabled and server storage disabled. Replay necessary local context, require a completion event and translate provider-specific tool events into the runtime contract. Observe documented preview limitations and distinguish missing consent, expired credentials, quota exhaustion and unsupported models. No silent fallback or API-key billing.

### LAN providers

LiteLLM may route to OpenRouter or other configured models; llama-server may run on the guest or another machine. Use configurable base URLs, model aliases and optional credentials. Guest loopback is not the host or LAN server. Verify network reachability, prefer HTTPS or a trusted private network, and do not forward OpenAI OAuth tokens to these providers.

### Acceptance criteria

First Contact verified live login, model discovery, credential reuse, and completed streams on December 5, 2026. The Remembrance recipe verified live automatic token renewal; live revocation remains unverified. Awakening's real ChatGPT TUI was validated on Linux, including context and model switching; both LAN providers remain to be checked.

## Remembrance: local memory

`genesis.memory.store` has no Textual or provider dependency. `genesis.memory.schema` defines transactional `PRAGMA user_version` migrations. The TUI runs SQLite operations in worker threads with short-lived connections. A turn is saved before inference with an interrupted default; successful completion commits the reply before adding it to runtime context. Cancelled, failed, and interrupted turns stay in the local transcript only.

Schema v3 backfills an immutable generation identity for existing turns without changing their previous fields. New turns use UUIDv4 identities. A finalization matches the numeric row ID, session ID, generation ID and unfinished state in the same write transaction. The first successful finalization wins; deleted or stale handles are rejected. The session timestamp and completion event are committed with the result, so SQLite's backup API can snapshot either consistent side of that transaction.

The production TUI holds an exclusive OS lock for its full lifetime (including startup migration and worker shutdown). This keeps another TUI from loading a live draft as interrupted and avoids competing views of session history. After a crash, the OS releases the lock and unfinished drafts remain interrupted. The lock is local and cooperative: old clients, external database editors, and network filesystems are not supported. The storage layer still checks generation identity independently of the lock.

The runtime builds a bounded suffix of completed turns, independently of the full transcript. It never includes explicit user memories. TUI permission to replay saved context is limited to the session, destination and turns shared during the current app run. Configuration selections and OAuth credentials are stored outside the database. Chronicle entries distinguish observed events, manual entries and the imported owner report for First Contact. System/project records are dated and sourced notes, not observations of present machine state; there is no automatic collector or memory extractor yet.
