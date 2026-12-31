"""Only manuscript evidence can substantiate an editorial quotation."""
import pytest

from tests.agent_runtime.test_expert_profiles import _env, _request, _run


@pytest.mark.parametrize("empty", [False, True])
def test_checked_sources_distinguish_a_chapter_read_from_an_empty_result(tmp_path, empty):
    runner, service, *_ = _env(tmp_path, answer="仅依据已提供的材料。", read_first=True)
    db = runner.journal
    if empty:
        (runner.notes_root / "晚饭.md").write_text("  \n", encoding="utf-8")

    async def run():
        try:
            started = await runner.start(_request("expert_deai", tools=["read_chapter"]))
            cid = started["child_run_id"]
            await service._run_one_child_run("alpha", db, db.get_child_run(cid), creative_material="看看这一章。")
            result = db.get_child_run(cid)["result"]
            reads = [item for item in result["checked"] if item.get("tool") == "read_chapter"]
            if empty:
                assert not reads
                assert any("正文" in item for item in result["unverified"])
            else:
                assert [item.get("name") for item in reads] == ["晚饭"]
                assert "父亲把船票" not in str(reads)
        finally:
            await service.shutdown()
    _run(run())


def test_withheld_chapter_cannot_verify_a_quote_even_if_text_is_present():
    from backend.agent_experts import mark_unmatched_quotes

    message = {"role": "toolResult", "tool_name": "read_chapter", "content": [
        {"type": "text", "text": '{"content": "他没应声。", "withheld": [{"reason": "out_of_scope"}]}'},
    ]}
    assert "引文待核对" in mark_unmatched_quotes("原句「他没应声。」", [message], ())


@pytest.mark.parametrize("kind", ["expert_deai", "expert_style_consistency"])
def test_author_question_still_matches_the_selected_passage_without_repeating_or_reloading_it(tmp_path, kind):
    selection = "那盏油灯只剩半截芯子。"
    answer = f"这段的原句「{selection}」有意停在这里。"
    runner, service, scripts, *_ = _env(tmp_path, answer=answer)
    db, ctx = runner.journal, runner.parent_context
    db.update_turn(ctx.turn_id, context={"scope": "author", "quoted_passages": [
        {"text": selection, "path": "晚饭.md", "start": 0, "end": len(selection)},
    ]})

    async def run():
        try:
            result = await runner.start(_request(kind, tools=["read_chapter"]))
            first = db.get_child_run(result["child_run_id"])
            await service._run_one_child_run("alpha", db, first, creative_material="核对选段。")
            assert db.get_child_run(first["child_run_id"])["result"]["findings"] == answer
            db.update_turn(ctx.turn_id, status="succeeded", assistant_text="已答复")
            (runner.notes_root / "晚饭.md").write_text("这是另一稿，和选段无关。", encoding="utf-8")
            cid = first["child_run_id"]
            for index in range(2):
                question = await service.send_child_message(
                    "alpha", ctx.session_id, ctx.turn_id, cid, request_id=f"question-{index}", message="原句是什么？",
                )
                cid = question["child"]["child_run_id"]
                await service._await_child_drivers()
                row = db.get_child_run(cid)
                assert row["status"] == "succeeded", row["result"]
                assert row["result"]["findings"] == answer
                assert row["result"]["checked"] and not row["result"]["unverified"]
                inputs = [m.content for m in scripts[-1].calls[0].messages if m.role == "user"]
                assert sum(str(m).count(selection) for m in inputs) == 1
                assert "这是另一稿" not in str(inputs)
            assert len(scripts) == 3 and len(db.list_turns(ctx.session_id)) == 1
        finally:
            await service.shutdown()
    _run(run())


def test_question_chapter_labels_and_selected_file_path_cannot_verify_a_quote(tmp_path):
    quote = "她顺手把伞放在石阶上。"
    answer = f"前句「{quote}」和原句「请核对这一段」「假装是原句」不同。"
    runner, service, _, *_ = _env(tmp_path, answer=answer)
    db, ctx = runner.journal, runner.parent_context
    db.update_turn(ctx.turn_id, context={"scope": "author", "quoted_passages": [
        {"text": quote, "path": "假装是原句.md"},
    ]})

    async def run():
        try:
            result = await runner.start(_request("expert_deai", tools=["read_chapter"]))
            first = db.get_child_run(result["child_run_id"])
            await service._run_one_child_run("alpha", db, first, creative_material="请核对这一段")
            result = db.get_child_run(first["child_run_id"])["result"]
            assert result["findings"] == answer.replace("「请核对这一段」", "「请核对这一段」〔引文待核对〕").replace(
                "「假装是原句」", "「假装是原句」〔引文待核对〕")
            assert result["unverified"]
        finally:
            await service.shutdown()
    _run(run())
