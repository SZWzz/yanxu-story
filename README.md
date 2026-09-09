# StoryIDE

StoryIDE is a local-first narrative writing workspace for long-form authors.

The current rebuild is `0.3.2`. Markdown documents stay in the center, the resource navigation stays on the left, and Story context is an optional collapsible rail on the right. Story entities and relationships are stored in the local vault at `.storyide/story.sqlite3` and are scoped by `project_id`.

## Run locally

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

Open <http://127.0.0.1:8765/>.

Focused StoryIDE checks:

```bash
python -m pytest -q tests/test_story_state.py tests/test_story_api.py
```

The authoritative product and implementation direction is in [`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md). AI-shaped output is staged as a reviewable proposal; it does not silently modify Markdown or story canon.
