# StoryIDE

StoryIDE is a local-first narrative writing workspace for long-form authors.

The current rebuild is `0.6.0`. Markdown documents stay in the center, the resource navigation stays on the left, and Story context is an optional collapsible rail on the right. Story entities and relationships are stored in the local vault at `.storyide/story.sqlite3` and are scoped by `project_id`.

## Run locally

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

Open <http://127.0.0.1:8765/>.

The local launcher and `config.yaml` bind to `127.0.0.1` by default. To make a deliberate
LAN or hosted deployment, set `STORYIDE_HOST`, enable authentication, provide
`AUTHENTICATION_SECRET_KEY` plus a password or API key, and replace the local
`server.allowed_origins` list with explicit browser origins. StoryIDE refuses to
start an authenticated deployment with a default secret, wildcard CORS, or no
configured credential.

Focused StoryIDE checks:

```bash
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
```

The authoritative product and implementation direction is in [`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md). Agent mutations use a session-scoped authorization boundary (`Request approval`, `Approve for me`, or `Full access`); canonical changes create Story Commits, while generated chapter text stays in the conversation until an authorized write and never silently modifies Markdown or story canon.
