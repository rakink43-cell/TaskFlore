# TaskFlore

TaskFlore is a local-first AI-workforce application with a dependency-free responsive PWA, cinematic Home and My Office workspaces, a persistent Virtual Meeting Room for authenticated participants, a queue-backed Project Manager chat, data-derived daily reports, agenda-driven bounded team workflows, Python HTTP API, SQLite queue, one persistent worker, Ollama/OpenAI-compatible inference, approval-gated repository development, and public-source research across its built-in and user-managed employee profiles. Meeting text, presence, decisions, assigned tasks, and duration are persisted; mic permission and a local activity meter are available, but group audio/video is not connected. Manager replies require a reachable configured model; no audio transcript or generated meeting summary is claimed. No required Python or JavaScript package installs.

## Run locally

Requirements: Python 3.10+ and Git. An AI server is optional to start the application; model-backed tasks need the selected Ollama or OpenAI-compatible provider to be configured and reachable.

```sh
python app.py
```

Open <http://localhost:8000>. The app stores queue state in `data/taskflore.sqlite3` and workspaces under `workspaces/` by default. Install Ollama and pull the default model:

```sh
ollama pull qwen2.5:3b
```

Environment overrides: `TASKFLORE_PASSWORD` (optional first-admin bootstrap password, minimum 12 characters), `TASKFLORE_AI_PROVIDER` (`ollama` or `openai-compatible`, default `ollama`), `TASKFLORE_MODEL` (local selection), `TASKFLORE_OPENAI_BASE_URL`, `TASKFLORE_OPENAI_MODEL`, `TASKFLORE_OPENAI_API_KEY`, provider-specific `GEMINI_API_KEY`/`GROQ_API_KEY`, `TASKFLORE_TIMEOUT` (5–600 seconds; default 240), `TASKFLORE_RETRIES` (0–5; default 2), `OLLAMA_URL`, `TASKFLORE_DB`, `TASKFLORE_WORKSPACES`, `HOST` (default `127.0.0.1`), and `PORT`. Provider API keys are read only from the server environment; they are never stored in SQLite or accepted from browser requests. For direct HTTPS, set both `TASKFLORE_TLS_CERT` and `TASKFLORE_TLS_KEY`; TLS is restricted to TLS 1.2+. For a reverse proxy, set `TASKFLORE_TRUSTED_PROXY=1` only when TaskFlore binds to loopback and the proxy is the only remote listener. A non-loopback plaintext bind is rejected at startup. The Settings page lists models discovered through Ollama `/api/tags` or the compatible provider `/models` endpoint; selection is saved per provider in SQLite. `OLLAMA_URL` must be an HTTP(S) base URL without embedded credentials, a query, or a fragment. The compatible API base URL must use HTTPS except on loopback. Example:

```sh
TASKFLORE_MODEL=llama3.2:3b OLLAMA_URL=http://127.0.0.1:11434 python app.py
```

The status API reveals only the configured model endpoint's origin; credentials, URL paths, and query parameters are not returned. Prompts and repository context are sent to the configured model endpoint, so keep `OLLAMA_URL` pointed at an endpoint you trust. The default is loopback.

## Phase 3–4 execution, authentication, and safety

### Authentication

On first run, TaskFlore presents one-time administrator setup. Choose a passphrase of at least 12 characters, or set `TASKFLORE_PASSWORD` before starting to bootstrap the initial administrator without the setup form. Passwords are salted PBKDF2-HMAC-SHA256 hashes; the SQLite database file and process lock are mode 0600 on POSIX systems. Protect the parent data directory and backups with restrictive OS permissions. SQLite uses WAL journaling and FULL synchronous commits. Authenticated sessions use random server-side tokens (only token hashes are stored), HttpOnly/SameSite=Strict cookies, a 12-hour expiry, an eight-session cap, and invalidation on logout. `Secure` is set only when TLS is active directly or `TASKFLORE_TRUSTED_PROXY=1` is explicitly configured; an incoming `X-Forwarded-Proto` header alone is never trusted. All API routes except liveness and auth status/login/setup are protected; state-changing browser requests require a same-origin `Origin`. Authentication failures are rate-limited in-process. This is a single local administrator, not a multi-tenant user-management system. TLS can be enabled directly or terminated by a loopback-only trusted reverse proxy; account recovery, multi-user authorization, proxy rate limiting, and audited production hardening are not provided. Do not expose the app until the deployment configuration and security controls have been independently reviewed.

