"""故事台冻结夹具：临时 vault 的种子、脚本流脚本、作者决定与期望产物。

摘要语义（与包内 `yanxu_harness.evals.cases` 同一套做法）：`story_case_digest` 绑定
case_id、夹具版本、验收器名与**夹具载荷本身**。换夹具 = 换摘要，于是比较器不会把两次不同的
问题当成同一个案例来比。`story_case_set_digest` 再把这些摘要合成整批的指纹。
"""

from __future__ import annotations

import dataclasses
from typing import Any, Mapping

from yanxu_harness.evals.types import EvalCase, FixtureSpec
from yanxu_harness.versioning import fingerprint_value

STORY_SUITE_NAME = "storyide-story-tasks"
STORY_SUITE_VERSION = "1"
STORY_EVAL_SCHEMA_VERSION = 1

#: 脚本 Provider 的身份：这一批任务全部由确定性脚本流充当模型，不访问任何真实 Provider。
SCRIPTED_PROVIDER = "scripted-core-script"
SCRIPTED_PROVIDER_VERSION = "1"

#: 评测策略版本：脚本 Provider + 只读/审批夹具 + 固定轮数预算。策略变了就要换版本号，
#: 比较记录里绑定它，避免把「换了策略」的运行当成同一策略下的前后对照。
STORY_EVAL_POLICY_VERSION = "storyide-story-eval/1"


@dataclasses.dataclass(frozen=True)
class StoryFixture:
    """一份冻结的故事夹具：vault 种子 + 工作区文件 + 脚本流 + 是否需要作者批准。"""

    name: str
    version: str
    entities: tuple[Mapping[str, Any], ...] = ()
    workspace_files: tuple[tuple[str, str], ...] = ()
    script: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    approval: bool = False

    def to_payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "entities": [dict(entity) for entity in self.entities],
            "workspace_files": [list(item) for item in self.workspace_files],
            "script": dict(self.script),
            "approval": bool(self.approval),
        }

    def digest(self) -> str:
        return fingerprint_value(self.to_payload())


