"""K06 残余的第一格：Agent 记忆这条读路径。

记忆不是故事记录（`source_refs` 是自由格式的引用），但**它能把秘密抄进正文**。
所以这一格的口径只能是两条：
1. 带着可判引用的那条记忆，按它引用的记录判（引了视角不该看的东西，就不给这条记忆）；
2. 没有可判引用的那条，只能"报"不能"判" —— 把它算成"已核过"就是假保证。
"""

from __future__ import annotations

import asyncio
import json

from backend.agent_memory import AgentMemoryStore
from backend.agent_tools import (
    AgentToolContext,
    GetAgentMemoryArgs,
    SearchAgentMemoryArgs,
    _get_agent_memory,
    _search_agent_memory,
)
from backend.story_state import StoryStateStore
from backend.utils import save_note

SECRET = "示例人物乙把钥匙藏进了灯座的夹层"
WORKING_MARKER = "工作备忘：下一场让示例人物先说谎，再说灯塔"
UNANNOTATED_MARKER = "作者偏好：三行以内，不许连续同长度"


def _novel(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
    body = "# 第1章\n\n灯塔熄了一刻，甲板上只剩风声。\n"
    save_note(str(notes), "章节/0001.md", body)
    chapter = store.create_chapter(
        note_path="章节/0001.md", title="第1章 灯灭之夜", status="drafting", pov_entity_id=shen
    )
    secret = store.create_fact(
        subject_entity_id=ahe, predicate="hid", object_value=SECRET, status="active"
    )
    store.record_cognition(ahe, record_type="fact", record_id=secret["id"], stance="knows", content="在夹层")
    return store, notes, shen, chapter, secret


def _memory(store, *, content: str, refs: list[dict]) -> dict:
    memory = AgentMemoryStore(store)
    candidate = memory.propose_long_term(kind="preference", content=content, source_refs=refs)
    return memory.activate_long_term(candidate["id"], expected_revision=1)


def _ctx(store, notes, snapshot, tmp_path):
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot=snapshot,
    )


def test_a_memory_citing_a_forbidden_record_is_not_content_for_this_viewer(tmp_path):
    """记忆抄了秘密，就按那条秘密的门禁走，不能因为"它是记忆"就免检。"""
    store, notes, shen, chapter, secret = _novel(tmp_path)
    item = _memory(
        store,
        content=f"备忘：{SECRET}",
        refs=[{"type": "fact", "id": secret["id"]}],
    )
    pov = asyncio.run(
        _search_agent_memory(
            _ctx(store, notes, {"scope": "pov", "chapter_id": chapter["id"]}, tmp_path),
            SearchAgentMemoryArgs(query="钥匙"),
        )
    )
    assert SECRET not in json.dumps(pov, ensure_ascii=False), "记忆把秘密原样带进 POV 生成输入"
    assert item["id"] in {row["record_id"] for row in pov["withheld"]}, pov["withheld"]

    author = asyncio.run(
        _search_agent_memory(
            _ctx(store, notes, {"scope": "author"}, tmp_path), SearchAgentMemoryArgs(query="钥匙")
        )
    )
    assert SECRET in json.dumps(author, ensure_ascii=False), "作者档读不到：夹具或检索没成立"
    assert author["withheld"] == []



def test_unjudgeable_memory_text_is_not_carried_into_a_pov_run_in_either_face(tmp_path):
    """DEC-005 把这一族裁掉了：判不动的记忆文本（工作记忆 + 没有引用的长期记忆）不进被过滤那一趟。

    片 11 当时钉的是"照带但自报缺口"，因为那时处置还没裁（OPEN-022）。裁定下来了，
    这一条把它改成"不带 + 仍然自报"，并且两头都钉：
    - 作者档**照旧读得到**（裁的是模型面，不是把记忆删了）；
    - 工作记忆那一段留指纹与修订号，只清正文 —— 全清会被读成"工作记忆是空的"。
    还有第三头：判得动且可给的那条不许被顺带裁掉（防"一刀切"式假安全）。
    """

    store, notes, _shen, chapter, _secret = _novel(tmp_path)
    memory = AgentMemoryStore(store)
    memory.replace_short_term("# 工作记忆\n\n- " + WORKING_MARKER + "\n")
    _memory(store, content=UNANNOTATED_MARKER, refs=[])
    _memory(store, content="灯座风向：今晚东北风", refs=[{"type": "chapter", "id": chapter["id"]}])

    pov = asyncio.run(
        _search_agent_memory(
            _ctx(store, notes, {"scope": "pov", "chapter_id": chapter["id"]}, tmp_path),
            SearchAgentMemoryArgs(query=""),
        )
    )
    author = asyncio.run(
        _search_agent_memory(
            _ctx(store, notes, {"scope": "author"}, tmp_path), SearchAgentMemoryArgs(query="")
        )
    )
    author_blob = json.dumps(author, ensure_ascii=False)
    assert WORKING_MARKER in author_blob and UNANNOTATED_MARKER in author_blob, (
        "夹具前提：作者档本来就读得到工作记忆与那份没有引用的长期记忆"
    )

    pov_blob = json.dumps(pov, ensure_ascii=False)
    assert WORKING_MARKER not in pov_blob, "工作记忆的自由文本还跟着进 POV 的模型输入"
    assert UNANNOTATED_MARKER not in pov_blob, "判不动的长期记忆原文还跟着进 POV 的模型输入"
    assert pov["short_term"]["content"] == "", pov["short_term"]
    assert pov["short_term"]["content_fingerprint"], "指纹也被清掉 ⇒ 模型会读成\u0027这段不存在\u0027"
    assert pov["excluded"]["working_memory"] == 1, "裁了工作记忆却不报数"
    assert pov["scope"]["unjudged_prose"] >= 1, (
        "计数还是要单独报：不报就等于让一个空的 `withheld` 冒充\u0027已按视角核过\u0027"
    )
    assert "今晚东北风" in pov_blob, "判得动且可给的那条被顺带裁掉了：一刀切不是安全"


