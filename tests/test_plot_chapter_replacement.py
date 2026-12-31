"""Only an explicit decision on a whole-chapter preview may change a continuation's scope."""

import asyncio

import pytest

from backend.agent_plot_flow import dispatch_plot
from test_plot_dispatch import approve, task as task, wait_terminal

CHAPTER = "# 第一章 渡口\n\n她在岸边等了很久。"
DELIVERY = (
    "以下是第一章按第 2 版剧情起的正文草稿（整章重起、不写入、不暂存）。\n\n"
    f"---\n\n{CHAPTER}\n\n---\n\n**交付说明**\n\n- 保留了渡船。\n- 未写入正文。"
)


def _draft(task, text):
    host, plots, graph, script, _ = task
    script.output_text = text

    async def run():
        await dispatch_plot(host, "alpha", approve(plots, graph, mode="continue"))
        await wait_terminal(host, graph)

    asyncio.run(run())
    return ("alpha", graph["session_id"], plots.get(graph["id"])["artifact_id"])


def test_continuation_delivered_as_whole_chapter_needs_explicit_review(task):
    host, plots, graph, _, path = task
    args = _draft(task, DELIVERY)
    preview = host.preview_artifact_apply(*args, artifact_version=1)
    assert preview["placement"] == "replace"
    assert preview["written_text"] == CHAPTER
    assert plots.get(graph["id"])["mode"] == "continue"
    for attempt, fields in enumerate(({}, {"replacement_hash": "0" * 64})):
        result = host.apply_artifact(
            *args, artifact_version=1, target_version=preview["target_version"], request_id=f"refused-{attempt}", **fields
        )
        assert result["status"] == "bad_placement"
        assert path.read_text(encoding="utf-8") == "渡船靠岸。"
    assert host.get_artifact(*args)["status"] == "staged"

    params = dict(artifact_version=1, target_version=preview["target_version"],
                  replacement_hash=preview["replacement_hash"], request_id="reviewed")
    result = host.apply_artifact(*args, **params)
    assert result["status"] == "applied" and result["placement"] == "replace"
    assert host.apply_artifact(*args, **params)["replayed"]
    assert path.read_text(encoding="utf-8") == CHAPTER
    assert plots.get(graph["id"])["status"] == "applied"


def test_replacement_approval_is_specific_to_the_preview_and_target(task):
    host, _, _, _, path = task
    args = _draft(task, DELIVERY)
    old = host.preview_artifact_apply(*args, artifact_version=1)
    host.revise_artifact(*args, expected_artifact_version=1, patch={"content": CHAPTER + "船到了。"})
    new = host.preview_artifact_apply(*args, artifact_version=2)
    assert new["replacement_hash"] != old["replacement_hash"]
    assert host.apply_artifact(
        *args, artifact_version=2, request_id="old", target_version=new["target_version"],
        replacement_hash=old["replacement_hash"],
    )["status"] == "bad_placement"
    path.write_text("作者刚刚改过。", encoding="utf-8")
    assert host.apply_artifact(
        *args, artifact_version=2, request_id="changed", target_version=new["target_version"],
        replacement_hash=new["replacement_hash"],
    )["status"] == "stale"
    assert path.read_text(encoding="utf-8") == "作者刚刚改过。"


@pytest.mark.parametrize("text", ["她轻轻推开门。", "# 第三节\n\n她轻轻推开门。"])
def test_a_normal_continuation_cannot_request_replacement(task, text):
    host, _, _, _, path = task
    args = _draft(task, text)
    preview = host.preview_artifact_apply(*args, artifact_version=1)
    assert "replacement_hash" not in preview and preview["placement"] == "append"
    assert host.apply_artifact(
        *args, artifact_version=1, request_id="wrong", target_version=preview["target_version"],
        replacement_hash="0" * 64,
    )["status"] == "bad_placement"
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"