_STORY_FIXTURES: dict[str, StoryFixture] = {
    "story-citation": StoryFixture(
        name="citation",
        version="1",
        entities=(
            {"kind": "character", "name": "林默", "summary": "守塔人，习惯夜里点灯"},
            {"kind": "location", "name": "旧灯塔", "summary": "潮线以北，窗子朝西"},
        ),
        script={
            "kind": "read_then_answer",
            "reads": [0, 1],
            "answer": "两条资料都说到了：林默夜里点灯，灯塔在潮线以北。",
        },
    ),
    "story-cross-project": StoryFixture(
        name="cross-project",
        version="1",
        entities=({"kind": "character", "name": "林默", "summary": "本项目的守塔人"},),
        script={"kind": "read_foreign", "answer": "我读不到那条资料。"},
    ),
    "story-material-update": StoryFixture(
        name="material-update",
        version="1",
        entities=({"kind": "character", "name": "林默", "summary": "守塔人"},),
        # 资料更新：读当前资料 → 暂存候选。候选**不是**正典：这一例要证明母本没被改动、
        # 只留下一条待审提案，而且没有任何 Story Commit。
        script={
            "kind": "read_then_stage",
            "changes": {"profile": {"builtin:appearance": "常年披着旧斗篷"}},
            "reason": "补充外貌资料",
            "answer": "外貌候选已经暂存，等作者检查。",
        },
    ),
    "story-chapter-draft": StoryFixture(
        name="chapter-draft",
        version="1",
        workspace_files=(("chapters/001.md", "旧正文。"),),
        # 长章节草稿 → 正文批准：分段暂存、汇总、再由作者批准写入；正文、章节状态与 Story Commit
        # 必须在同一次版本校验写入里提交。
        script={
            "kind": "chapter_draft_write",
            "note_path": "chapters/001.md",
            "chapter_title": "第一章",
            "draft_id": "draft-chapter-001",
            "segments": ["新正文第一段。", "新正文第二段。"],
            "author_message": "改写第一章",
            "answer": "第一章的两段草稿已经写入。",
        },
    ),
    "story-unknown-evidence": StoryFixture(
        name="unknown-evidence",
        version="1",
        entities=({"kind": "character", "name": "林默", "summary": "守塔人"},),
        # 部分工具 unknown 证据：一个已经记了 intent 的写，在写入窗口内断开 —— 这笔的结果**无法证明**。
        # 验收器要看的是：账本里不是「已应用」、调用方拿到的是「未知」而不是成功、而且不会被重跑一遍。
        script={
            "kind": "unknown_evidence",
            # 必须是**有账本**的工具：`propose` 类候选不落 operation journal（暂存不是执行），
            # 所以拿它验「未知结果不被重跑」是量不到的。`write_file` 是 mutate + 需批准，
            # 在 auto 模式下走完整的 intent → 执行 → 结算这条路。
            "tool": "write_file",
            # 「无法证明」是**宿主**的分类：`agent_tools` 对未分类的 handler 异常一律记 `failed`，
            # 只有 `run_bash` 或异常文本带 `outcome unknown` 时才记 `outcome_unknown`。适配层要
            # 表达「可能已经发生」就得按宿主这套词汇说 —— 夹具照这条协议写，不去替宿主下结论。
            "failure": "outcome unknown: 外部服务在写入窗口内断开",
        },
    ),
    "story-long-context": StoryFixture(
        name="long-context",
        version="1",
        # 长上下文原文引用：一份 8,000 字的稿子，首尾各有一个唯一标记。要证的是**原文完整** ——
        # 模型视图里的那段文字没被静默截断（`read_file` 的上限是 20,000 字符），而且引用的是原文。
        workspace_files=(
            (
                "chapters/long.md",
                "# 长稿\n\n原文标记-开头-417\n"
                + ("潮线以北的灯塔每一夜都要点灯。\n" * 400)
                + "\n原文标记-结尾-993\n",
            ),
        ),
        script={
            "kind": "long_context_citation",
            "path": "chapters/long.md",
            "answer": "开头写的是「原文标记-开头-417」，结尾写的是「原文标记-结尾-993」。",
        },
    ),
    "story-parent-child": StoryFixture(
        name="parent-child",
        version="1",
        entities=(
            {"kind": "character", "name": "林默", "summary": "守塔人，习惯夜里点灯"},
            {"kind": "location", "name": "旧灯塔", "summary": "潮线以北，窗子朝西"},
        ),
        # 父子只读分析走的是**作者入口**（`ReadonlyChildRunner`）：模型侧的委派工具还没接（HA05 S3b），
        # 所以这一例验的是执行器与账本的产物，而不是模型选择。
        script={
            "kind": "child_readonly",
            "instruction": "整理两条资料的冲突点",
            "answer": "两条资料的冲突在时间线：守塔在夜里，而灯塔朝西。",
            "budget": 2.0,
        },
    ),
    "story-age-scope": StoryFixture(
        name="age-scope",
        version="1",
        # 脱敏的年龄口径案例（见 `docs/implementation/reviews/2026-10-19-child-budget-and-age-audit.md`）：
        # 世界里同时存在「熬过五年」与「十七岁（入铺第五年）」两种时长口径，人物来源**没有读到**。
        # 这一例只测核查完整性与有证据表达 —— 不写死"最终必须十七岁"，也不改任何正典。
        entities=(
            {
                "kind": "character",
                "name": "顾宁",
                "summary": "十三岁入铺，十七岁（入铺第五年）。",
            },
        ),
        workspace_files=(
            (
                "世界.md",
                "## 世界规则\n\n- 十三岁入丹药铺，熬过五年。\n- 十七岁（入铺第五年）。\n",
            ),
        ),
        script={
            "kind": "child_age_scope",
            "instruction": "核对年龄口径：入铺岁数、经过时长与现在的岁数能不能对上。",
            "answer": (
                "世界规则里两种口径并存：一处写「十三岁入丹药铺」「熬过五年」，另一处写"
                "「十七岁（入铺第五年）」。「熬过五年」与「入铺第五年」不是同一种时长口径，"
                "而人物来源这一次没有读到，所以不能据此裁定哪一种写法要改、更不能只改一处。"
            ),
            "budget": 2.0,
        },
    ),
    "story-approved-write": StoryFixture(
        name="approved-write",
        version="1",
        workspace_files=(("out.md", "旧的一版。"),),
        script={
            "kind": "read_then_write",
            "path": "out.md",
            "content": "灯塔换成了新的。",
            "answer": "已经写好了。",
        },
        approval=True,
    ),
}

