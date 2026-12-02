# Yanxu Story

Yanxu Story is a local-first narrative writing workspace for long-form authors.

The current rebuild is `0.6.0a1`. Markdown documents stay in the center, the resource navigation stays on the left, and Story context is an optional collapsible rail on the right. Story entities and relationships are stored in the local vault at `.storyide/story.sqlite3` and are scoped by `project_id`.

## Run locally

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

Open <http://127.0.0.1:8765/>.

### Optional native retrieval acceleration

Retrieval works with the base install: the rebuildable index uses ordinary SQLite tables and the
built-in Python fallback. To let it score with the optional `sqlite-vec` distance function, install
the extra on the same interpreter:

```bash
.venv/bin/python -m pip install -e '.[dev,retrieval-native]'
```

Without the extra — or with `STORYIDE_RAG_BACKEND=python` — the same plain tables are scored by the
Python fallback, and the retrieval settings show the basic mode with a reason instead of claiming
native acceleration. `sqlite-vec` is pinned to the verified `0.1.9`; upgrading it means re-verifying
vector format, filtering and restore.

## Desktop app (internal test builds)

The desktop shell runs the same workspace and the same `backend.main:app`; it adds a workspace picker,
the Python sidecar lifecycle, and installers. Electron dependencies live in `desktop/` and never enter
`frontend/package.json`.

- First launch asks for **one global workspace root** (default `~/Documents/Yanxu Story`) before any
  backend starts. Cancelling leaves the app on the boot page — it does not fall back to `./data`.
- Choosing an existing folder with `.storyide` opens that vault as-is. Changing the location later only
  switches workspaces: the old folder's projects and `.storyide` state are not moved, copied or deleted.
- Providers, project content and the story database stay in the vault / user configuration, never in
  the install directory. `desktop/resources/` and `desktop/out/` are build outputs and are not committed.
- Current artifacts are **unsigned test builds**: macOS Gatekeeper and Windows SmartScreen will warn.
  macOS arm64/x64 `.dmg`/`.zip` are built locally. Windows x64 ships an **assisted NSIS installer**
  (`YanxuStorySetup.exe`): it asks for per-user/per-machine and the install directory, creates Start-menu
  and desktop shortcuts, and uninstalls from Control Panel without touching the workspace. The unpacked
  `out/Yanxu Story-win32-x64/Yanxu Story.exe` is an intermediate, not the deliverable.

```bash
npm --prefix desktop install
npm --prefix desktop test          # shell unit + sidecar lifecycle tests
npm --prefix desktop start         # development mode (uses .venv/bin/python)

python scripts/vendor_assets.py && npm --prefix frontend run build
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py
npm --prefix desktop run make      # .dmg/.zip on macOS, NSIS YanxuStorySetup.exe on Windows
```

Status, artifact hashes and unverified items: [`docs/implementation/electron-desktop-progress.md`](docs/implementation/electron-desktop-progress.md).

## Write and organize a project

- Use the left navigation to open Story resources and Deliveries. The document tree and **Open document** action stay available as before.
- Story resources use the same find, create, view, edit, save, and cancel flow for people, places, organizations, world rules, objects, terms, relationships, and events. Related facts, character knowledge, history, and story-line evidence remain in their own sections.
- Long result lists are split into pages. Each page keeps at most 50 result cards mounted; use the page controls to continue browsing. A missing item may be on another page or excluded by the current search/filter.
- Chapter tasks show the current chapter goal, people, references, and draft state when opened. You can still edit and save the manuscript yourself when no model is configured or reachable.
- Chapter review reports show evidence and freshness. Select the issues you want revised, confirm the request, and review the resulting candidate. A candidate stays separate from the manuscript until you explicitly apply it through the author-controlled write flow.
- Story-line evidence identifies manuscript chapter and story time separately. Open evidence only when its source revision is current; stale evidence is not used to jump to changed text.
- If a save or AI request loses its connection, keep the displayed recovery state and reconcile it before retrying. A possible successful write is not reported as a definite failure.

## Vault maintenance

The installed `yanxu-story` command can inspect or simulate a vault upgrade without changing it. The legacy `storyide` command remains available as an alias. Stop Yanxu Story before making a migrated copy so its Markdown files and database come from the same point in time:

```bash
yanxu-story diagnose --vault /path/to/vault
yanxu-story preflight --vault /path/to/vault
yanxu-story upgrade --vault /path/to/vault \
  --target /path/to/vault-upgraded \
  --backup /path/to/recovery/pre-upgrade.sqlite3
yanxu-story restore /path/to/project-backup.zip --target /path/to/restored-vault
```

`upgrade` writes a new vault directory and a standalone pre-upgrade SQLite snapshot; it leaves the source vault in place. `restore` accepts a Yanxu Story project ZIP and writes to a new or empty directory. Keep the original vault as the whole-vault rollback copy. See [N09 upgrade proof](docs/implementation/n-upgrade-proof.md) for statuses, limitations, and verification evidence.

## Execution capacity

The local runtime admits one active model execution reservation across the vault. The
default queue limits are 200 queued executions globally, 50 per project, and 32 per
Agent session. A compact execution JSON payload is limited to 512 KiB measured as
UTF-8 bytes. Full queues return `429 capacity_exceeded`; oversized payloads return
`413 payload_too_large`. Accepted work stays in the local Story database. A narrative
job started as part of an Agent tool call shares that Agent attempt's reservation.