### Coordinated Project Manager workflows

Select **Coordinated workforce project** or use a multi-step/coordination prompt. The Project Manager makes one bounded call to the selected provider and must return a validated acyclic plan of 2–4 tasks assigned to the existing Research, Developer, Design, and Growth specialists. There is one persistent task record per employee assignment, explicit prerequisite IDs, project-level shared context, each employee's result/log, and a parent progress view. Only prerequisite-complete work is released. Project Manager then reviews recorded outcomes, source evidence, generated files, validation logs, and child statuses before writing the final report. It can create at most one bounded correction/recovery assignment; it cannot loop indefinitely. If a task fails or a recovery cannot close the gaps, the parent reports failure instead of claiming success.

Employee specializations are actual prompt profiles: Research searches fixed public Wikipedia/arXiv APIs and synthesizes cited extracts; Developer handles repo patches or creates local project-file proposals; Designer returns UX and accessibility work products; Growth returns positioning/SEO work; Project Manager plans, tracks, and reviews. These are role-directed calls to the same selected model/provider, not separate models or parallel processes. Each role can use only its wired adapters; no arbitrary shell, email, publishing, payment, or deployment tool is exposed. All employee work is persisted as ordinary TaskFlore task history.

Workflow development remains explicitly gated twice: approve repository/project preparation, then inspect and approve the proposed file changes before writes and validation. Repository clone constraints and Linux execution isolation below still apply. When no repository is supplied, generated files stay in `workspaces/projects/<workflow-id>/`; no commit, push, or deployment occurs.

### Virtual Meeting Room

The Meeting Room creates and joins authenticated rooms using an eight-character join code. SQLite stores the title, start/end times, participant identity/display name, recent presence, explicit microphone/speaker activity state, shared chat, user-recorded decisions/actions, and AI Manager task requests. Participant presence is based on recent room polling; stale participants appear offline. Chat is delivered through authenticated server reads at the UI's five-second refresh cadence, not WebSockets. Ending a room freezes the duration and builds an archive only from recorded text, decisions, actions, and participant rows—there is no audio capture, recording, transcript, or generated summary. A host request enters the existing durable `manager_chat` task queue and is not an in-room live AI response.

The browser can request microphone permission and display locally measured input activity. Audio stays in the browser and is not sent to peers. There is no WebRTC signaling service, TURN/media relay, device negotiation, or real-time event transport, so group audio/video and remote active-speaker detection are unavailable. The existing single-administrator authentication is reused; attendees need authenticated administrator access, and separate member accounts/roles, invitation management, and multi-tenant authorization are not implemented. Do not expose the app as a public meeting service without separately implementing and reviewing those integrations and access controls.

### Durable queue and GitHub development

The SQLite queue uses WAL journaling and FULL synchronous commits, with a bounded event history, one persistent worker thread, startup recovery, active-task deduplication, two-step development approvals, repository workspaces, patch validation, and stale-file fingerprints. A process lock prevents two TaskFlore instances from operating on the same database. Jobs are at-least-once across abrupt termination: recorded checkpoints avoid repeating completed phases, but a crash between an external/model operation and its checkpoint can repeat that operation. Do not assume exactly-once inference or side effects. Only public HTTPS GitHub clones are supported. Private GitHub authentication, commits, pushes, pull requests, and deployments are not implemented.

Development uses bounded repository context and proposes a validated file patch for review. Applying changes is a separate explicit approval; the worker writes only inside the task checkout. After approval, it performs non-executing source checks (Python AST, JSON parse, and JavaScript syntax when Node.js is installed) and may run detected Python `unittest` files or existing npm `build`/`test` scripts when local `node_modules` are already present. It does not install dependencies. Static checks do not count as a build or test pass; unsupported file types/tools are called out.

