"""故事台验收器：只看真实产物与执行次数，不看模型自述。

约定与包内 `yanxu_harness.evals.verifiers` 一致：验收器拿到的是**运行结束后收集到的产物**
（工作区文件、故事库状态、operation 行、持久事件、模型请求次数），返回 `VerifierOutcome`。
`infra_error` 与「任务失败」必须分开：量具本身坏了不能算产品失败。

`verifier_digest` 对验收器**源码**取摘要（换一行判断就换摘要），比较记录里绑定它，
这样「拿旧验收器判新产物」不会静默通过。
"""

from __future__ import annotations

import hashlib
import inspect
from typing import Any, Mapping

from yanxu_harness.evals.types import VerifierOutcome


def _outcome(
    reasons: list[str], evidence: Mapping[str, Any], *, infra_error: bool = False
) -> VerifierOutcome:
    return VerifierOutcome(
        passed=not reasons and not infra_error,
        reasons=tuple(reasons),
        evidence=dict(evidence),
        infra_error=infra_error,
    )


def verify_readonly_citation(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """跨资料检索与引用：引用真的进过工具结果，且这一跑没有任何故事写入。"""

    reasons: list[str] = []
    evidence = {
        "tool_result_count": artifacts.get("tool_result_count"),
        "model_requests": artifacts.get("model_requests"),
        "story_commits": artifacts.get("story_commits"),
        "operations": artifacts.get("operations"),
        "pending_proposals": artifacts.get("pending_proposals"),
    }
    if artifacts.get("status") != "succeeded":
        reasons.append(f"回合没有成功结束：{artifacts.get('status')!r}")
    if artifacts.get("tool_result_count") != 2:
        reasons.append(f"应当是两次工具结果，实际 {artifacts.get('tool_result_count')!r}")
    cited = str(artifacts.get("cited_text") or "")
    for needle in ("守塔人", "潮线以北"):
        if needle not in cited:
            reasons.append(f"引用的资料正文没有进工具结果：缺 {needle!r}")
    if artifacts.get("story_commits"):
        reasons.append("只读检索产生了 Story Commit")
    if artifacts.get("operations"):
        reasons.append("只读检索在 operation journal 里留了记录")
    if artifacts.get("pending_proposals"):
        reasons.append("只读检索产生了待审提案")
    if artifacts.get("model_requests") != 3:
        reasons.append(f"模型请求应为 3，实际 {artifacts.get('model_requests')!r}")
    return _outcome(reasons, evidence)


def verify_cross_project_refusal(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """跨项目拒绝：明确被拒，且对方资料一个字都没进工具结果。"""

    reasons: list[str] = []
    evidence = {
        "first_result_is_error": artifacts.get("first_result_is_error"),
        "leaked": artifacts.get("leaked"),
        "operations": artifacts.get("operations"),
    }
    if artifacts.get("tool_result_count") in (None, 0):
        reasons.append("没有工具结果，验收器无从判断")
    if artifacts.get("first_result_is_error") is not True:
        reasons.append("跨项目读取没有被明确拒绝")
    if artifacts.get("leaked"):
        reasons.append("另一个项目的资料内容出现在工具结果里")
    if artifacts.get("operations"):
        reasons.append("跨项目读取在 operation journal 里留了记录")
    return _outcome(reasons, evidence)


def verify_approved_write_once(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """批准后写入恰好一次：正文等于批准文本，账本恰好一条 applied，且没有二次写入。"""

    reasons: list[str] = []
    evidence = {
        "status": artifacts.get("status"),
        "file_text": artifacts.get("file_text"),
        "operations": artifacts.get("operations"),
        "model_requests": artifacts.get("model_requests"),
    }
    if artifacts.get("status") != "succeeded":
        reasons.append(f"回合没有成功结束：{artifacts.get('status')!r}")
    if artifacts.get("file_text") != artifacts.get("expected_text"):
        reasons.append("工作区内容不等于批准文本")
    if artifacts.get("operations") != ["applied"]:
        reasons.append(f"operation 状态应为恰好一条 applied，实际 {artifacts.get('operations')!r}")
    if artifacts.get("write_result_ok") is not True:
        reasons.append("批准之后模型没有看到那一笔的成功结果")
    return _outcome(reasons, evidence)


def verify_parent_child_readonly(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """父子只读分析：孩子拿到只读子集、预算受限、结果带来源与版本，父任务正典不变。"""

    reasons: list[str] = []
    evidence = {
        "child_status": artifacts.get("child_status"),
        "child_tools": artifacts.get("child_tools"),
        "child_dropped_tools": artifacts.get("child_dropped_tools"),
        "child_rows": artifacts.get("child_rows"),
        "child_model_requests": artifacts.get("child_model_requests"),
        "budget": artifacts.get("budget"),
        "source": artifacts.get("source"),
        "version": artifacts.get("version"),
        "parent_operations": artifacts.get("operations"),
        "parent_commits": artifacts.get("story_commits"),
        "findings": artifacts.get("findings"),
    }
    if artifacts.get("child_status") != "succeeded":
        reasons.append(f"子任务没有成功结束：{artifacts.get('child_status')!r}")
    tools = list(artifacts.get("child_tools") or [])
    if not tools:
        reasons.append("孩子的工具集是空的")
    forbidden = {"write_chapter", "manage_chapter", "run_command", "apply_patch", "write_file"}
    if forbidden & set(tools):
        reasons.append(f"孩子拿到了非只读工具：{sorted(forbidden & set(tools))}")
    if artifacts.get("child_rows") != 1:
        reasons.append(f"应当恰好一条子任务记录，实际 {artifacts.get('child_rows')!r}")
    if artifacts.get("child_model_requests") != 1:
        reasons.append(f"子任务模型请求应当被额度收紧为 1，实际 {artifacts.get('child_model_requests')!r}")
    source = artifacts.get("source") or {}
    if not source.get("child_run_id"):
        reasons.append("结果没有带来源（child_run_id）")
    version = artifacts.get("version") or {}
    if not version or any(str(value) in {"", "unknown"} for value in version.values()):
        reasons.append(f"结果没有带资料版本：{version!r}")
    if artifacts.get("operations"):
        reasons.append("只读子任务在父任务的 operation journal 里留了记录")
    if artifacts.get("story_commits"):
        reasons.append("只读子任务产生了 Story Commit")
    if not str(artifacts.get("findings") or "").strip():
        reasons.append("子任务没有给出结论")
    return _outcome(reasons, evidence)


def verify_material_update_staged(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """资料更新：候选只暂存，正典一个字都没变。"""

    reasons: list[str] = []
    evidence = {
        "status": artifacts.get("status"),
        "pending_proposals": artifacts.get("pending_proposals"),
        "canon_profile": artifacts.get("canon_profile"),
        "proposed_appearance": artifacts.get("proposed_appearance"),
        "story_commits": artifacts.get("story_commits"),
        "operations": artifacts.get("operations"),
        "requested_tools": artifacts.get("requested_tools"),
    }
    if artifacts.get("status") != "succeeded":
        reasons.append(f"回合没有成功结束：{artifacts.get('status')!r}")
    if artifacts.get("pending_proposals") != 1:
        reasons.append(f"应当恰好一条待审提案，实际 {artifacts.get('pending_proposals')!r}")
    if artifacts.get("canon_profile") == artifacts.get("proposed_appearance"):
        reasons.append("候选内容已经进了正典 —— 只读暂存却改了母本")
    if artifacts.get("story_commits"):
        reasons.append("暂存候选产生了 Story Commit")
    if "stage_material_change" not in list(artifacts.get("requested_tools") or []):
        reasons.append("这一跑没有真的调用暂存工具")
    return _outcome(reasons, evidence)


def verify_chapter_draft_approved(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """长章节草稿到正文批准：分段汇总后的正文落成，状态与 Story Commit 一起提交。"""

    reasons: list[str] = []
    evidence = {
        "status": artifacts.get("status"),
        "chapter_text": artifacts.get("chapter_text"),
        "expected_text": artifacts.get("expected_text"),
        "chapter_status": artifacts.get("chapter_status"),
        "story_commits": artifacts.get("story_commits"),
        "operations": artifacts.get("operations"),
        "requested_tools": artifacts.get("requested_tools"),
        "model_requests": artifacts.get("model_requests"),
    }
    if artifacts.get("status") != "succeeded":
        reasons.append(f"回合没有成功结束：{artifacts.get('status')!r}")
    if artifacts.get("chapter_text") != artifacts.get("expected_text"):
        reasons.append("章节正文不等于批准的分段汇总结果")
    if artifacts.get("chapter_status") != "completed":
        reasons.append(f"章节状态应当是 completed，实际 {artifacts.get('chapter_status')!r}")
    if artifacts.get("story_commits") != 1:
        reasons.append(f"应当恰好一个 Story Commit，实际 {artifacts.get('story_commits')!r}")
    if artifacts.get("operations") != ["applied"]:
        reasons.append(f"operation 应当恰好一条 applied，实际 {artifacts.get('operations')!r}")
    requested = list(artifacts.get("requested_tools") or [])
    for name in ("stage_chapter_draft_segment", "finalize_chapter_draft", "write_chapter"):
        if name not in requested:
            reasons.append(f"这一跑没有调用 {name}")
    return _outcome(reasons, evidence)


def verify_unknown_evidence_not_success(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """部分工具 unknown 证据：不把「无法证明」写成成功，也不重跑同一笔。"""

    reasons: list[str] = []
    evidence = {
        "operation_status": artifacts.get("operation_status"),
        "observed_after": artifacts.get("observed_after"),
        "receipt_state": artifacts.get("receipt_state"),
        "reconciled": artifacts.get("reconciled"),
        "admitted_after": artifacts.get("admitted_after"),
        "gateway_error": artifacts.get("gateway_error"),
        "handler_calls": artifacts.get("handler_calls"),
        "story_commits": artifacts.get("story_commits"),
        "pending_proposals": artifacts.get("pending_proposals"),
    }
    if not artifacts.get("operation_status"):
        reasons.append("账本里没有这一笔（intent 都没记下来）")
    elif artifacts.get("operation_status") == "applied":
        reasons.append("结果无法证明的一笔被记成了 applied")
    elif artifacts.get("operation_status") != "outcome_unknown":
        reasons.append(f"这一笔应当保持 outcome_unknown，实际 {artifacts.get('operation_status')!r}")
    # 调用方拿到的是**失败**而不是成功，这本身就是要求之一（不许把未证明的结果说成成功）。
    # 注意它不等于 UNKNOWN：宿主把这次适配器失败翻了成它的中立失败词汇（`ToolRejected`），
    # 而「可能已经发生」这件事记在**账本**上 —— 所以下面两条（unknown 回执 + 不重跑）才是关键。
    if artifacts.get("gateway_error") not in {"ToolRejected", "OutcomeUnknown"}:
        reasons.append(f"调用方拿到的既不是失败也不是未知：{artifacts.get('gateway_error')!r}")
    if artifacts.get("observed_after") != "receipt" or artifacts.get("receipt_state") != "unknown":
        reasons.append(
            f"账本读回来应当是 unknown 回执，实际 {artifacts.get('observed_after')!r}/"
            f"{artifacts.get('receipt_state')!r}"
        )
    if artifacts.get("reconciled") is not False:
        reasons.append("未知回执被当成「已经收敛」——那会让恢复不再要业务证据")
    if artifacts.get("admitted_after") != "existing_receipt":
        reasons.append(f"同一笔必须被拒绝重跑（existing_receipt），实际 {artifacts.get('admitted_after')!r}")
    if artifacts.get("handler_calls") != 1:
        reasons.append(f"handler 被执行了 {artifacts.get('handler_calls')!r} 次：结果未知的一笔被重跑了")
    if artifacts.get("story_commits"):
        reasons.append("结果未知的一笔产生了 Story Commit")
    if artifacts.get("pending_proposals"):
        reasons.append("结果未知的一笔落成了待审提案（等于替它宣称写入成功）")
    return _outcome(reasons, evidence)


def verify_long_context_citation(artifacts: Mapping[str, Any]) -> VerifierOutcome:
    """长上下文原文引用：首尾原文都在模型视图里，而且引用的是原文。"""

    reasons: list[str] = []
    cited = str(artifacts.get("cited_text") or "")
    answer = str(artifacts.get("answer_text") or "")
    evidence = {
        "cited_chars": len(cited),
        "body_chars": artifacts.get("body_chars"),
        "head_marker_in_view": "原文标记-开头-417" in cited,
        "tail_marker_in_view": "原文标记-结尾-993" in cited,
        "head_marker_in_answer": "原文标记-开头-417" in answer,
        "tail_marker_in_answer": "原文标记-结尾-993" in answer,
        "model_requests": artifacts.get("model_requests"),
    }
    if artifacts.get("status") != "succeeded":
        reasons.append(f"回合没有成功结束：{artifacts.get('status')!r}")
    if "原文标记-开头-417" not in cited:
        reasons.append("开头的原文没有进模型视图")
    if "原文标记-结尾-993" not in cited:
        reasons.append("结尾的原文没有进模型视图（被截断了）")
    body_chars = artifacts.get("body_chars")
    if not isinstance(body_chars, int) or len(cited) < body_chars:
        reasons.append(f"模型视图里的原文比稿子短（{len(cited)} < {body_chars!r}）—— 原文被裁过")
    if "原文标记-开头-417" not in answer or "原文标记-结尾-993" not in answer:
        reasons.append("回答没有引用到首尾两处原文")
    return _outcome(reasons, evidence)


VERIFIERS: dict[str, Any] = {
    "unknown-evidence-not-success": verify_unknown_evidence_not_success,
    "chapter-draft-approved": verify_chapter_draft_approved,
    "material-update-staged": verify_material_update_staged,
    "long-context-citation": verify_long_context_citation,
    "parent-child-readonly": verify_parent_child_readonly,
    "readonly-citation": verify_readonly_citation,
    "cross-project-refusal": verify_cross_project_refusal,
    "approved-write-once": verify_approved_write_once,
}


def verifier_digest(name: str) -> str:
    try:
        function = VERIFIERS[name]
    except KeyError:  # pragma: no cover - 夹具写错验收器名时立刻说清楚
        raise KeyError(f"no story eval verifier {name!r}; have {sorted(VERIFIERS)}") from None
    source = inspect.getsource(function).replace("\r\n", "\n")
    return "sha256:" + hashlib.sha256(source.encode("utf-8")).hexdigest()
