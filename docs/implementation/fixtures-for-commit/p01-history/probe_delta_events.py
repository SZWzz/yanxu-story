#!/usr/bin/env python3
"""P01 W3 probe: does the production provider path emit assistant text deltas?

Why
---
The product's live typing depends on the harness event ``assistant_message_delta``
(``backend/agent_harness.py:808`` gates it on ``PartDeltaEvent`` + ``TextPartDelta``).
Every existing test that asserts it uses ``pydantic_ai.models.test.TestModel``
(``tests/test_agent_durability.py``, ``tests/test_agent_rebuild.py`` ...).  This probe
runs the same projection against the *production* model factory
(``agent_harness._default_model_factory``) and the repo's own OpenAI-shaped protocol
stub (``tests/stub_openai_server.py``, the C-CAN-01 canary channel), and prints the raw
event classes.

Run
---
    cd <repo root>
    .venv/bin/python docs/implementation/fixtures/p01-history/probe_delta_events.py

It writes only into a ``tempfile.mkdtemp()`` directory and never reads the real vault or
the author's provider registry (both env paths are redirected).
"""

from __future__ import annotations

import asyncio
import collections
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tests"))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="storyide-p01-w3-probe-"))
    os.environ["STORYIDE_PROVIDER_CONFIG_FILE"] = str(tmp / "providers.json")
    os.environ["OPENCODE_AUTH_FILE"] = str(tmp / "opencode.json")
    os.environ["STORYIDE_MODELS_DEV_CACHE_FILE"] = str(tmp / "models-dev.json")
    os.environ.pop("STORYIDE_PROVIDER_CONFIG_KEY", None)

    from pydantic_ai import Agent

    from backend.agent_harness import HarnessModelRequest, AgentHarness, _default_model_factory
    from backend.agent_tools import AgentToolContext, build_story_tool_registry
    from backend.ai import update_model_settings
    from backend.story_state import StoryStateStore
    from stub_openai_server import StubProvider

    store = StoryStateStore(tmp, project_id="probe")
    registry = build_story_tool_registry()
    context = AgentToolContext(
        project_id="probe",
        session_id="s",
        turn_id="t",
        run_id="r",
        attempt_id="a",
        store=store,
        notes_root=tmp,
        workspace_root=tmp,
    )
    answer = "第一段内容。第二段内容。第三段内容。第四段内容。"

    with StubProvider(text=answer) as stub:
        update_model_settings(
            store,
            provider="openai",
            base_url=stub.base_url,
            model="stub-writer",
            api_key="sk-probe-only",
        )
        # 1) the raw pydantic-ai stream classes (no tools, so only the text part is in play)
        model = _default_model_factory(HarnessModelRequest(store=store, settings_snapshot={}))
        agent = Agent(
            model,
            deps_type=AgentToolContext,
            output_type=[str],
            instructions="probe",
            tools=[],
        )

        async def raw_classes() -> collections.Counter:
            kinds: collections.Counter = collections.Counter()
            async with agent.run_stream_events("说一句", deps=context) as stream:
                async for event in stream:
                    kinds[type(event).__name__] += 1
            return kinds

        # 2) the harness projection the product actually consumes
        raw = asyncio.run(raw_classes())
        harness = AgentHarness(registry)
        events: list = []
        result = asyncio.run(
            harness.run(prompt="说一句", context=context, on_event=events.append, settings_snapshot={})
        )

    print("stub sends the answer in 24-char SSE pieces (tests/stub_openai_server.py:105)")
    print("raw run_stream_events classes:", dict(raw))
    print("HarnessEvent types:", dict(collections.Counter(event.type for event in events)))
    print("output text:", (result.output or "")[:40])
    print("assistant_message_delta count:", sum(1 for event in events if event.type == "assistant_message_delta"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