### Test execution isolation

Project commands execute only when the server can successfully create a Linux user/mount/network/IPC/UTS/PID namespace, a chroot with a read-only source mount, and a disposable overlay. The sandbox drops inherited environment secrets, has no network interface, and discards workspace writes when the command ends. A live capability probe runs and the execution path fails closed if any sandbox step fails; there is no unsandboxed fallback. The isolation behavior is exercised by tests for blocked network, absent inherited secrets, and discarded writes.

This is defense-in-depth, not a formally audited container or a guarantee against kernel vulnerabilities. Review repository code before approval. On Windows or systems where user namespaces/overlay mounts are unavailable, static parsing can still run but project tests and build scripts are disabled. Git clone and patch preparation remain separate from the execution sandbox.

### Provider-backed model work

The adapter dispatches the existing `model_chat` call to either local Ollama (`/api/tags`, `/api/chat`) or an OpenAI-compatible HTTPS endpoint (`/models`, `/chat/completions`). The same Project Manager and employee prompts, JSON planning/proposals, task queue, review and approval flow are retained. Settings exposes provider selection and discovered models. A missing model, endpoint, key, HTTP error, or empty response moves work to the existing waiting/error states; no text is fabricated.

Configure an OpenAI-compatible endpoint using `TASKFLORE_OPENAI_BASE_URL` and `TASKFLORE_OPENAI_MODEL`; use a server environment secret, never a browser/API request. For example, Google AI Studio uses `https://generativelanguage.googleapis.com/v1beta/openai/` with model `gemini-3.8-flash`; Groq uses `https://api.groq.com/openai/v1` with a currently listed model such as `openai/gpt-oss-20b`. Supported key names are `GEMINI_API_KEY` for Google's `generativelanguage.googleapis.com`, `GROQ_API_KEY` for `api.groq.com`, or the generic `TASKFLORE_OPENAI_API_KEY`. TaskFlore reads a key only for the compatible provider; it does not persist or return the secret. Put the key in a protected OS environment/secret file (e.g. systemd EnvironmentFile mode 0600) and restart TaskFlore; Settings can then select the provider and discovered model. The endpoint itself remains server-environment configuration, not a browser-editable field. External keys are only sent over HTTPS. Model lists and prompt/context content go to the provider you configure. Review that provider's retention and privacy terms before sending repository or personal information. Example Google AI Studio process configuration (keep the key in a protected OS secret/environment file; do not paste it into source control or browser requests):

```sh
export TASKFLORE_AI_PROVIDER=openai-compatible
export TASKFLORE_OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
export TASKFLORE_OPENAI_MODEL=gemini-3.8-flash
# Load GEMINI_API_KEY from a protected OS secret/environment file before launch.
python app.py
```

For Groq, use `TASKFLORE_OPENAI_BASE_URL=https://api.groq.com/openai/v1`, a currently listed model such as `openai/gpt-oss-20b`, and `GROQ_API_KEY`. The Settings dropdown changes the selected provider/model, but it cannot create a provider account or issue a key.

### Public-source research

Research queries both the fixed English Wikipedia API and the public arXiv Atom API, collecting up to five Wikipedia extracts and three paper abstracts. Each result retains its canonical source URL. The configured model is prompted to summarize only those untrusted source extracts, cite them inline, and identify coverage limits; TaskFlore saves source links and the sourced note under `workspaces/research/`. Provider failures are recorded independently, so a reachable source can still be used. If neither provider returns usable sources, no unsourced model summary is generated and a retry can search again. Research queries leave the local machine for those public services.

### API and hosting security

