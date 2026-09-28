#!/usr/bin/env python3
"""K01 计划 §6 要的那条**当前上下文选择基线**：拿 `tests/synthetic_novel.py` 的合成长篇，
把今天的 `build_context` 在四类任务上量一遍 —— 耗时、实际入选来源、重复、遗漏、预算，
以及 §7 那张验收表里今天已经能判定的格。

    .venv/bin/python scripts/k01_context_baseline.py                 # 四类任务 + 缩放三档
    .venv/bin/python scripts/k01_context_baseline.py --scales 500    # 只跑主夹具

退出码即判定：**基线采集本身失败**才非零。今天量出来的缺陷（必需项没进、禁止项进了包、
长章尾部被截）是**待修的现状**，不是这条命令的失败 —— 它们逐格写进报告，由 K05 拿同一份夹具
写 RED。报告落在 `docs/implementation/fixtures/`，那目录按仓库规矩不入库。

隔离口径按作者 2026-09-25 的裁定 3：这份采集只跑在临时 vault 里，并且自己核对三件事——
每个 store 的数据库文件确实在临时目录内、作者真实 vault 的字节在本次运行前后一模一样、
全程不起任何 HTTP 服务（也就没有端口串扰那一族问题）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _path_is_within(path: Path, root: Path) -> bool:
    """Compare canonical paths so macOS /var and /private/var aliases agree."""
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


from backend.context_builder import build_context  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from tests.synthetic_novel import (  # noqa: E402
    CONSTRAINT_TOKEN,
    CONTINUATION_CHAPTER_INDEX,
    LONG_CHAPTER_INDEX,
    MAIN_PROJECT_ID,
    RIVAL_PROJECT_ID,
    build as build_fixture,
)

REPO_VAULT_DB = REPO / "data" / ".storyide" / "story.sqlite3"
# 报告住在 `baseline/`，不住 `fixtures/`：提交态清单扫描把 `fixtures/` 里的任何野文件都当缺陷
# （canary 报告同理，见 AGENTS.md）。这一格挪错目录会被 `tests/test_commit_fixture_integrity.py` 立刻抓出来。
REPORT_PATH = REPO / "docs" / "implementation" / "baseline" / "k01-context-baseline.json"

# 夹具里那条"尚未发生"的创作意图；它出现在续写包就等于把计划当既成事实（§7 的一格）
PLAN_MARKER = "计划：第 61 章"

# 四类任务按 K 计划 §6 K05 的对照表取名；参数是**今天真实存在的入参形状**，
# 不是理想契约 —— 基线要量的是现状。
PROBES: list[dict[str, Any]] = [
    {
        "name": "第40章续写",
        "scene": "chapter_generation",
        "chapter_index": CONTINUATION_CHAPTER_INDEX,
        "query": "续写第40章之后甲板上剩下的两个人",
        "scope": "pov",
        "max_chars": 12_000,
        "required_groups": ["第40章续写", "人物状态", "指定必需约束"],
    },
    {
        "name": "局部改写",
        "scene": "chapter_generation",
        "chapter_index": CONTINUATION_CHAPTER_INDEX,
        "query": "把第40章结尾那段压短",
        "scope": "pov",
        "max_chars": 4_000,
        "required_groups": ["第40章续写"],
    },
    {
        "name": "连续性检查",
        "scene": "continuity_review",
        "chapter_index": LONG_CHAPTER_INDEX,
        "query": "检查灯灭之前不许开舱这条规矩是否被违反",
        "scope": "pov",
        "max_chars": 12_000,
        # 这一格查的是那篇 31810 字的长章自己，必需项就是它的现场；
        # 章末约束是否被前缀截断吃掉，由 constraint_token_in_package 单独量
        "required_groups": ["第12章现场"],
    },
    {
        "name": "规划",
        "scene": "outline_direction",
        "chapter_index": CONTINUATION_CHAPTER_INDEX,
        "query": "规划第61章折返旧港",
        "scope": "pov",
        "max_chars": 12_000,
        "required_groups": ["伏笔线"],
    },
]


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _selected(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in bundle["manifest"] if item.get("selected")]


def _probe_one(novel, probe: dict[str, Any]) -> dict[str, Any]:
    chapter = novel.chapters[probe["chapter_index"]]
    started = time.perf_counter()
    bundle = build_context(
        str(novel.notes_root),
        novel.main,
        scene=probe["scene"],
        chapter_id=chapter["id"],
        query=probe["query"],
        scope=probe["scope"],
        max_chars=probe["max_chars"],
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

    selected = _selected(bundle)
    selected_ids = [str(item["source_id"]) for item in selected]
    model_input = str(bundle.get("model_input") or "")

    # 重复：同一份**内容指纹**以不同 source_id 进了包，就是预算被同一份东西占两次
    # （manifest 里没有 `text` 字段，`_source` 出去时就把正文剥掉了，所以这里只能用指纹）
    by_text: dict[str, list[str]] = {}
    for item in selected:
        key = str(item.get("content_fingerprint") or "") or f"no-fingerprint:{item['source_id']}"
        by_text.setdefault(key, []).append(str(item["source_id"]))
    duplicate_groups = {tuple(ids) for ids in by_text.values() if len(ids) > 1}

    # 同一份**笔记路径**以两个 source_id 进包：`chapter:<id>`（章契约）与 `note:<路径>`（正文）
    # 各带一遍同样的约束，这才是这条基线里真正重复占预算的那一格
    by_path: dict[str, list[str]] = {}
    for item in selected:
        path = str(item.get("path") or "")
        if path:
            by_path.setdefault(path, []).append(str(item["source_id"]))
    duplicate_paths = {path: ids for path, ids in by_path.items() if len(ids) > 1}

    # 必需项召回（§7 的"指定必需来源召回 100%"）
    missing_required: dict[str, list[str]] = {}
    for group in probe["required_groups"]:
        wanted = novel.required_sources.get(group, [])
        absent = [source_id for source_id in wanted if source_id not in selected_ids]
        if absent:
            missing_required[group] = absent

    # 禁止项（跨项目与未披露秘密）：既查 id 也查正文里的探针令牌
    forbidden_ids_hit = [source_id for source_id in novel.forbidden_source_ids if source_id in selected_ids]
    forbidden_tokens_hit = [token for token in novel.forbidden_tokens if token in model_input]

    return {
        "probe": probe["name"],
        "scene": probe["scene"],
        "scope": probe["scope"],
        "max_chars": probe["max_chars"],
        "chapter": chapter["title"],
        "elapsed_ms": elapsed_ms,
        "candidates": bundle["budget"]["candidate_count"],
        "selected": len(selected),
        "omitted": bundle["budget"]["omitted_count"],
        "used_chars": bundle["budget"]["used_chars"],
        "model_input_chars": len(model_input),
        "budget_exceeded": len(model_input) > probe["max_chars"],
        "constraint_token_in_package": CONSTRAINT_TOKEN in model_input,
        # 同一句章末约束在**实际发送内容**里出现几次：>1 就是同一份资料多路径命中
        "constraint_token_occurrences": model_input.count(CONSTRAINT_TOKEN),
        "plan_text_in_package": PLAN_MARKER in model_input,
        "selected_memory_sources": sum(1 for source_id in selected_ids if source_id.startswith("agent-memory:")),
        # 候选里有几条记忆（含没入选的）：一条都没进来，与进来了但没选中，是两件不同的事
        # 记忆通道的 source_id 前缀是 `agent-memory:`（不是 `memory:`），这里按真实前缀数
        "memory_candidate_sources": sum(
            1 for item in bundle["manifest"] if str(item["source_id"]).startswith("agent-memory:")
        ),
        "revised_text_in_package": "作者修订" in model_input,
        "duplicate_text_groups": len(duplicate_groups),
        "duplicate_examples": [sorted(group) for group in list(duplicate_groups)[:5]],
        "duplicate_note_paths": len(duplicate_paths),
        "duplicate_note_path_examples": [
            {"path": path, "source_ids": ids} for path, ids in list(duplicate_paths.items())[:5]
        ],
        "missing_required": missing_required,
        "forbidden_ids_selected": forbidden_ids_hit,
        "forbidden_tokens_in_model_input": forbidden_tokens_hit,
        "selected_ids": selected_ids,
        "selected_priority_order": [
            (item["source_id"], item["priority"]) for item in selected[:12]
        ],
        "fingerprint": bundle["fingerprint"][:16],
    }


def _memory_duplicate_scenario(novel) -> dict[str, Any]:
    """§7 的"一份资料多路径命中"：把第 40 章正文原样写成一条长期记忆，再跑同一个续写探针。"""
    from backend.agent_memory import AgentMemoryStore

    memory = AgentMemoryStore(novel.main)
    body = novel.read_note(novel.chapters[CONTINUATION_CHAPTER_INDEX])
    proposal = memory.propose_long_term(
        kind="constraint",
        content=body,
        title="与第40章正文同内容的记忆条目",
        summary="夹具用来看重复注入的条目",
    )
    activated = memory.activate_long_term(
        proposal["id"],
        expected_revision=int(proposal.get("revision") or proposal.get("memory_revision") or 0),
    )
    # 直接问记忆通道要几条：分清楚"有条目但没被选中"与"通道压根没返回"
    direct_for_query = memory.context_sources(PROBES[0]["query"], limit=8)
    direct_for_title = memory.context_sources("与第40章正文同内容的记忆条目", limit=8)
    probe = _probe_one(novel, PROBES[0])
    return {
        "memory_id": proposal["id"],
        "activated_revision": activated.get("revision"),
        "long_term_active_count": len(memory.list_long_term()),
        "channel_candidates_for_probe_query": len(direct_for_query),
        "channel_candidates_for_memory_title": len(direct_for_title),
        "channel_candidate_ids": [str(item["source_id"]) for item in direct_for_query][:8],
        "probe": probe,
    }


def _secret_budget_scenario(novel) -> dict[str, Any]:
    """区分两件事：秘密关系是**被规则挡住**，还是只是被这一档预算挤掉了。

    把 `max_chars` 提到 `MAX_CONTEXT_CHARS`（50000）再跑同一条 pov 探针：
    如果它就进来了，那今天的"没泄漏"纯属偶然，K04 的范围判定才是挡住它的东西。
    """
    tight = _probe_one(novel, PROBES[0])
    loose = _probe_one(novel, {**PROBES[0], "name": "第40章续写·预算给足", "max_chars": 50_000})
    secret_ids = novel.observations.get("secret_ids", {})

    def _hit(record_id: str, probe: dict[str, Any]) -> bool:
        return bool(record_id) and f"relationship:{record_id}" in probe["selected_ids"]

    return {
        "tight_selected": tight["selected"],
        "loose_selected": loose["selected"],
        "status_filtered_secret": secret_ids.get("status_filtered"),
        "visibility_only_secret": secret_ids.get("visibility_only"),
        # 归因分两列：状态被筛是一回事，可见性从不参与选择是另一回事，不能混着报
        "status_filtered_in_tight": _hit(secret_ids.get("status_filtered", ""), tight),
        "status_filtered_in_loose": _hit(secret_ids.get("status_filtered", ""), loose),
        "visibility_only_in_tight": _hit(secret_ids.get("visibility_only", ""), tight),
        "visibility_only_in_loose": _hit(secret_ids.get("visibility_only", ""), loose),
        "forbidden_ids_in_loose": loose["forbidden_ids_selected"],
        "loose_probe": loose,
    }


def _scope_difference(novel) -> dict[str, Any]:
    """同一任务在 `scope=pov` 与 `scope=author` 下到底差在哪：今天差的是哪些格，写清楚。"""
    pov_probe = _probe_one(novel, PROBES[0])
    author_probe = _probe_one(
        novel,
        {**PROBES[0], "name": "第40章续写·作者视图", "scope": "author"},
    )
    only_author = sorted(set(author_probe["selected_ids"]) - set(pov_probe["selected_ids"]))
    only_pov = sorted(set(pov_probe["selected_ids"]) - set(author_probe["selected_ids"]))
    return {
        "pov_selected": pov_probe["selected"],
        "author_selected": author_probe["selected"],
        "only_in_author": only_author[:20],
        "only_in_author_count": len(only_author),
        "only_in_pov": only_pov[:20],
        "only_in_pov_count": len(only_pov),
        "secret_selected_under_pov": any(
            source_id in pov_probe["selected_ids"] for source_id in novel.forbidden_source_ids
        ),
    }


def _scale_probe(root: Path, records: int) -> dict[str, Any]:
    """缩放档：只量建立耗时与一次续写包的耗时/形状，§7 明说这不充当业务性能结论。"""
    started = time.perf_counter()
    novel = build_fixture(root, records=records)
    build_ms = round((time.perf_counter() - started) * 1000, 1)
    probe = _probe_one(
        novel,
        {
            "name": f"续写·{records}条记录",
            "scene": "chapter_generation",
            "chapter_index": CONTINUATION_CHAPTER_INDEX,
            "query": "续写",
            "scope": "pov",
            "max_chars": 12_000,
            "required_groups": ["第40章续写"],
        },
    )
    return {
        "records_requested": records,
        "shape": novel.shape(),
        "fixture_build_ms": build_ms,
        "probe": probe,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scales", default="100,500,1000,10000", help="缩放档记录数，逗号分隔")
    parser.add_argument("--keep", action="store_true", help="保留临时 vault（默认删除）")
    parser.add_argument("--out", default=str(REPORT_PATH), help="报告落盘路径")
    args = parser.parse_args(argv)

    scales = [int(item) for item in str(args.scales).split(",") if item.strip()]

    # 隔离自检的前置：作者真实 vault 的字节指纹
    repo_db_before = _sha256(REPO_VAULT_DB)

    work_root = Path(tempfile.mkdtemp(prefix="storyide-k01-baseline-"))
    report: dict[str, Any] = {
        "work_root": str(work_root),
        "isolation": {
            "no_http_server_started": True,
            "repo_vault_db_sha256_before": repo_db_before,
            "temp_roots": [],
        },
        "probes": [],
        "scales": [],
        "scenarios": {},
    }
    failures: list[str] = []
    try:
        main_root = work_root / "main"
        main_root.mkdir(parents=True, exist_ok=True)
        novel = build_fixture(main_root, records=500)

        # 数据路径核对：两个项目的库文件都必须在临时目录里，且互不相同
        for store, project_id in ((novel.main, MAIN_PROJECT_ID), (novel.rival, RIVAL_PROJECT_ID)):
            db_path = store.db_path
            if not _path_is_within(db_path, work_root):
                failures.append(f"{project_id} 的数据库不在临时根里：{db_path}")
            report["isolation"][f"{project_id}_db"] = str(db_path)
        report["isolation"]["temp_roots"].append(str(main_root))

        for probe in PROBES:
            report["probes"].append(_probe_one(novel, probe))

        # 两格 §7 场景要**在基础探针之后**跑：记忆条目一旦落盘，前面那四格就不再是"今天的默认形状"。
        report["scenarios"] = {
            "scope_difference": _scope_difference(novel),
            "secret_budget": _secret_budget_scenario(novel),
            "memory_duplicate": _memory_duplicate_scenario(novel),
        }

        for records in scales:
            if records == 500:
                # 主夹具已经建过，直接复用同一份形状，不重复付一次 500 条的建立成本
                shape = novel.shape()
                report["scales"].append(
                    {
                        "records_requested": records,
                        "shape": shape,
                        "fixture_build_ms": None,
                        "probe": report["probes"][0],
                        "reused_main_fixture": True,
                    }
                )
                continue
            scale_root = work_root / f"scale-{records}"
            scale_root.mkdir(parents=True, exist_ok=True)
            report["scales"].append(_scale_probe(scale_root, records))
            report["isolation"]["temp_roots"].append(str(scale_root))
    finally:
        repo_db_after = _sha256(REPO_VAULT_DB)
        report["isolation"]["repo_vault_db_sha256_after"] = repo_db_after
        if repo_db_before != repo_db_after:
            failures.append("作者真实 vault 的字节在本次采集里变了 —— 采集环境不隔离，读数作废")
        if not args.keep:
            shutil.rmtree(work_root, ignore_errors=True)
        else:
            report["isolation"]["kept"] = True

    report["isolation_failures"] = failures
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for probe in report["probes"]:
        print(
            f"[baseline] {probe['probe']}: {probe['elapsed_ms']}ms "
            f"candidates={probe['candidates']} selected={probe['selected']} omitted={probe['omitted']} "
            f"used={probe['used_chars']}/{probe['max_chars']} "
            f"dupFingerprint={probe['duplicate_text_groups']} dupNotePath={probe['duplicate_note_paths']} "
            f"memoryCandidates={probe['memory_candidate_sources']} memorySelected={probe['selected_memory_sources']} "
            f"tokenOccurrences={probe['constraint_token_occurrences']} "
            f"missing_required={json.dumps(probe['missing_required'], ensure_ascii=False)} "
            f"forbidden_ids={probe['forbidden_ids_selected']} forbidden_tokens={probe['forbidden_tokens_in_model_input']} "
            f"constraint={probe['constraint_token_in_package']} plan={probe['plan_text_in_package']} "
            f"budget_exceeded={probe['budget_exceeded']}"
        )
    scope = report["scenarios"].get("scope_difference") or {}
    if scope:
        print(
            f"[scenario] scope 差集: pov 选 {scope.get('pov_selected')} 条 / 作者视图选 {scope.get('author_selected')} 条；"
            f"只在作者视图出现的 {scope.get('only_in_author_count')} 条，"
            f"只在 pov 出现的 {scope.get('only_in_pov_count')} 条，"
            f"秘密关系在 pov 下入选={scope.get('secret_selected_under_pov')}"
        )
    secret = report["scenarios"].get("secret_budget") or {}
    if secret:
        print(
            f"[scenario] 秘密关系归因（pov 视图）: 状态受限那条 status=secret 入选 "
            f"{secret.get('status_filtered_in_tight')}/{secret.get('status_filtered_in_loose')}（紧/松预算）；"
            f"只限可见性那条 pov-limited+active 入选 "
            f"{secret.get('visibility_only_in_tight')}/{secret.get('visibility_only_in_loose')}。"
            f"后者为 True 就意味着 visibility 从不参与选择，靠预算才没进包"
        )
    memory = report["scenarios"].get("memory_duplicate") or {}
    if memory:
        probed = memory["probe"]
        print(
            f"[scenario] 同一章正文再落一条长期记忆后：选中记忆源 {probed['selected_memory_sources']} 条，"
            f"章末约束在实际发送内容里出现 {probed['constraint_token_occurrences']} 次，"
            f"指纹重复组 {probed['duplicate_text_groups']} 个，计划文本进了包={probed['plan_text_in_package']}"
        )
    for scale in report["scales"]:
        print(
            f"[scale] {scale['records_requested']} 条: build={scale['fixture_build_ms']}ms "
            f"probe={scale['probe']['elapsed_ms']}ms shape={json.dumps(scale['shape'], ensure_ascii=False)}"
        )

    if failures:
        print(f"BASELINE INVALID: {'; '.join(failures)}")
        return 2
    print(
        "BASELINE OK: "
        f"{len(report['probes'])} 类任务、{len(report['scales'])} 档缩放，"
        f"报告在 {out_path.relative_to(REPO).as_posix()}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
