"""T20 canary: the Agent's *production* model path against a local OpenAI-shaped endpoint.

Why this file exists: `agent_harness.py:432` refuses `fake`/`test` providers inside the
served app, so every previous end-to-end turn (T15/T17) went through an injected
`model_factory` and never touched the code that reads configured provider settings,
builds `OpenAIChatModel`, streams a completion and turns it into a staged artifact. That
stretch of the pipeline had no coverage at all until now.

What it proves: the request really is built from stored settings, the streamed answer
becomes the turn's `assistant_text` and a reviewable artifact, and an incomplete
configuration fails as `provider_unavailable` instead of inventing a reply.
What it does **not** prove: anything about model quality. The reply is fixed text from
`tests/stub_openai_server.py`; a real provider run remains a separate, author-authorized
measurement.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from backend.agent_service import AgentService  # noqa: E402
from backend.ai import update_model_settings  # noqa: E402
from backend.document_service import DocumentService  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from stub_openai_server import StubProvider, requests_seen  # noqa: E402

ANSWER_TEXT = "脚步声停在门口，她没有抬头。"
CHAPTER_TEXT = "# 第一章\n\n灯塔的光每六秒扫过一次。\n她数到第三下就听见了脚步声。\n"
PASSAGE = "她数到第三下就听见了脚步声。"



def _run(coro):
    return asyncio.run(coro)


def _wired(tmp_path, base_url, *, api_key="sk-stub-test"):
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    update_model_settings(
        store,
        provider="openai",
        base_url=base_url,
        model="stub-writer",
        api_key=api_key,
    )
    service = AgentService(lambda _pid: store, lambda _pid: root)
    documents = DocumentService(store=store, notes_root=root)
    return store, service, documents


def test_the_served_model_path_turns_a_streamed_answer_into_a_reviewable_artifact(tmp_path):
    with StubProvider(text=ANSWER_TEXT) as stub:
        store, service, documents = _wired(tmp_path, stub.base_url)
        written = documents.save_path(
            "第一章.md", CHAPTER_TEXT, expected_fingerprint=None, if_absent=True, operation_id="seed-canary"
        )
        start = CHAPTER_TEXT.index(PASSAGE)

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="req-canary",
                content="把这一段改紧一点",
                context={
                    "selection": {
                        "document_id": written["document_id"],
                        "path": "第一章.md",
                        "fingerprint": written["content_fingerprint"],
                        "start": start,
                        "end": start + len(PASSAGE),
                        "text": PASSAGE,
                    }
                },
            )
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return session["id"], turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        session_id, turn = _run(exercise())

    assert turn["status"] == "succeeded", turn
    assert turn["assistant_text"] == ANSWER_TEXT
    # The endpoint saw the author's own words: the request was built from this turn, not
    # replayed from a fixture.
    assert requests_seen(), "桩服务没有收到任何请求，说明回合根本没走生产模型路径"
    body = requests_seen()[0]["body"]
    assert "把这一段改紧一点" in str(body["messages"])
    assert body["model"] == "stub-writer"

    staged = service.list_artifacts("alpha", session_id)["artifacts"]
    assert [item["kind"] for item in staged] == ["assistant_answer"]
    artifact = staged[0]
    # The list is a summary by design (T15): the body only arrives with the detail read.
    assert "content" not in artifact
    assert artifact["content_ref"] == f"sha256:{artifact['content_sha256']}"
    assert artifact["applicable"] is True
    detail = service.get_artifact("alpha", session_id, artifact["artifact_id"])
    assert detail["content"] == ANSWER_TEXT

    applied = service.apply_artifact(
        "alpha",
        session_id,
        artifact["artifact_id"],
        artifact_version=artifact["artifact_version"],
        request_id="apply-canary",
    )
    assert applied["status"] == "applied", applied
    assert applied["placement"] == "splice", applied
    on_disk = (tmp_path / "alpha" / "第一章.md").read_text(encoding="utf-8")
    assert ANSWER_TEXT in on_disk
    assert PASSAGE not in on_disk


def test_an_incomplete_provider_configuration_is_refused_without_inventing_an_answer(tmp_path):
    with StubProvider(text=ANSWER_TEXT) as stub:
        _store, service, _documents = _wired(tmp_path, stub.base_url, api_key="")

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message("alpha", session["id"], request_id="req-nokey", content="写一段")
            for _ in range(300):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        turn = _run(exercise())

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "provider_unavailable", turn
    assert not turn["assistant_text"], "配置不全却给出了正文，等于编造模型答复"
    assert requests_seen() == [], "配置不完整也先把请求发了出去：拒绝发生在网络之后"