- Public bootstrap/status: `GET /api/auth/status`, `POST /api/auth/setup` (first administrator only), `POST /api/auth/login`; authenticated `POST /api/auth/logout`.
- Authenticated reads: `GET /api/health`, `/api/status`, `/api/tasks`, `/api/employees` (`/api/health` is liveness-only and public).
- `POST /api/tasks` accepts `{"prompt":"...","task_type":"auto|general|development|research|workflow|manager_chat","repo_url":"https://github.com/owner/repo"}`. `manager_chat` records a direct Project Manager request in the persistent queue; a response appears only after real inference and review. `workflow` accepts an optional public repository URL and is used by Meeting Room planning agendas.
- `POST /api/settings/provider` selects `ollama` or `openai-compatible` (requires a configured compatible base URL).
- `POST /api/settings/model` accepts `{"model":"provider-model-id"}` and checks it against the active provider's `/models` or Ollama tags response.
- `PATCH /api/tasks/{id}` accepts `{"action":"approve|apply|retry|cancel"}`.
- Meeting room endpoints: `GET /api/meetings` (room list), `POST /api/meetings` (create), `POST /api/meetings/join` (join by code), `GET /api/meetings/{uuid}?participant_id=...` (snapshot), and authenticated participant actions under `/api/meetings/{uuid}/messages`, `/controls`, `/leave`, `/end`, and `/host`. Chat, decisions, and assigned tasks use `/messages` with `kind: chat|decision|action`; only the host may end a room or queue a Manager request. Browser mutations still require same-origin requests. These endpoints do not provide WebRTC signaling or media transport.

**Remote access is not enabled by default.** The application defaults to loopback, refuses a non-loopback HTTP bind, and supports direct TLS or a trusted reverse proxy bound to loopback. The example proxy preserves the external Host/Origin for same-origin checks and provides HTTPS at the edge. `TASKFLORE_TRUSTED_PROXY=1` must not be used when TaskFlore's port is directly reachable from untrusted clients. The public `/api/health` endpoint is liveness-only; all task, employee, status, and settings APIs remain authenticated. Do not deploy publicly until TLS termination, firewall rules, secret handling, backups, model endpoint privacy, namespace isolation, and recovery have been reviewed on the target host.

## Phase 2 workspace domains and integration boundaries

The Phase 2 workspace screens extend the existing SQLite queue and worker rather than creating a second execution engine. The `workspace.py` route adapter owns domain validation and migrations; `app.py` continues to own authentication, the worker, meetings, provider configuration, and the existing workflow coordinator. All domain routes below require the existing authenticated administrator session and same-origin mutation checks.

- **Employees:** `GET/POST /api/employees`, `GET/PUT/DELETE /api/employees/{id}`, and `GET /api/employees/{id}/activity`. Profiles have bounded role/specialty text, skills/capabilities, availability and active assignment flags. Built-in identities cannot be renamed/deleted; histories prevent deleting custom employees. Their profile descriptions do not grant tools. Task generation can use custom employee profiles, but only existing explicit adapters are available.
- **Projects:** `GET/POST /api/projects`, `GET/PUT/DELETE /api/projects/{id}`, plus `/tasks`, `/activity`, `/files`, and `/repository` subresources. Project ownership is checked at read/write boundaries; tasks stay in the existing queue and keep history if a project is removed. Repository metadata validates a public HTTPS GitHub owner/repository URL; it does not connect to GitHub APIs, expose credentials, or run repository code. Files are metadata records only; uploads are not implemented.
- **Persistent memory:** `GET/POST /api/memory`, `GET/PUT/DELETE /api/memory/{id}` with category, owner, context, tags, bounded text search, de-duplication and an audit trail. Memory is private to the authenticated owner. This phase provides a durable store and manual CRUD/search only; there is **no automatic extraction or injection into model prompts**. Future extraction must remain a separately authorized, reviewable adapter that accepts explicit task evidence, proposes structured candidates, applies size/category limits, and requires user confirmation before writing. The model boundary receives neither ambient database access nor a fabricated inference endpoint.
- **Automations:** `GET/POST /api/automations`, `GET/PUT/DELETE /api/automations/{id}`, `POST .../{id}/pause|resume`, and `GET .../{id}/runs`. A timezone-aware scheduler claims due runs transactionally/idempotently and creates ordinary tasks; bounded retries and attempt history are persisted. Approval-sensitive task prompts still enter the existing approval gate. Scheduler execution depends on the TaskFlore process being up; no external scheduler or exactly-once provider call is implied.
- **Saved workflows:** `GET/POST /api/workflows`, `GET/PUT/DELETE /api/workflows/{id}`, `POST .../{id}/run`. Saved DAG steps and limited status conditions are validated, persisted, and submitted to the existing TaskFlore coordinator/worker. Active work cannot be edited/deleted; existing approval checkpoints and Project Manager review remain in force. Existing model-planned workflows remain available.
- **Monitoring:** `GET /api/system/monitor` reports checked database/task state, process-level worker/scheduler status where available, recent failures and bounded in-memory API error events. A restart clears API error events; process memory/CPU, historical metrics, and external provider health are not claimed by this panel. Unknown/unconfigured services remain unknown/unavailable rather than healthy.
- **Meetings:** existing `/api/meetings` records persist participants, chat, explicit decisions/actions, and summaries from recorded text. `/api/meetings/media` truthfully reports `unconfigured`; no WebRTC/media provider is integrated. The browser microphone meter is local only.