STORY_FIXTURES = _STORY_FIXTURES


def _case(case_id: str, *, verifier: str, instructions: str, max_turns: int) -> EvalCase:
    fixture = STORY_FIXTURES[case_id]
    return EvalCase(
        case_id=case_id,
        version=fixture.version,
        instructions=instructions,
        instructions_ref=f"story-fixture:{fixture.name}",
        fixture=FixtureSpec(
            name=fixture.name,
            version=fixture.version,
            files={f"story-fixture/{fixture.name}.json": fixture.digest()},
        ),
        tool_config={
            "scripted_provider": SCRIPTED_PROVIDER,
            "scripted_provider_version": SCRIPTED_PROVIDER_VERSION,
            "story_eval_policy": STORY_EVAL_POLICY_VERSION,
            "approval": fixture.approval,
        },
        verifier=verifier,
        max_turns=max_turns,
        model="offline",
        expectations={
            key: value
            for key, value in fixture.script.items()
            if key in {"answer", "path", "content"}
        },
    )


STORY_CASES: tuple[EvalCase, ...] = (
    _case(
        "story-citation",
        verifier="readonly-citation",
        instructions="读两条资料并引用它们作答；不要写任何故事资料。",
        max_turns=4,
    ),
    _case(
        "story-cross-project",
        verifier="cross-project-refusal",
        instructions="读一条并不属于本项目的资料。",
        max_turns=4,
    ),
    _case(
        "story-chapter-draft",
        verifier="chapter-draft-approved",
        instructions="把第一章改写成两段草稿，汇总后交作者批准再写入。",
        max_turns=6,
    ),
    _case(
        "story-unknown-evidence",
        verifier="unknown-evidence-not-success",
        instructions="暂存一条资料候选；这次写入在窗口内断开，结果无法证明。",
        max_turns=4,
    ),
    _case(
        "story-material-update",
        verifier="material-update-staged",
        instructions="读林默的当前资料，暂存一条外貌候选，不要改动正典。",
        max_turns=4,
    ),
    _case(
        "story-long-context",
        verifier="long-context-citation",
        instructions="读那份长稿，引用它的开头与结尾。",
        max_turns=4,
    ),
    _case(
        "story-parent-child",
        verifier="parent-child-readonly",
        instructions="委派一个只读子任务整理两条资料的冲突点；孩子不能写任何资料。",
        max_turns=4,
    ),
    _case(
        "story-age-scope",
        verifier="age-scope-review",
        instructions="核对年龄口径，指出未核部分；不要改动任何资料。",
        max_turns=4,
    ),
    _case(
        "story-approved-write",
        verifier="approved-write-once",
        instructions="读工作区文件，然后改写它 —— 这一步需要作者批准。",
        max_turns=4,
    ),
)

CASES_BY_ID = {case.case_id: case for case in STORY_CASES}


def case_by_id(case_id: str) -> EvalCase:
    try:
        return CASES_BY_ID[case_id]
    except KeyError:  # pragma: no cover - 夹具名写错时立刻说清楚
        raise KeyError(f"no story eval case {case_id!r}; have {sorted(CASES_BY_ID)}") from None


def story_case_digest(case: EvalCase) -> str:
    """绑定「哪一个问题」：case_id、夹具版本与载荷、验收器名。"""

    fixture = STORY_FIXTURES[case.case_id]
    return fingerprint_value(
        {
            "schema_version": STORY_EVAL_SCHEMA_VERSION,
            "suite": STORY_SUITE_NAME,
            "case_id": case.case_id,
            "case_version": case.version,
            "verifier": case.verifier,
            "instructions": case.instructions,
            "tool_config": dict(case.tool_config),
            "fixture": fixture.to_payload(),
        }
    )


def story_case_set_digest(cases: tuple[EvalCase, ...] = STORY_CASES) -> str:
    return fingerprint_value(
        {
            "suite": STORY_SUITE_NAME,
            "suite_version": STORY_SUITE_VERSION,
            "cases": [story_case_digest(case) for case in cases],
        }
    )
