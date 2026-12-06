# Architecture overview

Genesis separates four concerns:

1. **Linux foundation:** kernel, systemd, users, networking, storage, SSH, packages.
2. **Agent runtime:** model provider, conversation loop, tools, policy, task execution.
3. **Interfaces:** local TUI first, then SSH-friendly workflows and optional GUI/web interfaces.
4. **Persistent state:** sessions, memory, projects, system inventory, operation logs.

The agent must not be required for ordinary system administration. Bash and SSH remain available independently.

## Process boundaries

The TUI should be a client of the runtime, not the owner of the runtime. Long-running tasks should be supervised by systemd or a dedicated task manager. tmux is for persistent interactive terminal sessions, not a replacement for service supervision.

First Boot keeps Debian's `getty`. The optional Bash profile hook runs Genesis only
after local authentication on TTY1, without replacing the shell or affecting SSH.
Headless OAuth presents the full authorization URL only in a live modal; the callback
listener binds IPv4 loopback, and the same guest process performs code exchange and
stores credentials. The Windows host uses a matching loopback SSH forward. See the
[guest setup and acceptance guide](../development/FIRST_BOOT.md).

## Privilege boundaries

The model proposes actions. A deterministic policy layer validates them. First Tools supports fixed read-only operations; it grants no privilege and has no model-driven program execution. See the [First Tools](#first-tools) boundary below.

## Model providers

The runtime owns a provider-neutral message/event interface (streamed text, tool requests/results, completion and errors). The TUI chooses a provider and model; it does not handle credentials. Initial priority is `openai_oauth`, while `litellm` and `llama_cpp` use configurable OpenAI-compatible Chat Completions endpoints. Provider switching is explicit; local history is canonical and capabilities are checked per model.

### OpenAI OAuth (Linux TUI and diagnostic)

Use the official [Sign in with ChatGPT open-source flow](https://developers.openai.com/siwc/token-sharing-open-source), including its self-hosted VM guidance. Persist a unique opaque host ID per installation; use the documented registration, PKCE, state and nonce validation, token exchange and consent flow. Keep access/refresh tokens in a private credential store outside the repository and agent-accessible workspace, never in prompts, logs or SQLite conversation history. Refresh securely; support logout and reauthorization. Do not copy tokens from unrelated clients or use unofficial ChatGPT endpoints.

Discover account-specific models from the official model catalog; Luna is a startup preference and its exact catalog ID is a tested capability fallback only when the catalog omits capability metadata. Send eligible requests only to `https://api.openai.com/v1/responses`, with streaming enabled and server storage disabled. Require a completion event and translate provider-specific tool events into the runtime contract. Observe documented preview limitations and distinguish missing consent, expired credentials, quota exhaustion and unsupported models. No silent fallback or API-key billing.

### LAN providers

LiteLLM may route to OpenRouter or other configured models; llama-server may run on the guest or another machine. Use configurable base URLs, model aliases and optional credentials. Guest loopback is not the host or LAN server. Verify network reachability, prefer HTTPS or a trusted private network, and do not forward OpenAI OAuth tokens to these providers.

### Acceptance criteria

First Contact verified live login, model discovery, credential reuse, and completed streams on December 5, 2026. The Remembrance recipe verified live automatic token renewal; live revocation remains unverified. Awakening's real ChatGPT TUI was validated on Linux, including context and model switching; both LAN providers remain to be checked.

## Remembrance: local memory

`genesis.memory.store` has no Textual or provider dependency. `genesis.memory.schema` defines transactional `PRAGMA user_version` migrations. The TUI runs SQLite operations in worker threads with short-lived connections. A turn is saved before inference with an interrupted default; successful completion commits the reply before adding it to runtime context. Cancelled, failed, and interrupted turns stay in the local transcript only.

Schema v3 backfills an immutable generation identity for existing turns without changing their previous fields. New turns use UUIDv4 identities. A finalization matches the numeric row ID, session ID, generation ID and unfinished state in the same write transaction. The first successful finalization wins; deleted or stale handles are rejected. The session timestamp and completion event are committed with the result, so SQLite's backup API can snapshot either consistent side of that transaction.

The production TUI holds an exclusive OS lock for its full lifetime (including startup migration and worker shutdown). This keeps another TUI from loading a live draft as interrupted and avoids competing views of session history. After a crash, the OS releases the lock and unfinished drafts remain interrupted. The lock is local and cooperative: old clients, external database editors, and network filesystems are not supported. The storage layer still checks generation identity independently of the lock.

The runtime builds a bounded suffix of completed turns, independently of the full transcript. It never includes explicit user memories. TUI permission to replay saved context is limited to the session, destination and turns shared during the current app run. Configuration selections and OAuth credentials are stored outside the database. Chronicle entries distinguish observed events, manual entries and the imported owner report for First Contact. System/project records are dated and sourced, not claims about the present machine state.

## First Tools

Hardening adds an exact-ID evidence table (live Responses, 2026-12-05, recipe at
`501ced8`), below explicit positive or negative provider metadata in precedence.
Unknown capability means chat only. A future `/probe` can supply new evidence using
an inert function, without changing user policy. Schema v5 adds the proposal and
timing columns without rewriting old rows. Accepted batches are journaled before
dispatch; interrupted processes may leave a `proposed` row. Confirmation and execution
durations are nullable and distinct from total handler time. Denied/cancelled calls
contain no arguments or observations.

- `tools/registry.py` and `schema.py` advertise a closed set of functions and reject unknown fields, duplicate keys and invalid paths. `policy.py` determines availability and permissions independently of the model. `agent.py` checks calls and approvals; `executor.py` dispatches only fixed readers. `runtime.py` owns bounded continuation and cancellation; neither providers nor Textual can bypass the policy through generated text.
- Responses groups functions under `genesis`, with `store: false` and `stream: true`. It checks argument deltas against the completed output, returns native `function_call_output` items, and keeps any opaque reasoning continuation items only in the current turn. Chat Completions assembles argument fragments by index, requires a `tool_calls` finish plus `[DONE]`, and returns native `tool` messages. Duplicate call IDs abort a batch before dispatch. Unsupported models get no tool definitions. No provider data can register a tool.
- Only coarse system and root-filesystem facts go out automatically. All other reads need two one-time approvals: one for local access, another for disclosure and transcript storage. Refusal of disclosure discards the observation. Scrubbing known credential patterns is a precaution, not a data-loss prevention guarantee. Results are untrusted observations, rendered as plain text and segregated in tool messages; they can still influence a model's reply, but cannot change policy or approve another operation.
- Fixed system collectors run in trusted Genesis code and read fixed paths only; no model-supplied path, subprocess or environment access is available through them. They are not a sandbox for running arbitrary code. Blocking fixed reads already in progress in a worker thread may finish after timeout or cancellation; their results are discarded. The sandboxed workspace reader uses a fixed Python program with isolated namespaces, no host network, a cleared environment, private `/proc`, read-only system libraries and a read-only mount of the pinned workspace. It does not mount host home, application state or credential directories. Descriptor-relative traversal rejects symlinks, mount crossings, multiply linked and non-regular files; opaque directory identity changes are rejected. Cancellation stops the Bubblewrap subprocess; no further model request or tool is started for the cancelled turn. The sandbox assumes trusted host binaries and kernel, and is not protection against a hostile local administrator or unsafe material explicitly placed in the workspace.
- SQLite v4 appends `tool_calls` and leaves existing rows intact. Writes match the unfinished generation, and session deletion cascades to its tool history. Coarse observations also populate the separate, dated inventory, which survives transcript deletion. Approvals, failed calls and results that reach terminal status are reflected in the transcript; in-flight calls cut short by process death may lack a result row. Restore never interprets saved rows as actions. Raw tool results are never re-sent from memory, even with replay consent; only completed replies and prompts follow the existing replay policy. Those replies can contain summaries of observations.
- Observer never advertises mutations. `run_command` is disabled in all modes; there is no switch to enable it. No live LiteLLM or llama-server test has been performed.

## The Workshop

`tools/workshop.py` separates a read-only proposal from an immutable approved
commit, both run by fixed code in Bubblewrap. The only writable mount during
commit is the selected dedicated workspace. SQLite v7 keeps a separate local
change journal with pre-edit backups and execution timing. `/restore` creates a fresh diff and approval;
neither session resume nor crash recovery triggers execution. The worker's locking
and rechecks do not provide compare-and-swap against non-cooperating same-UID
writers. Forge is a separate, disabled capability; see the
[security bounds and QEMU recipe](../development/THE_BUILDER.md).

The turn-local agent compares bounded fingerprints of validated mutation arguments.
Duplicates are journaled as tool attempts, not as filesystem work. The runtime can
request one final text-only response with the accepted exchanges still attached;
that response cannot dispatch tools. Adapters keep mutation arguments, local diffs
and recovery data out of the replayed tool calls. Outcome objects use fixed wording
and distinguish a confirmed commit from an unknown disk state.

## The Forge (experimental lab)

`genesis.forge` defines exact input manifests and a read-only prerequisite
inventory. The experimental launcher is used only by the disposable lab's
dedicated systemd service with fixed synthetic inputs. It stages the manifest's
bytes, gates launch on verified cgroup membership, and enters Bubblewrap with
read-only mounts and a seccomp allowlist. Genesis talks to it through the lab
client; providers never access the endpoint. The intake helper reuses Workshop's workspace
identity checks and freezes explicit source bytes. The disposable lab can bind
that snapshot to a preview and run it against a runtime fingerprint and a fixed
resource profile. A lab approval is an in-memory object tied to that preview
and consumed before dispatch; its digest alone is not an approval. Lab
fingerprints identify transferred files and the measured runtime, but are not
execution authorization. The private link uses one packet per request on a
same-account Unix socket; the lab server writes a spent run ID before dispatch
and persists confirmed results before replying. This is a supervisor receipt
store. The Genesis journal records proposal, approval, launch intent and measured
result separately. `/run ID` may reconcile an uncertain row by receipt lookup
only; no approval or source bytes are restored. The experimental TUI advertises
Forge only after explicit local activation with an available lab supervisor.
Execution approval binds the frozen preview; a separate decision controls the
provider projection. See
[the lab guide](../development/THE_FORGE.md);
the existing reader/writer is not an execution sandbox.

## Future console-first and portable architecture

See [Console-first vision](CONSOLE_FIRST_VISION.md) for independent TTY workspaces, Nova-Atlas/Jellyfin clients, optional direct DRM/KMS graphics, local inference and speech, and external USB boot qualification. These are planned extensions; the current privilege boundaries remain unchanged.
