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

## Model providers

The runtime owns a provider-neutral message/event interface (streamed text, tool requests/results, completion and errors). The TUI chooses a provider and model; it does not handle credentials. Initial priority is `openai_oauth`, while `litellm` and `llama_cpp` use configurable OpenAI-compatible Chat Completions endpoints. Provider switching is explicit; local history is canonical and capabilities are checked per model.

### OpenAI OAuth (planned)

Use the official [Sign in with ChatGPT open-source flow](https://developers.openai.com/siwc/token-sharing-open-source), including its self-hosted VM guidance. Persist a unique opaque host ID per installation; use the documented registration, PKCE, state and nonce validation, token exchange and consent flow. Keep access/refresh tokens in a private credential store outside the repository and agent-accessible workspace, never in prompts, logs or SQLite conversation history. Refresh securely; support logout and reauthorization. Do not copy tokens from unrelated clients or use unofficial ChatGPT endpoints.

Discover account-specific models from the official model catalog; Luna is a preference, not a hardcoded identifier. Send eligible requests only to `https://api.openai.com/v1/responses`, with streaming enabled and server storage disabled. Replay necessary local context, require a completion event and translate provider-specific tool events into the runtime contract. Observe documented preview limitations and distinguish missing consent, expired credentials, quota exhaustion and unsupported models. No silent fallback or API-key billing.

### LAN providers (planned)

LiteLLM may route to OpenRouter or other configured models; llama-server may run on the guest or another machine. Use configurable base URLs, model aliases and optional credentials. Guest loopback is not the host or LAN server. Verify network reachability, prefer HTTPS or a trusted private network, and do not forward OpenAI OAuth tokens to these providers.

### Acceptance criteria

Authenticate from the VM via a trusted browser flow, list eligible models, stream a response, restart and renew credentials, log out, and explicitly switch to LiteLLM or llama-server. Mock tests must cover errors and credential isolation. No live OAuth or inference is implemented by the initial scaffold.