Schema evolution uses idempotent `CREATE TABLE IF NOT EXISTS` and guarded `ALTER TABLE` additions for existing task records; legacy task/auth/meeting records are not rewritten. New domain records and all APIs remain in the same local SQLite database. The `test_workspace.py` suite covers authenticated domain CRUD, owner-private search, project/task history behavior, bounded automation retry dispatch, workflow conditional skips, and truthful monitoring/media states. No live browser/WebGL/provider integration is claimed. The AI Brain contract is intentionally narrow: existing `model_chat(messages, json_mode=False)` remains the sole inference adapter, custom employee prompts use that existing adapter, and future extraction/reasoning should be integrated behind an explicit service contract rather than a competing model engine.

## Phase 5 remote operation and deployment preparation

The server now defaults to loopback and refuses a plaintext bind to a non-loopback interface. For a directly TLS-terminated deployment, configure `TASKFLORE_TLS_CERT` and `TASKFLORE_TLS_KEY`; for an edge proxy, bind to `127.0.0.1` and explicitly set `TASKFLORE_TRUSTED_PROXY=1`. The setting is a deployment assertion, not automatic proxy discovery: keep port 8000 firewalled/private. The proxy cannot bypass authentication, and TaskFlore does not trust client-supplied forwarded-protocol headers to mark cookies Secure.

`deploy/taskflore.service.example` demonstrates a systemd service using a persistent state directory, restrictive umask, and automatic restart. `deploy/Caddyfile.example` demonstrates HTTPS termination and loopback proxying. These are configuration examples only: nothing has been deployed. The systemd example requires a dedicated OS user and a reviewed install path; test namespace/overlay isolation on that host, since service hardening, kernel settings, and Windows do not all support the Linux sandbox. No Docker configuration is supplied because granting container namespace/chroot privileges without validating the isolation boundary would be unsafe. The app's database process lock prevents two local service instances from running against the same DB; use one worker per SQLite database and back up the SQLite database plus workspaces. WAL mode is not a substitute for backups.

For safer personal remote access without a public web endpoint, prefer a private VPN/mesh network restricted to named devices, and keep TaskFlore bound to loopback behind that trusted path. If Internet-facing access is needed, use a maintained TLS reverse proxy, firewall only its HTTPS ingress, protect the host with updates and backups, and verify rate limiting and recovery. The example Caddy config alone does not constitute a security review.

### Free inference providers researched

Research checked official provider documentation on 2026-12-16. This confirms provider product terms and API compatibility, not that an account/API key is available to this TaskFlore instance.