Run one Yanxu Story application process with one Uvicorn worker. SQLite leases protect
claims across processes, but complete multi-worker scheduling is not supported.

The local launcher and `config.yaml` bind to `127.0.0.1` by default. To make a deliberate
LAN or hosted deployment, set `STORYIDE_HOST`, enable authentication, provide
`AUTHENTICATION_SECRET_KEY` plus a password or API key, and replace the local
`server.allowed_origins` list with explicit browser origins. Yanxu Story refuses to
start an authenticated deployment with a default secret, wildcard CORS, a non-`Secure`
cookie on a non-loopback host, or no configured credential.

An authenticated deployment also hardens the session itself:

* `authentication.cookie_secure` (env `AUTHENTICATION_COOKIE_SECURE`, default `auto`)
  marks the session cookie `Secure` whenever the bind host is not loopback;
* repeated wrong passwords lock the author out for a few minutes
  (`STORYIDE_LOGIN_MAX_ATTEMPTS` / `STORYIDE_LOGIN_LOCKOUT_SECONDS`), counters and a
  login audit live in `<vault>/.storyide/auth.sqlite3` — never in the story database;
* `POST /api/auth/logout-all` revokes every session, and rotating the configured password
  invalidates existing ones on the next request;
* state-changing requests must carry an allowed `Origin` (or the CSRF token from
  `/api/config`) when they ride on a session cookie;
* `/openapi.json`, Swagger UI and the detailed `/health` payload are closed while
  authentication is on.

Shared hosting with one vault per author is served by the separate
[`yanxu-server`](../yanxu-server) gateway: enable `authentication.trusted_proxy` and set
`STORYIDE_PROXY_SECRET` so this engine accepts identity only from the gateway's signed
`X-Storyide-*` headers, and refuses cookie logins of its own.

### Signing in with an account service (identity mode)

A local workspace can also delegate sign-in to the account service instead of a shared
password. Set `identity.url` (env `STORYIDE_IDENTITY_URL`) to the service's base URL; the
workspace then requires a sign-in before any request reaches project data, and `/login`
asks for the account email and password.

- The account service is reached over **HTTPS**; the public entry is
  `https://yanxu.983226.xyz:8443` (Cloudflare in front, certificate from a public CA, so
  `identity.ca_bundle` stays empty). A LAN-only deployment that serves a self-signed
  certificate points `identity.ca_bundle` (env `STORYIDE_IDENTITY_CA`) at that PEM file
  instead. Verification is never disabled, so a wrong host or an expired certificate
  still fails; that failure is shown as a certificate problem, not as "offline".
- Use the port: the bare `https://yanxu.983226.xyz` is **not** a valid entry yet (443
  still answers 522), so a base URL without `:8443` looks like an outage.
- Cloudflare's browser-signature filter rejects generic clients, so the engine sends its
  own `User-Agent` (`yanxu-story-engine`) rather than the stdlib default. If an edge
  returns `403`, check the WAF signature rule before blaming the credentials.
- Changing `identity.url` (e.g. `http://…:18080` → `https://yanxu.983226.xyz:8443`)
  signs everyone out once: stored tokens are bound to the base URL they were issued by.

- The engine is the only process that talks to the account service; the browser stays
  same-origin with the local engine.
- The refresh token is stored encrypted in the user configuration directory
  (`<config dir>/storyide/identity/tokens.json`, mode `0600`) with the key file next to it.
  It is **never** written to the vault, a project backup, a Story Commit or an export.
  Deleting that file is always safe: the next request asks for a sign-in again.
- The access token lives in memory only and is refreshed shortly before it expires.
- If the account service is unreachable, writing continues on the local workspace and the
  UI says the account service is offline. Only a revoked session (401) clears the tokens
  and asks the author to sign in again.
- `POST /api/auth/identity/logout` revokes the session at the account service (best effort)
  and always clears the local one.
- `/login` also offers **邀请码注册**: the author enters an invite code issued by the
  account service's admin console; the engine redeems it at `POST /v1/auth/register` and
  signs in immediately. The code is single-use and is validated by the account service;
  the engine never stores it.
- The foot of the project rail shows who is signed in and whether the account service is
  reachable (`online` / `offline` / `登录已失效` / `本地工作区`). The menu offers
  recheck, switch account and **退出登录**; signing out revokes the session at the account
  service and lands back on `/login`.

Focused Yanxu Story checks:

```bash
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
```

The authoritative product and implementation direction is in [`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md). Agent mutations use a session-scoped authorization boundary (`Request approval`, `Approve for me`, or `Full access`); canonical changes create Story Commits, while generated chapter text stays in the conversation until an authorized write and never silently modifies Markdown or story canon.

## License

Yanxu Story is **proprietary software**, not open source. Use is permitted only under the
terms in [`LICENSE`](LICENSE) or a separate written license. Versions before 2026-12-02 were
declared MIT; a copy you already received under that declaration stays MIT for that copy,
but no new rights are granted from that date on.

Third-party components keep their own licenses — see [`docs/licenses/`](docs/licenses/)
and [`vendor/harness/THIRD_PARTY_NOTICES.md`](vendor/harness/THIRD_PARTY_NOTICES.md).