def test_reading_one_unjudgeable_memory_by_id_does_not_fall_back_to_the_row(tmp_path):
    """这一条是**本片自己造出来**的漏的守门人：`_get_agent_memory` 原来写的是 `kept[0] if kept else item`。

    片 31 把"判不动"从"照给"改成"从 kept 里丢掉"之后，那一支空 `kept` 的回落会把整条原文端回去 ——
    带着一个看起来像"已处置"的外壳。改成 `memory: None` + 计数。
    """

    store, notes, _shen, chapter, _secret = _novel(tmp_path)
    item = _memory(store, content=UNANNOTATED_MARKER, refs=[])

    result = asyncio.run(
        _get_agent_memory(
            _ctx(store, notes, {"scope": "pov", "chapter_id": chapter["id"]}, tmp_path),
            GetAgentMemoryArgs(memory_id=item["id"]),
        )
    )
    assert result["memory"] is None, f"判不动的那条被回落到整行：{result['memory']}"
    assert UNANNOTATED_MARKER not in json.dumps(result, ensure_ascii=False)
    assert result["scope"]["unjudged_prose"] == 1, result["scope"]
    assert result["withheld"] == [], "它不是被判为范围外，不该混进 withheld（那会说谎）"

    author = asyncio.run(
        _get_agent_memory(
            _ctx(store, notes, {"scope": "author"}, tmp_path), GetAgentMemoryArgs(memory_id=item["id"])
        )
    )
    assert (author["memory"] or {}).get("id") == item["id"], "作者档读不到 ⇒ 裁到了作者自己头上"


def test_a_memory_whose_only_reference_died_counts_as_unjudgeable_in_the_tool_face_too(tmp_path):
    """X4 牙检报出"这一处没有判据盯"之后补的这条：工具面的「判不动」与打包层同一个口径。

    这条记忆**有**引用，只是那条事实已经被删了 ⇒ 判定对它仍然没有答案。
    工具面此前只问"引用列表空不空"，这种悬空引用会被算成"判过且放行"；
    与 `#partition_memory_sources` 对齐之后它和空引用同一处置：不带、单独计数。
    """
    store, notes, _shen, chapter, secret = _novel(tmp_path)
    item = _memory(store, content="备忘：灯座那一夜示例人物乙说过一句反话", refs=[{"type": "fact", "id": secret["id"]}])
    store.delete_fact(secret["id"], expected_revision_id=secret["revision_id"])

    pov = asyncio.run(
        _search_agent_memory(
            _ctx(store, notes, {"scope": "pov", "chapter_id": chapter["id"]}, tmp_path),
            SearchAgentMemoryArgs(query=""),
        )
    )
    blob = json.dumps(pov, ensure_ascii=False)
    assert "示例人物乙说过一句反话" not in blob, "悬空引用的记忆原文还进 POV 的模型输入"
    assert pov["scope"]["unjudged_prose"] >= 1, (
        "这种情形必须算进判不动，不许被空的 `withheld` 冒充成已核过"
    )
    assert item["id"] not in {str(row.get("id") or "") for row in pov["long_term"]}, pov["long_term"]

    author = asyncio.run(
        _search_agent_memory(
            _ctx(store, notes, {"scope": "author"}, tmp_path), SearchAgentMemoryArgs(query="")
        )
    )
    assert "示例人物乙说过一句反话" in json.dumps(author, ensure_ascii=False), (
        "裁到了作者自己头上：作者档本来读得到这条记忆"
    )


def test_a_memory_with_nothing_to_judge_says_so_instead_of_looking_clean(tmp_path):
    """没有可判引用的那条只能"报"：不许让 `withheld == []` 被读成"这条已按视角核过"。"""
    store, notes, shen, chapter, _secret = _novel(tmp_path)
    _memory(store, content="作者喜欢短句，不喜欢连续三句同样长度", refs=[])

    result = asyncio.run(
        _search_agent_memory(
            _ctx(store, notes, {"scope": "pov", "chapter_id": chapter["id"]}, tmp_path),
            SearchAgentMemoryArgs(query="短句"),
        )
    )

    assert result["scope"]["filtered"] is True
    assert result["withheld"] == []
    assert result["scope"]["unjudged_prose"] == 1, (
        "有一条记忆没有任何可判的记录引用：这一格只能是'判不动'，不能算已验"
    )


def test_reading_one_memory_by_id_obeys_the_same_gate(tmp_path):
    """按 id 单读一条记忆，和搜索那条走同一道门。"""
    store, notes, _shen, chapter, secret = _novel(tmp_path)
    item = _memory(store, content=f"备忘：{SECRET}", refs=[{"type": "fact", "id": secret["id"]}])

    result = asyncio.run(
        _get_agent_memory(
            _ctx(store, notes, {"scope": "pov", "chapter_id": chapter["id"]}, tmp_path),
            GetAgentMemoryArgs(memory_id=item["id"]),
        )
    )

    assert SECRET not in json.dumps(result, ensure_ascii=False)
    assert [row["record_id"] for row in result["withheld"]] == [item["id"]]