| Provider | Free availability / account | API and models | Limits and fit |
| --- | --- | --- | --- |
| Google AI Studio / Gemini API | Official pricing page offers a Free tier; Google AI Studio project/API key required. Availability and exact quotas remain project/account-specific. | OpenAI-compatible endpoint `https://generativelanguage.googleapis.com/v1beta/openai/`; official OpenAI-compat guide demonstrates `gemini-3.8-flash`. Docs describe reasoning support; Gemini Flash models are presented for coding and general tasks. | Free-tier input/output is listed for selected models, but rate limits vary by model/project and are shown in AI Studio. Free-tier content can be used to improve Google's products; do not send sensitive repository/personal data without accepting those terms. |
| GroqCloud | Official billing page lists a `$0 Free` plan for building/testing; account and API key required. No payment details were available to this TaskFlore process. | OpenAI-compatible `https://api.groq.com/openai/v1`; current model docs list `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, and `qwen/qwen3.8-27b`; GPT-OSS docs describe reasoning and coding benchmarks. | The public model catalog does not prove that every model is free for every Free account; verify its free-plan model entitlement in the console. The rate-limits page lists 10 RPM, 100 RPD, 8K TPM, 200K TPD for these chat models, but labels the table as base Developer limits and makes exact limits account-specific, so do not assume those numbers describe a Free account. |
| Ollama | Free/open-source local software; no hosted quota/account, but requires operator-provided machine, storage, and power. | Existing `/api/tags` and `/api/chat` adapter; model availability is checked at runtime. | Local RAM/CPU/GPU bound; currently unavailable in this sandbox (see live status below). |

Official references: [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing), [Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai), [Google abuse-monitoring/data policy](https://ai.google.dev/gemini-api/docs/usage-policies), [Groq Free/Developer plans](https://console.groq.com/settings/billing/plans), [Groq OpenAI compatibility](https://console.groq.com/docs/openai), [Groq model catalog](https://console.groq.com/docs/models), and [Groq rate limits](https://console.groq.com/docs/rate-limits).

TaskFlore implements one generic OpenAI-compatible adapter rather than provider SDK dependencies. Gemini and Groq are compatible free-tier candidates, but no API key/account is configured here; no live request to either provider was made. Free plans can have changing model lists, regional eligibility, quotas, and data practices. The provider UI and adapter do not imply a quota guarantee or prevent provider billing if an operator configures a paid endpoint/account.

## Connected services and GitHub boundaries

The Arena-connected Supabase, Linear, and Google Drive connectors were inspected before adding alternatives. In this account, the only Supabase project found was `nexora-store` (inactive and apparently unrelated); the Linear workspace had a team but no TaskFlore project; and Drive search found no TaskFlore files. The implementation did not create, modify, or access records in those services. The server app does not yet call Arena connectors—Arena connector credentials are not automatically available to this Python process. GitHub operations are currently read-only public clones via Git; private repositories, authenticated API access, commits, pushes, and PR creation are not implemented.

## Remote execution and cost limits

Local SQLite, a persistent worker process, and local Ollama are the zero-subscription default. A system service can restart the process after failure, but it cannot keep a powered-off host alive. If the app restarts, SQLite retains queued records and startup recovery requeues running work; at-least-once semantics mean a non-checkpointed call can repeat. For phone access while a personal PC is off, the authenticated control plane, durable database, worker, and inference must run on a separately powered machine. Power, bandwidth, storage, backup, and model capacity still require real resources; no free tier is unlimited.

The architecture trade-offs are:

| Option | Persistent app/worker | Durable database | AI inference | Practical limitation |
| --- | --- | --- | --- | --- |
| Existing PC or server + SQLite + Ollama | Yes while the machine and service run | Yes, local WAL database; operator must back it up | Local model, constrained by local RAM/GPU | Best zero-subscription fit; uptime, patching, backups, power, and secure remote access are on the operator. |
| Supabase Free | Database/API, not a Python worker | Small managed PostgreSQL suitable for control-plane data | None | Free projects can pause and have storage/egress caps; TaskFlore does not currently use Supabase or migrate SQLite. |
| Render Free web service | Web process can sleep/restart; not dependable for continuous execution | Local disk is ephemeral; managed free DB lifetimes/limits apply | None | Not appropriate for SQLite-backed queue + workspace persistence or always-on jobs. |
| Cloudflare Workers Free | Request handlers, not a continuously running Python worker | D1/KV have separate quota and transaction constraints | None | Useful for a lightweight edge API, not this Python sandbox/build worker or Ollama. |
| Hugging Face Spaces free CPU | Best-effort hosted app, may sleep | Not suitable as the sole durable queue/workspace store | Free CPU is slow; reliable GPU capacity is not an assumed free resource | Not a dependable always-on inference host. |
| Hosted free inference APIs | No application worker/database | None | Quotas, model catalog, eligibility, and data policies vary by provider | No provider-neutral, dependable free quota is assumed. TaskFlore can use the OpenAI-compatible adapter, but a free quota, account eligibility, and uptime are not guaranteed. |

The specific provider figures below are a point-in-time reference from prior documentation review, not a live quota check in this session. Confirm current terms, regions, sleeping/expiry rules, retention, and privacy before selecting a provider. These offers change and may require account verification or become unavailable.

- [Supabase pricing](https://supabase.com/pricing) lists a Free plan with two active projects, 500 MB database per project, 1 GB file storage, and 5 GB egress; free projects are paused after a week of inactivity. This can host small control-plane data, not a continuously running worker or local model.
- [Render free services](https://render.com/docs/free) spin down after 15 minutes without inbound traffic, can take about a minute to wake, and have ephemeral filesystems; local SQLite/workspaces are not durable across spin-down/restarts. Free PostgreSQL instances expire after 30 days. This is not suitable for durable always-on jobs without a paid upgrade and external persistent storage.
- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/) list 100,000 requests/day, 10 ms CPU time per request, and 128 MB memory for the Free plan. A Worker can act as a lightweight control API, but it cannot host Ollama or long-running repo builds/tests; a separate persistent worker and inference host are still needed.
- [Hugging Face Spaces GPU/hardware docs](https://huggingface.co/docs/hub/spaces-gpus) describe CPU Basic hardware and automatic inactivity sleep (currently about 48 hours); free hardware is not a dependable always-on inference service, and GPU hardware is paid or conditional.

A realistic zero-cost option is to run TaskFlore on a computer or small server you already own that remains online, using local quantized inference and backups you manage. A free-tier host can be a low-volume, best-effort control plane, but quotas, sleeping, ephemeral disks, and CPU/GPU restrictions mean it cannot be represented as guaranteed always-on execution. Hosted APIs and paid compute are not required by this code.

## Tests

Run the local suite with:

```sh
python -m unittest -v
```

The current suite exercises password hashing, setup/login/logout, session protection, origin checks, loopback/TLS listener configuration, proxy cookie security, SQLite WAL persistence, single-process lock, atomic worker claims, task lifecycle and restart recovery; workflow planning validation, real task-row delegation, dependency release, shared context, research/design/development handoffs, approval-gated local file generation, sandbox validation, PM review, one bounded correction, and workflow recovery; OpenAI-compatible model listing/chat/JSON mode, provider switching, key redaction, and the Ollama adapter; strict URL/path/secret handling; Python `unittest`; the sandbox network/secret/write-discard boundary; Python/JavaScript syntax checks; a disposable npm build smoke test; and fake-response public-source parsing. `test_workspace.py` additionally covers dynamic employee CRUD and assignment validation, project/task association and preserved task history, owner-private structured memory search/audit, timezone-aware automation dispatch/retry history, saved workflow conditions, and honest monitoring/media-provider state. Provider adapter tests use fake transport responses and are not evidence of live hosted inference. The workflow integration tests stub the Ollama transport, so they verify orchestration logic—not live model inference. `py_compile app.py executor.py test_app.py test_executor.py`, `node --check static/app.js`, and `git diff --check` are additional local checks. The actual Ollama and public research network integrations are not verified here if their endpoints are unreachable; check the Settings status on the deployment host before relying on them.
