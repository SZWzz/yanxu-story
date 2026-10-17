"""AC24：service 侧「指纹 / 投影 / 原始历史」三件事不许互相冒充。

* 指纹：同一份 history 永远算出同一个值；换一个字节、或调换两条消息的顺序，必须变。
  （提取 helper 时最容易出的错是把它换成 `repr()` 或漏掉 `sort_keys`：那样旧 checkpoint 会对不上，
  但现场看起来只是"摘要没生效"，不是报错。）
* 投影：`_context_history_after_checkpoint` 只对**模型输入**做前缀替换，不改写、也不吞掉原始 history ——
  摘要覆盖过的那一段仍然在库里可查。
"""

from __future__ import annotations

from backend.agent_service import AgentService

_HISTORY = [
    {"role": "user", "content": [{"type": "text", "text": "第一句"}]},
    {"role": "assistant", "content": [{"type": "text", "text": "第二句"}], "usage": {"input_tokens": 3}},
    {"role": "user", "content": [{"type": "text", "text": "第三句"}]},
]


class _FakeStore:
    def __init__(self, checkpoint):
        self._checkpoint = checkpoint

    def get_context_checkpoint(self, _session_id):
        return self._checkpoint


def _service(tmp_path) -> AgentService:
    from backend.story_state import StoryStateStore

    store = StoryStateStore(tmp_path, project_id="alpha")

    def provider(_project_id):
        return store

    return AgentService(provider, lambda _project_id: tmp_path, registry_factory=lambda: None)


def test_the_history_fingerprint_is_deterministic_and_content_sensitive(tmp_path):
    service = _service(tmp_path)
    fingerprint = service._compression_history_fingerprint  # noqa: SLF001

    baseline = fingerprint(_HISTORY)
    assert baseline == fingerprint(_HISTORY), "同一份 history 两次算出不同的指纹"
    assert baseline == fingerprint([dict(item) for item in reversed(_HISTORY)][::-1])
    # 键顺序不该影响（落库往返后 dict 顺序可能变）。
    reordered_keys = [dict(reversed(list(item.items()))) for item in _HISTORY]
    assert fingerprint(reordered_keys) == baseline
    # 内容变了必须变。
    changed = [*_HISTORY]
    changed[0] = {"role": "user", "content": [{"type": "text", "text": "第一句。"}]}
    assert fingerprint(changed) != baseline
    # 顺序变了必须变（否则"覆盖前缀"会指错地方）。
    reordered = [*_HISTORY]
    reordered[0], reordered[1] = reordered[1], reordered[0]
    assert fingerprint(reordered) != baseline


def test_the_projection_replaces_only_the_covered_prefix_and_keeps_raw_history(tmp_path):
    service = _service(tmp_path)
    fingerprint = service._compression_history_fingerprint  # noqa: SLF001
    turn_scope = {"task": "continue"}
    covered_count = 2
    checkpoint = {
        "covered_message_count": covered_count,
        "scope_fingerprint": fingerprint([dict(turn_scope)]),
        "covered_history_fingerprint": fingerprint(_HISTORY[:covered_count]),
        "summary": "前两句已经压缩。",
        "version": 3,
        "stable_receipts": [{"operation_id": "compress-1"}],
    }
    history = [dict(item) for item in _HISTORY]
    before = [dict(item) for item in history]

    projected, projection, receipts = service._context_history_after_checkpoint(  # noqa: SLF001
        _FakeStore(checkpoint), "session-1", history, turn_scope,
    )

    # 原始 history 一个字节都没少：投影只影响返回值。
    assert history == before
    assert history[:covered_count] == before[:covered_count]
    # 模型输入只留未被覆盖的那一段，加上有界的摘要投影。
    assert projected == before[covered_count:]
    assert projection["agent_compressed_context_summary"] == "前两句已经压缩。"
    assert projection["agent_compressed_context_version"] == 3
    assert receipts == before[:covered_count]


def test_the_projection_refuses_a_checkpoint_whose_prefix_no_longer_matches(tmp_path):
    service = _service(tmp_path)
    fingerprint = service._compression_history_fingerprint  # noqa: SLF001
    turn_scope = {"task": "continue"}
    checkpoint = {
        "covered_message_count": 2,
        "scope_fingerprint": fingerprint([dict(turn_scope)]),
        "covered_history_fingerprint": "已过期",
        "summary": "不该被用上的摘要。",
        "version": 3,
    }
    history = [dict(item) for item in _HISTORY]

    projected, projection, receipts = service._context_history_after_checkpoint(  # noqa: SLF001
        _FakeStore(checkpoint), "session-1", history, turn_scope,
    )

    assert projected == history, "前缀对不上时不许换模型输入"
    assert projection == {}
    assert receipts == []
