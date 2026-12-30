"""`scripts/docs_anchor_check.py` 自己：它拿哪一棵树当基准，决定了它报的是真漂移还是假漂移。

0.6.0 的验收记录里有三类 `path:line`，用同一把尺子量就会互相诬陷：
* 讲**当前**代码的（`runner.py:238`）—— 对着工作树量，行号漂了就是缺陷；
* 讲**上游整包**的（`src/harness/session/types.ts:473`）—— 本地只 vendored 了 11 个文件，
  拿同名本地文件量会报「越界」，而那行在上游 commit 上正指着那个符号；
* 讲**某个历史时刻**的（P01 那份宿主审计写的是 0.6.0 之前的宿主）—— 对着工作树量，
  每个行号都「漂」，可文档本身没错，错的是拿今天的尺子量昨天的形状。
所以基准必须由文档自己声明，脚本按声明的那棵树量；判不了的要显式一档，不能算通过。
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("docs_anchor_check", REPO / "scripts/docs_anchor_check.py")
CHECKER = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules["docs_anchor_check"] = CHECKER
SPEC.loader.exec_module(CHECKER)

_PI_ENV = os.environ.get("YANXU_PI_REPO", "")
PI_REPO = Path(_PI_ENV) if _PI_ENV else None
HAS_PI = PI_REPO is not None and PI_REPO.is_dir()
if HAS_PI:
    CHECKER.UPSTREAM_CANDIDATES = [PI_REPO]
# `update_model_settings` 在 640cfb4 的第 1500 行；工作树位置由当前定义动态读取，避免测试自身随实现漂移。
AS_OF = "640cfb4"


def _worktree_settings_line(symbol: str) -> int:
    # 2026-10-02：这两个符号随 ai.py 拆分搬进了 model_settings.py。尺子面向的是
    # 「带目录的本地 .py + 当前定义行」，换模块不影响被测的解析形状。
    pattern = CHECKER._definition_pattern(symbol)
    lines = (REPO / "backend/model_settings.py").read_text(encoding="utf-8").splitlines()
    hits = [index + 1 for index, line in enumerate(lines) if pattern.search(line)]
    assert len(hits) == 1, (symbol, hits)
    return hits[0]


def _worktree_frontend_line(relative: str, symbol: str) -> int:
    """本地前端文件的当前定义行。

    以前这一格里写的是死行号，实现一改就整条用例假红（`emptyProjection` 从 145 挪到 192 时就是
    这么红的，而且一红就进"既有失败"，没人再看它到底想证什么）。要证的是「这个路径解析到本工程
    而不是上游」，那就别把行号钉死。
    """

    pattern = CHECKER._definition_pattern(symbol)
    lines = (REPO / relative).read_text(encoding="utf-8").splitlines()
    hits = [index + 1 for index, line in enumerate(lines) if pattern.search(line)]
    assert len(hits) == 1, (symbol, hits)
    return hits[0]


UPDATE_MODEL_LINE = _worktree_settings_line("update_model_settings")
RESOLVE_AGENT_LINE = _worktree_settings_line("resolve_agent_endpoint")
EMPTY_PROJECTION_LINE = _worktree_frontend_line("frontend/src/domain/agentStream.ts", "emptyProjection")


def _scan(tmp_path: Path, body: str):
    doc = tmp_path / "a-doc.md"
    doc.write_text(body, encoding="utf-8")
    return CHECKER.scan(doc)


def test_worktree_is_the_default_basis(tmp_path):
    rows = _scan(tmp_path, f"守卫在 `backend/model_settings.py:{UPDATE_MODEL_LINE}-{UPDATE_MODEL_LINE}` 的 `update_model_settings`。\n")
    assert [status for status, _note, _lineno, _ctx in rows] == ["OK"]


def test_a_moved_definition_is_drift_against_the_worktree(tmp_path):
    rows = _scan(tmp_path, "守卫在 `backend/model_settings.py:1200-1200` 的 `update_model_settings`。\n")
    status = rows[0][0]
    assert status == "行号已漂移", f"没声明基准却量到旧行号，必须是漂移，实得 {status}"
    assert str(UPDATE_MODEL_LINE) in rows[0][1], "最有用的输出是「实际在第 N 行」"


def test_a_declared_historical_basis_is_measured_against_that_commit(tmp_path):
    body = (f"> 锚点基准：`{AS_OF}`（0.6.0 之前的宿主形状）\n\n"
            "守卫在 `backend/ai.py:1500-1500` 的 `update_model_settings`。\n")
    status, note = _scan(tmp_path, body)[0][:2]
    assert status == "OK", f"声明了基准就该按那一棵树量，实得 {status} / {note}"
    assert AS_OF in note, "通过时要说清是按哪个 commit 量出来的"


def test_a_declared_basis_is_not_a_passport(tmp_path):
    body = (f"> 锚点基准：`{AS_OF}`\n\n"
            f"守卫在 `backend/ai.py:{UPDATE_MODEL_LINE}-{UPDATE_MODEL_LINE}` 的 `update_model_settings`。\n")
    status, note = _scan(tmp_path, body)[0][:2]
    assert status in {"行号已漂移", "越界"}, f"工作树的行号放到旧树里同样不能算通过，实得 {status} / {note}"


def test_upstream_cites_are_not_judged_against_a_same_named_local_file(tmp_path):
    """`src/harness/session/types.ts:473` 在 commit 上就是 `SessionMetadata`；
    本地 vendored 的同名文件只有 463 行 —— 拿它量会报一条根本不存在的「越界」。"""
    if not HAS_PI:
        import pytest
        pytest.skip("上游参考树不在（YANXU_PI_REPO）：这一格是环境阻塞，不用别的树顶测")
    body = ("| `SessionMetadata` | type | `src/harness/session/types.ts:473` | 不适用 |\n")
    status, note = _scan(tmp_path, body)[0][:2]
    assert status == "OK", f"上游整包里的这一行明明对，实得 {status} / {note}"
    assert "c7cdb46" in note


def test_a_wrong_upstream_line_is_still_drift(tmp_path):
    if not HAS_PI:
        import pytest
        pytest.skip("上游参考树不在：环境阻塞，不拿别的树顶测")
    body = "| `SessionMetadata` | type | `src/harness/session/types.ts:12` | 不适用 |\n"
    status, note = _scan(tmp_path, body)[0][:2]
    assert status == "行号已漂移", f"上游那一行是别的符号，必须报漂移，实得 {status}"
    assert "473" in note


def test_missing_upstream_tree_is_an_explicit_state_not_a_pass(tmp_path, monkeypatch):
    """上游树不在（CI、别人的机器）时不能算 OK，也不能算缺陷 —— 单独一档，数字里看得见。"""
    monkeypatch.setattr(CHECKER, "UPSTREAM_CANDIDATES", [tmp_path / "no-such-tree"])
    status, note = _scan(tmp_path, "| x | type | `src/harness/session/types.ts:473` | 不适用 |\n")[0][:2]
    assert status == "上游不可核对", f"实得 {status} / {note}"
    assert status not in {"OK", "越界", "行号已漂移", "文件不存在"}


def test_an_identifier_is_attributed_to_the_anchor_it_describes_not_to_every_anchor_on_the_line(tmp_path):
    """一行里两个锚点时，别把后一个锚点的符号算到前一个头上。

    矩阵与审计的表格行就是这个形状：一个物理行里有 `file.py:20`、`file.py:734` 两个位置，
    行尾还有 `retries`/`tool_timeout` 这种「上游没有这个名字」的说明词。整行取标识符会让
    `:20` 因为「retries 的定义在 :741」被判成漂移 —— 而它压根没声称 retries 在第 20 行。
    """
    body = (f"| `backend/model_settings.py:{UPDATE_MODEL_LINE}` | `update_model_settings` | `backend/model_settings.py:{RESOLVE_AGENT_LINE}` | `resolve_agent_endpoint` |\n"
            "顺带一提 `register_provider` 与 `update_model_settings` 同处一个模块，但这一行没有位置声明。\n")
    rows = _scan(tmp_path, body)
    verdicts = {note.split(" ← ")[0]: status for status, note, _ln, _ctx in rows}
    assert rows and all(status == "OK" for status, _n, _l, _c in rows), verdicts


def test_a_bare_package_json_cite_is_the_upstream_package_not_our_frontend_one(tmp_path):
    """这批文档里写裸 `package.json:6` 讲的是上游包的清单；本地唯一对得上的同名文件是
    `frontend/package.json` —— 拿它量会报出一条「越界」，而那行在上游包清单里就是 `main`。"""
    if not HAS_PI:
        import pytest
        pytest.skip("上游参考树不在：环境阻塞，不拿别的树顶测")
    body = "| `main` | `./dist/index.js` | `package.json:6` |\n"
    status, note = _scan(tmp_path, body)[0][:2]
    assert status == "OK", f"实得 {status} / {note}"
    assert "dist/index.js" in note or "main" in note
    assert "frontend" not in note, "不能被折到本工程的前端清单上"


def test_a_per_cite_commit_prefix_overrides_the_worktree(tmp_path):
    """活文档（进度记录）里也得能写「这句话讲的是当时那棵树的第几行」，而且只对这**一格**生效。

    `agent_harness.py` 在 P10 被砍到 420 行，历史段落里 808 行的引用在工作树上必然「越界」，
    但那段事实本身没错 —— 前缀 `640cfb4:` 把它交给那一棵树量，同时不放过写错的历史行号。
    """
    ok = _scan(tmp_path, "> `agent_harness.py:149` 的 `build_execution_plan` 在 P07 移出小说策略。\n"
               .replace("agent_harness.py", "640cfb4:backend/agent_harness.py"))[0]
    assert ok[0] == "OK", ok
    assert "640cfb4" in ok[1]
    bad = _scan(tmp_path, "> 见 `640cfb4:backend/agent_harness.py:808-815` 的 `build_execution_plan`。\n")[0]
    assert bad[0] == "行号已漂移", bad
    assert "基准 640cfb4" in bad[1]


def test_a_document_cite_ignores_the_declared_code_basis(tmp_path):
    """文档引文档：`.md` 那一格讲的是另一篇**文档**在第几行，跟「本文讲的是哪棵代码树」无关。"""
    body = ("> 锚点基准：`640cfb4`\n\n"
            "契约文档自己：`docs/implementation/v0.4.0-agent-workspace-contracts.md:186` 引着 `main.py:3006`\n")
    rows = _scan(tmp_path, body)
    doc_row = next(row for row in rows if "contracts" in row[1])
    assert doc_row[0] != "文件不存在", doc_row
    assert "（工作树）" in doc_row[1], f"文档那一格必须按工作树量，实得 {doc_row[1]}"


def test_an_agent_prefixed_upstream_cite_is_folded_onto_the_pinned_commit(tmp_path):
    """上游在钉住的 commit 之后把 `packages/agent` 挪到了仓库根的 `agent/`：文档写
    `agent/tsconfig.build.json:2`，量的时候要折回 commit 里那份，而不是按本地目录找不到就算缺陷。"""
    if not HAS_PI:
        import pytest
        pytest.skip("上游参考树不在：环境阻塞，不拿别的树顶测")
    status, note = _scan(tmp_path, "| monorepo 根配置 | `agent/tsconfig.build.json:2` `extends` |\n")[0][:2]
    assert status in {"OK", "无从判断"}, f"{status} / {note}"
    assert CHECKER.UPSTREAM_COMMIT[:7] in note, note


def test_a_bare_document_name_resolves_inside_docs_implementation(tmp_path):
    """`contracts.md:186` 这种写法是「同一批文档里的那一篇」—— 裸文件名要在 `docs/implementation/`
    里折得出来，否则文档引文档那一格永远报「文件不存在」。"""
    body = "> 锚点基准：`640cfb4`\n\n契约文档自己：`v0.4.0-agent-workspace-contracts.md:186` 引着 `main.py:3006`\n"
    row = next(r for r in _scan(tmp_path, body) if "contracts" in r[1])
    assert row[0] != "文件不存在", row
    assert "docs/implementation" in row[1], row


def test_a_bare_upstream_config_name_falls_back_to_the_reference_tree(tmp_path):
    """裸写的 `tsconfig.build.json:2` 是上游仓库根的配置文件；本地当然没有，但那不等于「文件不存在」。"""
    if not HAS_PI:
        import pytest
        pytest.skip("上游参考树不在：环境阻塞，不拿别的树顶测")
    status, note = _scan(tmp_path, "`vitest.config.ts:4-7` 别名与 `tsconfig.build.json:2` extends 都缺失\n")[1][:2]
    assert status in {"OK", "无从判断"}, f"{status} / {note}"


def test_a_brace_shorthand_becomes_three_anchors_not_one_missing_file(tmp_path):
    """`compaction/{branch-summarization,compaction,utils}.ts:1` 是**三个**文件。
    展开成逐格而不是把整格判成「文件不存在」，也不是读不懂就放行。"""
    body = "| `contentText` | `compaction/{branch-summarization,compaction,utils}.ts:1` | 拼文本 |\n"
    rows = _scan(tmp_path, body)
    assert len(rows) == 3, [r[1] for r in rows]
    for status, note, _lineno, _ctx in rows:
        assert status != "文件不存在", note
        assert "compaction/" in note, note


def test_a_word_defined_everywhere_cannot_convict_a_line_number(tmp_path):
    """一个在文件里被定义过很多次的名字（`artifact_version` 在 `agent_service.py` 有 6 处），
    说「它的定义在第 N 行，所以你引的 M 是错的」这句话不成立 —— 只能不算证据，不能判漂移。"""
    body = "| `backend/agent_service.py:1-3` | `artifact_version` |\n"
    status, note = _scan(tmp_path, body)[0][:2]
    assert status != "行号已漂移", f"{status} / {note}"
    assert status in {"OK", "无从判断"}, note


def test_a_unique_symbol_still_convicts_a_wrong_line(tmp_path):
    """同一格换成一个全文件只定义一次的名字，判据必须照旧有牙 —— 上面那条不是放行阀。"""
    body = "| `backend/agent_tools.py:1-2` | `build_story_tool_registry` |\n"
    status, note = _scan(tmp_path, body)[0][:2]
    assert status == "行号已漂移", f"{status} / {note}"
    assert "的定义在 :" in note


def test_a_symbol_already_verified_by_one_cite_cannot_convict_another(tmp_path):
    """两遍归属那一格：`types.ts:185` 对得上 `convertToLlm`，就不能拿它去说同一行 `:333` 引错了。

    这条不是放水 —— 第二行故意让 `:333` 那一格**没有任何引用认领** `resolve_agent_endpoint`，
    它照样要红。去掉「先问谁验证了谁」这一步，第一条就会假红。
    """
    body = (f"| `backend/model_settings.py:{UPDATE_MODEL_LINE}` | `resolve_agent_endpoint` | 它其实在 `backend/model_settings.py:{RESOLVE_AGENT_LINE}` |\n"
            f"| `backend/model_settings.py:{UPDATE_MODEL_LINE}` | `register_provider` | 本行没有任何引用认领它 |\n")
    rows = _scan(tmp_path, body)
    verified_line = [r for r in rows if r[2] == 1]
    assert verified_line and all(status != "行号已漂移" for status, _n, _l, _c in verified_line), verified_line
    convicting_line = [r for r in rows if r[2] == 2]
    assert convicting_line and convicting_line[0][0] == "行号已漂移", convicting_line
    assert "register_provider" in convicting_line[0][1]


def test_a_local_vendored_path_is_checked_locally_before_the_reference_tree(tmp_path):
    """写全的本地路径（`docs/reference/pi-0.86.1/upstream/packages/agent/src/types.ts:55`）就是本地那份
    vendored 文件 —— 它曾被上游路由整个接管，变成「上游未 vendored」，等于我自己补的引用自己验不了。"""
    vendored = "docs/reference/pi-0.86.1/upstream/packages/agent/src/types.ts"
    body = f"| `QueueMode` | `{vendored}:55` |\n"
    status, note = _scan(tmp_path, body)[0][:2]
    assert status == "OK", f"{status} / {note}"
    assert "工作树" in note, note


def test_a_bare_local_frontend_file_is_not_routed_to_the_reference_tree(tmp_path):
    """`agentStream.ts` 是本工程 `frontend/src/domain/` 那个文件，不是上游的。"""
    body = f"见 `agentStream.ts:{EMPTY_PROJECTION_LINE}` 的 `emptyProjection`。\n"
    status, note = _scan(tmp_path, body)[0][:2]
    assert status == "OK", f"{status} / {note}"
    assert "frontend" in note and "上游" not in note, note


def test_a_package_relative_upstream_path_is_found_by_tree_search(tmp_path):
    """文档把上游路径写成包内相对（`session/types.ts:473`）时，要在钉住的 commit 里按后缀找。
    找得到就验，找到多处就明说「多处同名」，一处都没有才是「未 vendored」—— 不能一律放行。"""
    if not HAS_PI:
        import pytest
        pytest.skip("上游参考树不在：环境阻塞，不拿别的树顶测")
    status, note = _scan(tmp_path, "| `SessionMetadata` | `session/types.ts:473` | 不适用 |\n")[0][:2]
    assert status == "OK", f"{status} / {note}"
    assert "上游整包" in note, note
    ambiguous = _scan(tmp_path, "| `x` | `types.ts:1` | 说明 |\n")[0][:2]
    assert ambiguous[0] in {"OK", "无从判断", "上游多处同名"}, ambiguous


def test_only_one_candidate_verifying_is_a_real_check_not_a_guess(tmp_path):
    """`types.ts` 在钉住的 commit 里有 17 份同名文件；但某一行只有其中一份对得上时，
    这一格就是**验过的**，说明里要点名用的是哪一份。都对不上的那些不能被这样放过。"""
    if not HAS_PI:
        import pytest
        pytest.skip("上游参考树不在：环境阻塞，不拿别的树顶测")
    single = _scan(tmp_path, "| `StreamFn` | `types.ts:28` | 契约 |\n")[0]
    assert single[0] == "OK", single
    assert "唯一对得上的一份" in single[1] and "packages/agent/src/types.ts" in single[1], single[1]
    none_fit = _scan(tmp_path, "| `types.ts:1` | 这一行没有任何符号认领 |\n")[0]
    assert none_fit[0] == "上游多处同名", none_fit
    assert none_fit[1].count("types.ts") >= 2, none_fit


def test_the_neighbouring_anchor_still_gets_its_own_symbol_checked(tmp_path):
    """上一格不是「整行放行」：把不属于它的符号换成一个真的不在它附近的东西，仍然要红。"""
    body = (f"| `backend/model_settings.py:{UPDATE_MODEL_LINE}` | `register_provider` | `backend/model_settings.py:{RESOLVE_AGENT_LINE}` | `resolve_agent_endpoint` |\n")
    rows = _scan(tmp_path, body)
    statuses = [(status, note) for status, note, _ln, _ctx in rows]
    assert statuses[0][0] == "行号已漂移", statuses
    assert "register_provider" in statuses[0][1]
    assert statuses[1][0] == "OK", statuses


def test_an_import_site_is_verified_as_a_registration_not_a_definition(tmp_path):
    """移植清单大量一格指的是「这个名字在这份文件里从哪行进来的」，不是定义。

    `Button` 在 `Timeline.tsx` 里没有定义，只有一条 import —— 以前这种格永远落
    「无从判断」（判据只认定义），而清单里 909 格量的正是这类导入/导出位。现在它算验过，
    但 note 必须说清验的是注册位，不能冒充「定义已核对」。

    靶子的行号**从盘上算**，不硬写：上面加过几行 import 就会把硬写的 5 顶成 stale，
    2026-09-26 那条基线红就是这么来的（`Button` 现在在第 9 行），而顶红的是尺子的自测，
    不是被量的那判据。
    """
    source = (REPO / "frontend/src/features/agent/Timeline.tsx").read_text(encoding="utf-8").splitlines()
    line = next(index + 1 for index, row in enumerate(source) if "import { Button }" in row)
    rows = _scan(tmp_path, f"`Button` 从 `frontend/src/features/agent/Timeline.tsx:{line}` 进来。\n")
    status, note = rows[0][:2]
    assert status == "OK", f"导入位应当算验过，实得 {status} / {note}"
    assert "注册" in note, f"通过时要说清验的是导入/导出位：{note}"


def test_an_import_site_is_positive_evidence_only(tmp_path):
    """注册位能证明「这一格指对了」，但不能反过来定罪 —— 一条 import 里挂着几十个名字。

    把注册位当反面证据时，本轮实测造出 108 条假红（`provider-capabilities` 里 `deepseek`
    被拿去判 `KnownProvider` 那一格；`agent.ts:191` 讲的是 `setDefaultStreamFn`，被
    同行的 `getDefaultStreamFn` 诬陷）。所以指错行的导入位仍然只是「无从判断」。
    """
    rows = _scan(tmp_path, "`Button` 在 `frontend/src/features/agent/Timeline.tsx:4`。\n")
    status, note = rows[0][:2]
    assert status == "无从判断", f"导入位不许当反面证据，实得 {status} / {note}"


def test_a_name_neither_defined_nor_registered_stays_unknowable(tmp_path):
    """放宽到注册位不等于整行放行：既没定义也没导入的名字仍然只能说「无从判断」。"""
    rows = _scan(tmp_path, "`zzzNotANameAnywhere` 在 `frontend/src/features/agent/Timeline.tsx:5`。\n")
    assert rows[0][0] == "无从判断", rows[0]


def test_a_multi_line_export_block_registers_each_name_on_its_own_line(tmp_path):
    """上游 `index.ts` 是 `export type {` + 一行一个名字：验的时候按自己那一行走。

    整块放行等于「这个名字在这个文件里被导出过」，那既不证明行号也没意义；
    所以正面证据要求**名字就在被引那一行**（块内第几行都算，但必须命中）。
    """
    if not HAS_PI:
        import pytest
        pytest.skip("上游整包不在本机：这一格量的是 commit 里的 barrel 形状")
    cite = "packages/agent/src/index.ts"
    ok = _scan(tmp_path, f"`AttributeValue`（`{cite}:3`）\n")[0]
    off = _scan(tmp_path, f"`AttributeValue`（`{cite}:4`）\n")[0]
    assert ok[0] == "OK", ok
    assert "注册" in ok[1], ok
    assert off[0] == "无从判断", off

def test_a_name_only_used_in_the_file_still_verifies_the_line_it_sits_on(tmp_path):
    """「这一行确实写着这个名字」是一等证据，比「整档无从判断」强得多。

    `resolve_agent_endpoint` 在 `backend/agent_service.py` 里既不是定义也不落在注册位
    （它是从 `backend/ai.py` import 进来的，而且写在跨行 import 的中间一行，`_registration_sites`
    那种按行找 `import` 起始的形状认不出它）。这类引用以前整档落「无从判断」，实测 691 格里
    很大一块就是这个形状：调用行、上游的语句行、旧树里的使用行。尺子明明还能问一句
    「你说的那一行写着这个名字吗」—— 问了就是可核，不问了就是「我看不出对错」。
    """
    # 靶子行从盘上算，不硬写：同文件 `Timeline.tsx` 那条自测就是硬写行号被顶烂的先例
    source = (REPO / "backend/agent_service.py").read_text(encoding="utf-8").splitlines()
    hit = next(
        index
        for index, row in enumerate(source, start=1)
        if "resolve_agent_endpoint(" in row and "import" not in row
    )
    miss = hit + 1
    assert "resolve_agent_endpoint" not in source[miss - 1], (
        "这一格的牙口靠『紧邻的下一行不含这个名字』；那一行变了就要换靶子，不许放宽成整文件"
    )
    ok = _scan(tmp_path, f"`backend/agent_service.py:{hit}-{hit}` 在这里调用 `resolve_agent_endpoint`。\n")[0]
    assert ok[0] == "OK", ok
    assert "行内含名" in ok[1], ok


def test_a_used_name_elsewhere_in_the_file_is_not_evidence_for_this_line(tmp_path):
    """这一档的牙口全在「就在被引那一行/区间内」：放宽成「这名字在文件里出现过」就等于没判。

    同名调用在 1515，这里引的是 1516 —— 那一行没有这个名字，必须仍然落「无从判断」。
    变异 MX63 就是把这一格的范围改成整文件，这条用例是它唯一的死法。
    """
    source = (REPO / "backend/agent_service.py").read_text(encoding="utf-8").splitlines()
    hit = next(
        index
        for index, row in enumerate(source, start=1)
        if "resolve_agent_endpoint(" in row and "import" not in row
    )
    off = _scan(tmp_path, f"`backend/agent_service.py:{hit + 1}-{hit + 1}` 在这里调用 `resolve_agent_endpoint`。\n")[0]
    assert off[0] == "无从判断", off

def test_a_comma_continuation_is_measured_as_its_own_cell(tmp_path):
    """两个逗号分隔的引用要独立验证，不得只检查第一格。

    `TRAILING_RE` 以前只认斜杠续写（`main.py:3006/3018`），逗号后面那个行号从来没被量过 ——
    本轮实测语料里有 46 处这种形状（host-audit 12、port-matrix 23、reference-lock 11）。
    这不是假绿而是漏量：一条引用只验了一半。现在续写各自过同一套判定，第二格写错就得单独红。
    """
    both = _scan(tmp_path, f"`update_model_settings` 在 `backend/model_settings.py:{UPDATE_MODEL_LINE},{RESOLVE_AGENT_LINE}` 与 `resolve_agent_endpoint` 同一模块\n")
    assert len(both) == 2, f"逗号后面那一格没被认成引用：{both}"
    assert [status for status, *_rest in both] == ["OK", "OK"], both
    wrong = _scan(tmp_path, f"`update_model_settings` 在 `backend/model_settings.py:{UPDATE_MODEL_LINE},1` 与 `resolve_agent_endpoint` 同一模块\n")
    assert len(wrong) == 2, wrong
    assert wrong[0][0] == "OK", wrong[0]
    assert wrong[1][0] == "行号已漂移", f"第二格写错了必须单独红，实得 {wrong[1]}"
    assert str(RESOLVE_AGENT_LINE) in wrong[1][1], wrong[1][1]


def test_a_comma_followed_by_prose_is_not_read_as_a_second_cell(tmp_path):
    """放宽续写不能把普通文字吃成行号：「共 6 处」「3 个文件」都不是第二个行号。"""
    rows = _scan(tmp_path, f"`update_model_settings` 在 `backend/model_settings.py:{UPDATE_MODEL_LINE}`，共 6 处提到它，3 个文件参与。\n")
    assert len(rows) == 1, rows
    assert rows[0][0] == "OK", rows[0]


def test_a_three_way_continuation_is_three_cells_not_one(tmp_path):
    """`main.py:3006/3018/3143`、`x.py:478,500，523` 这种**连写链**在审计文档里就有。

    续写只走一步（`while` 写成 `if`）或者只认半角逗号，后面那些行号就又隐身了 ——
    这一格钉的是「链」与「两种逗号」，不是第一格。MX80 / MX81 各拆一半。
    """
    rows = _scan(tmp_path, "端点 `backend/model_settings.py:1200,1150，60` 三个位置。\n")
    assert len(rows) == 3, [r[1] for r in rows]
    assert [note.split("-")[0].split(":")[-1] for _s, note, _l, _c in rows] == ["1200", "1150", "60"], rows


_CN = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_to_int(text: str) -> int:
    if "十" in text:
        tens, ones = text.split("十", 1)
        return (_CN.get(tens, 1) * 10) + (_CN.get(ones, 0) if ones else 0)
    return _CN[text]


def test_rebuild_progress_has_no_missing_round_bullet(tmp_path):
    """每跑一轮就该多一条 `- **第N次重跑：…`。这条只看编号，不看内容。

    为什么要有它：我**三次**拿「上一条目的开头」当 Edit 锚点插入新条目，把那条的标题吃掉
    （正文留在原地变成孤儿行，条目数悄悄少一）。本轮（第四十九次）第一次跑这个解析就发现
    第四十七条的标题被第四十八次那次插入吃了 —— 门里没有任何东西会为此变红，
    除非有人来数编号。断言选「min..max 每个号恰好出现一次」而不是「严格递减」，
    因为这份文档前半段是升序、后半段是倒序，两种排法都不是缺陷。

    独立审计（§57 第 9 条）指出连续区间**看不见丢头丢尾**：新一条插在顶上被吃掉时，
    max 跟着降一格，区间照样连续。所以再加两格端点核对：最新的轮号必须与滚动门禁行里
    那句「下面这些数全部是第N次重跑实测的数」相等，而两条链的头（4）与尾（max）必须各就其位。
    """
    body = (REPO / "docs/implementation/rebuild-progress.md").read_text(encoding="utf-8")
    nums = [_cn_to_int(t) for t in re.findall(r"^- \*\*第([一二三四五六七八九十]+)次重跑", body, re.M)]
    assert len(nums) >= 40, f"编号解析出来的条目太少，先怀疑正则：{len(nums)}"
    missing = sorted(set(range(min(nums), max(nums) + 1)) - set(nums))
    assert not missing, f"缺了 {len(missing)} 轮条目的标题（多半是被插入时吃掉的）：{missing}"
    dupes = sorted({n for n in nums if nums.count(n) > 1})
    assert not dupes, f"同一轮出现两条标题：{dupes}"
    assert min(nums) == 4 and nums[0] == 4, (
        f"最早那条（第四次）不在列表头上：min={min(nums)}，头={nums[0]} —— 连续区间看不见丢头")
    # 允许「下面这些数」与「第N次重跑实测的数」之间插一句限定（第五十四次要说清哪几串是本轮重测的），
    # 但「次重跑实测的数」这个契约词组本身不许消失 —— 消失了这条守卫必须红，而不是失明。
    gate = re.search(r"^- 门禁（\*\*下面这些数.*?是第([一二三四五六七八九十]+)次重跑实测的数", body, re.M)
    assert gate, "找不到滚动门禁行那句「第N次重跑实测的数」—— 门禁行改了名，这条守卫就该红而不是失明"
    newest = _cn_to_int(gate.group(1))
    assert max(nums) == newest, (
        f"门禁行说这些数是第 {newest} 次量的，条目列表里最新却是第 {max(nums)} 次 —— "
        "要么新条目的标题被插入吃掉了，要么门禁行没跟着滚")


def test_an_exported_ts_class_counts_as_a_definition(tmp_path):
    """`export class Agent {` 是 TypeScript 里的定义 —— 以前 `_definition_pattern` 的 class 那一臂
    锚在行首（Python 形状），所以 `packages/agent/src/agent.ts#Agent` 被报成「符号不存在」，
    而本地 vendored 的那份第 188 行明明白白写着它。§57 之后由 #58 补。

    断言必须落在**档位**上而不是行号上：`export class Agent {` 同时长得像一条 `export` 语句，
    所以拆掉定义那一臂后名字还会从「注册位」兜回来、行号照旧是 188 —— MX87 头两次就这么活下来的。
    「这一格指的是定义」和「这一格指的是导入位」是两种不同的证据，只有档位断言分得出。"""
    status, note = _scan(tmp_path, "装配层叫 `packages/agent/src/agent.ts#Agent`。\n")[0][:2]
    assert status == "OK", f"export class 应当算定义，实得 {status} / {note}"
    assert "188" in note, f"应印出上游那一行的行号：{note}"
    assert "(符号位)" in note, f"必须按定义归档，而不是被注册位兜过去冒充验过：{note}"
    # 同一件事在本地 vendored 副本上也要成立（移植清单大量引的是这份）
    local = _scan(tmp_path, "见 `docs/reference/pi-0.86.1/upstream/packages/agent/src/agent.ts#Agent`。\n")[0]
    assert local[0] == "OK", local
    assert "(符号位)" in local[1], local


def _needs_upstream_bytes(cited: str) -> None:
    """这一格要的是**上游整包**里的字节：整包没挂、仓库内 vendored 样本也顶不上时，记环境阻塞。

    判据直接问尺子本人（`_tree_for`），不在测试里再写一遍「哪些路径算上游」—— 两份规则一定漂移。
    这一格也不算缺陷：记录是对的，是这台机器读不到那些字节（与 `test_the_whole_corpus_is_clean_even_
    without_the_upstream_tree` 同一口径）。
    """
    if CHECKER._tree_for(cited, 1, None, [], None, None, "")[0] is None:
        import pytest
        pytest.skip(f"上游整包不在（{PI_REPO}）且未 vendored：{cited} 这一格按环境没法判，不拿别的树顶测")


def test_a_barrel_reexport_is_a_registration_not_a_definition(tmp_path):
    """`packages/agent/src/index.ts` 的 `export type { AttributeValue, … }` 块里，名字不是被定义的，
    是被再导出的 —— 移植清单 909 格量的正是这种「从哪行进来的」。行号引用有「注册位」这一档
    （MX40/MX41 守着），符号引用以前只看定义，于是 `index.ts#AttributeValue` 报「符号不存在」。"""
    _needs_upstream_bytes("packages/agent/src/index.ts")
    status, note = _scan(tmp_path, "`AttributeValue` 从 `packages/agent/src/index.ts#AttributeValue` 进来。\n")[0][:2]
    assert status == "OK", f"再导出位应当算验过，实得 {status} / {note}"
    assert "注册" in note, f"要说清算的是注册位而不是定义：{note}"
    assert ":3" in note or "第 3 行" in note, note
    # 牙在这一半：同一份文件里根本查不到的名字仍然必须是缺陷
    absent = _scan(tmp_path, "见 `packages/agent/src/agent.ts#zzzNotExportedAnywhere`。\n")[0]
    assert absent[0] == "符号不存在", absent


def test_a_symbol_cite_against_the_upstream_package_is_measured_there(tmp_path):
    """符号引用对上游客包那条路以前**没有专用用例**（第五十次记录⑦里我自己欠下的那格）。

    `packages/agent/src/index.ts` 本地没有 vendored 副本，所以这一格只能在钉住的 commit 里量到。
    要钉的是两件事：通过时必须点名「按哪棵树量的」（否则「已核对上游」这句话没有主语），
    以及上游没有这个名字时必须是缺陷，而不是被某个本地同名文件兜过去。
    """
    if not HAS_PI:
        pytest.skip("上游整包不在本机：这一格量的就是那条上游客包路由，没有替代品")
    row = _scan(tmp_path, "`AttributeValue` 从 `packages/agent/src/index.ts#AttributeValue` 进来。\n")[0]
    assert row[0] == "OK", row
    assert CHECKER.UPSTREAM_COMMIT[:7] in row[1], f"通过时要印出用的是哪个 commit：{row[1]}"
    assert "(符号注册位)" in row[1], f"它在上游是被再导出的，档位不能说成定义：{row[1]}"
    absent = _scan(tmp_path, "见 `packages/agent/src/index.ts#zzzNotInThatFile`。\n")[0]
    assert absent[0] == "符号不存在", f"上游查不到就是缺陷，不许折回本地：{absent}"


def test_a_comment_mention_cannot_pass_for_a_call_site(tmp_path):
    """「调用处」那一档声称的是**代码形状**：注释里提一句这个名字不算在这里用了它。

    这一格是 §50 量到、当时被我写成「收紧与否交作者」的洞 —— 那是把自家量具的活当缺口停放。
    真例子：`packages/agent/src/proxy.ts` 第 34 行的块注释写着「with partial field stripped」，
    于是引 `:39` 的 `partial` 曾被这条顺带提及救成 OK(调用处)，而 `partial` 真正的定义在第 272 行。
    断言只钉「不许靠注释过」，不钉最终判成什么 —— 那一格今天判「行号已漂移」的原因是
    同一物理行上只有一个锚点、主语被归给了它，那是**写法**问题（已把那两句拆成两行），
    不是这一档的判据该负责的事。
    """
    if not HAS_PI:
        pytest.skip("上游整包不在本机：这条真例子活在那份 commit 里")
    row = _scan(tmp_path, "| `partial` 在 `packages/agent/src/proxy.ts:39` |\n")[0]
    assert "(调用处)" not in row[1], f"注释里的顺带提及不能当调用处证据：{row}"


def test_a_real_call_still_counts_as_a_call_site(tmp_path):
    """上一格不是把这一档关掉：`output = _final_text(new_messages)` 是代码行，照样算。

    `_final_text` 的定义与调用行随运行时实现变化；这里从工作树读取真实调用行，避免合并后
    因插入代码让测试只剩一条过期行号。
    OK(调用处)，否则「收紧」就成了「把这一档删掉」。
    主语要**裸写**：头一版我把整句 `` `output = _final_text(...)` `` 塞进反引号，
    尺子取不到标识符，这一格静静落进「无从判断」（§48 早就记过这条用法，我自己又踩了一次）。
    """
    runner_lines = (REPO / "backend/agent_runtime/runner.py").read_text(encoding="utf-8").splitlines()
    call_line = next(
        index for index, line in enumerate(runner_lines, start=1)
        if "output = _final_text(new_messages)" in line
    )
    row = _scan(
        tmp_path,
        f"| `_final_text` 的调用侧写在 `backend/agent_runtime/runner.py:{call_line}` |\n",
    )[0]
    assert row[0] == "OK", row
    assert "(调用处)" in row[1], row


def test_the_whole_corpus_is_clean_even_without_the_upstream_tree(tmp_path, monkeypatch):
    """CI 里没有 `<UPSTREAM>`。这道门要是因此报缺陷，它就是**第一天就红**的门。

    接进 `.github/workflows/quality.yml` 之前我先按「上游树不在」跑了一遍全语料，实测抓到
    15 格假缺陷：裸写的 `package.json:6` 被折到**仓库根那份 5 行的 npm workspaces 清单**上报
    「越界」，`agent/tsconfig.build.json:2`、裸写 `tsconfig.build.json:2` 报「文件不存在」——
    没有一条是记录写错。所以「上游形状的引用，在没有上游树的机器上落『不可核对』」
    必须是尺子自己的行为，而不是我在 CI 里加一句跳过：会自己跳过的门等于没有门。
    """
    monkeypatch.setattr(CHECKER, "UPSTREAM_CANDIDATES", [tmp_path / "no-such-upstream-tree"])
    assert not CHECKER._upstream_tree_present()
    allowed = {"OK", "无从判断", "上游未 vendored", "上游不可核对", "上游多处同名"}
    defects = []
    checked = 0
    for doc in CHECKER.DEFAULT_DOCS:
        for status, note, lineno, _ctx in CHECKER.scan(REPO / doc):
            checked += 1
            if status not in allowed:
                defects.append(f"{doc.split('/')[-1]}:{lineno} {status} {note[:70]}")
    assert checked > 2000, f"语料至少要扫到这么多格，否则这条断言是空的：{checked}"
    assert not defects, f"没有上游树的机器上不许报缺陷：{defects[:5]}"


def test_the_record_entry_itself_is_inside_the_scanned_corpus():
    """主档案 `docs/DEVELOPMENT.md` 必须在语料里 —— 它是规则 2 指定的唯一记录入口。

    量出来的原委：2026-09-26 把记录统一到这份主档案之后，`DEFAULT_DOCS` 里仍然只有旧的四份
    progress，所以 DEV-001…DEV-012 全部引用**一格没被扫过**（我数给它的 18 格里含一条我自己
    写错的行号引用，是那趟"显式把它当参数传进去"才抓到的）。
    入口不在尺子范围内，等于新写的每条引用都免检。
    """
    # 2026-12-30：0.6.4a3 的净室文档与实施进度追加在表尾，`docs/DEVELOPMENT.md` 不再一定是最后一项。
    assert "docs/DEVELOPMENT.md" in CHECKER.DEFAULT_DOCS
    assert CHECKER.DEFAULT_DOCS[2] == "docs/implementation/v0.6.0-p01-host-audit.md"


def test_a_bare_local_python_file_is_still_verified_without_the_upstream_tree(tmp_path, monkeypatch):
    """上一格不许变成「反正判不了就全都放行」：本地写全的 `.py` 引用在没有上游树时照样要验。

    「不可核对」那一档只该收**上游形状**的那一格。这条是它的边界：`backend/ai.py` 这种带目录的
    本地路径不在豁免范围里，行号漂了仍然要红。
    """
    monkeypatch.setattr(CHECKER, "UPSTREAM_CANDIDATES", [tmp_path / "no-such-upstream-tree"])
    ok = _scan(tmp_path, f"守卫在 `backend/model_settings.py:{UPDATE_MODEL_LINE}-{UPDATE_MODEL_LINE}` 的 `update_model_settings`。\n")[0]
    assert ok[0] == "OK", ok
    assert "（工作树）" in ok[1], ok
    bad = _scan(tmp_path, "守卫在 `backend/model_settings.py:1200-1200` 的 `update_model_settings`。\n")[0]
    assert bad[0] == "行号已漂移", bad
    # 名字说的是「裸写」，那就得有裸写的那一半：`agent_store.py` 只在本工程 `backend/` 里有一份，
    # 「不可核对」这一档不许把它一起吞掉。（这一半是 2026-09-24 补的：取树顺序改成「本地精确路径
    # 先于降级」之后，上面那两格在变异体里也照样绿 —— MX96 因此一度失去牙齿，裸写这一半才量得到。）
    store = (REPO / "backend" / "agent_store.py").read_text(encoding="utf-8").splitlines()
    defined = re.search(r"^def (\w{6,})", "\n".join(store), re.M)
    assert defined, "backend/agent_store.py 里至少要有一个可引的定义"
    line = next(i + 1 for i, row in enumerate(store) if f"def {defined.group(1)}(" in row)
    bare_ok = _scan(tmp_path, f"| `{defined.group(1)}` | `agent_store.py:{line}` | 裸写的那一格 |\n")[0]
    assert bare_ok[0] == "OK", f"裸写的本地 .py 被「不可核对」吞掉了：{bare_ok}"
    assert "（工作树）" in bare_ok[1], bare_ok


def test_the_cause_partition_covers_every_unverifiable_cell(tmp_path):
    """成因必须是**划分**：各桶之和等于「无从判断」的格数，且不许出现「成因与判据不一致」那一桶。

    这条不是给报告装饰的。我另写脚本分过两次桶，两次都因为没复用尺子的解析与归属而分错
    （四桶加总 614 ≠ 691），而分错的分类比不分更危险 —— 它会让下一次「按最大的桶开工」
    直接做在错的那一堆上。这里用真的语料跑，任何一格落不进桶都会红。
    """
    rows = CHECKER.scan(REPO / CHECKER.DEFAULT_DOCS[2], with_cause=True)
    unverified = [row for row in rows if row[0] == "无从判断"]
    assert unverified, "语料里至少要有一格不可核，否则这条断言是空的"
    causes = [row[4] for row in unverified]
    assert all(causes), "每一格「无从判断」都必须有成因"
    assert not any("成因与判据读的不是同一件事" in c for c in causes), causes[:3]
    assert len(set(causes)) >= 3, f"至少分出三类，实际 {set(causes)}"


def test_a_cite_whose_subject_was_taken_by_a_neighbour_is_labelled_as_such(tmp_path):
    """主语被同一行别一格认领走的，要说清是「这一格没有自己的主语」，不是「名字不存在」。

    `update_model_settings` 离它自己的当前定义锚点更近，所以它归那一格；后面那根
    `agent_service.py` 位置锚点什么主语都没有 —— 这一桶（实测 219 格）是**写法**问题，
    不是内容问题，改法是「一个物理行只留一个可定位锚点」。
    """
    source_lines = (REPO / "backend" / "agent_service.py").read_text(encoding="utf-8").splitlines()
    nonempty_line = next(index for index, line in enumerate(source_lines, start=1) if line.strip())
    doc = tmp_path / "two-anchors.md"
    doc.write_text(
        f"| `update_model_settings` 在 `backend/model_settings.py:{UPDATE_MODEL_LINE}` 也见 `backend/agent_service.py:{nonempty_line}` |\n",
        encoding="utf-8",
    )
    rows = [row for row in CHECKER.scan(doc, with_cause=True) if row[0] == "无从判断"]
    assert rows, "这一行至少要有一格不可核"
    assert any("主语" in row[4] for row in rows), [row[4] for row in rows]


# ── 符号引用 `path#symbol`：行号会烂，符号名不会 ────────────────────────────────────


def _live_lines(rel: str, symbol: str) -> list[int]:
    """按尺子自己那套定义模式在目标文件里现算行号。

    测试要断言的是「它印出来的就是**现在**的行号」，所以这个数不能由我手抄 —— 手抄的行号
    正是这轮要消灭的那个会烂的维度。
    """
    rx = CHECKER._definition_pattern(symbol)
    return [i + 1 for i, row in enumerate((REPO / rel).read_text(encoding="utf-8").splitlines()) if rx.search(row)]


def test_a_symbol_cite_prints_the_live_line_instead_of_a_rotted_one(tmp_path):
    """`scripts/p10_engine_contract_probe.py#compare`。

    连续三轮我都在重指同一类引用：那个文件每轮在头部加几十行，「compare 在第 1376 行」
    这句话就跟着往后滑，而每次重指改的都是**记录**。符号引用把这件事翻过来 —— 按定义模式
    现场解析，并把当前行号印出来供人核对。
    """
    rel = "scripts/p10_engine_contract_probe.py"
    status, note = _scan(tmp_path, f"差分的判定都写在 `{rel}#compare` 里。\n")[0][:2]
    assert status == "OK", f"{status} / {note}"
    assert str(_live_lines(rel, "compare")[0]) in note, f"要印出当前的行号：{note}"
    assert "符号" in note, f"要说清算的是符号引用而不是行号：{note}"


def test_a_symbol_cite_is_measured_against_the_tree_the_doc_declares(tmp_path):
    """同一句 `backend/ai.py#update_model_settings` 在两棵树上各自成立：工作树实时解析、
    `640cfb4` 为 1500。换的是**尺子**，不是通行证 —— 声明了基准就按那一棵树解析。"""
    worktree = _scan(tmp_path, "见 `backend/model_settings.py#update_model_settings`。\n")[0]
    assert worktree[0] == "OK", worktree
    assert str(_live_lines("backend/model_settings.py", "update_model_settings")[0]) in worktree[1], worktree[1]
    old = _scan(tmp_path, f"> 锚点基准：`{AS_OF}`\n\n见 `backend/ai.py#update_model_settings`。\n")[0]
    assert old[0] == "OK", old
    assert "1500" in old[1] and AS_OF in old[1], old[1]


def test_a_symbol_that_is_not_there_is_a_defect_not_an_unknowable(tmp_path):
    """符号引用没有「无从判断」这一档：查不到定义就是缺陷。

    退成「看不出来」等于这条引用白写 —— 门照样绿，而记录里指着一个不存在的东西。
    """
    row = _scan(tmp_path, "判定写在 `backend/ai.py#zzzNoSuchSymbolAnywhere`。\n")[0]
    assert row[0] == "符号不存在", row


def test_a_symbol_cite_to_a_missing_file_stays_a_missing_file(tmp_path):
    """取不到内容的终态与行号引用同一套：不许因为换了语法就把「文件不存在」说成「符号不存在」。"""
    row = _scan(tmp_path, "见 `backend/no_such_module_at_all.py#compare`。\n")[0]
    assert row[0] == "文件不存在", row


def test_a_multiply_defined_symbol_must_say_which_occurrence(tmp_path):
    """`artifact_version` 在 `agent_service.py` 里有 6 处定义形状。

    静默取第一处 = 让「符号引用」冒充「已核对」。所以多定义要红，并给出 `#symbol:2` 这条路；
    `:N` 点的是**第 N 处**而不是第 N 行 —— 行号正是这轮要消灭的东西。
    """
    rel = "backend/agent_service_artifacts.py"
    hits = _live_lines(rel, "artifact_version")
    assert len(hits) > 1, hits
    ambiguous = _scan(tmp_path, f"版本戳见 `{rel}#artifact_version`。\n")[0]
    assert ambiguous[0] == "符号多处定义", ambiguous
    assert f"{len(hits)} 处" in ambiguous[1], ambiguous[1]
    pinned = _scan(tmp_path, f"版本戳见 `{rel}#artifact_version:2`。\n")[0]
    assert pinned[0] == "OK", pinned
    assert str(hits[1]) in pinned[1] and str(hits[0]) not in pinned[1], pinned[1]


def test_an_url_line_anchor_and_a_doc_heading_are_not_read_as_symbol_cites(tmp_path):
    """参考锁定那份文档里真写着 `.../agent-loop.ts#L305`（GitHub 的行锚点），文档之间也常有
    `[链接](另一篇.md#小节)`。把它们当成代码符号来查，造出来的全是假红。"""
    url = ("https://github.com/earendil-works/pi/blob/"
           "c7cdb460aa8a0cebef3446c4166729b8a0d97ead/packages/agent/src/agent-loop.ts#L305")
    assert _scan(tmp_path, f"参考：<{url}>\n") == []
    assert _scan(tmp_path, "见 [契约](docs/implementation/rebuild-progress.md#gate)。\n") == []


def test_a_pytest_node_id_is_a_symbol_cite_too(tmp_path):
    """文档里已有的写法是 `tests/x.py::test_y`（pytest 节点名），不是 `#`。

    这一格把两种拼法接到同一套判定上。收益与代价都是量出来的：`::` 一进来，
    25 条以前**尺子根本看不见**的引用变成可核，其中 7 条一验就是错的 ——
    2 条路径少写 `backend/`、3 条指向已删文件的旧名、2 条指向全历史都不存在的用例名（§54）。
    """
    ok = _scan(tmp_path, "小说扩展的入口在 `backend/agent_runtime/runner.py::CoreHarness`。\n")[0]
    assert ok[0] == "OK", ok
    assert "符号位" in ok[1], ok
    dead = _scan(tmp_path, "入口在 `backend/no_such_module_at_all.py::CoreHarness`。\n")[0]
    assert dead[0] == "文件不存在", dead


def test_a_symbol_with_its_own_cite_cannot_convict_a_line_cite_on_the_same_line(tmp_path):
    """符号引用自带主语，所以它不能反过来给同一行那个写错的行号定罪。

    `update_model_settings` 物理上离 `:1500` 更近（按距离归属会归到那一格头上），但它真正的
    归属是同行那个 `#update_model_settings`。归属规则不改的话，这一格就是一条假红 ——
    与 MX34 那条「别格的符号不许定罪」同一个道理，只是这次主语来自另一种语法。
    """
    rows = _scan(tmp_path, f"| `backend/model_settings.py:{UPDATE_MODEL_LINE}` 讲的是 `update_model_settings`，"
                          "它现在在 `backend/model_settings.py#update_model_settings` |\n")
    assert len(rows) == 2, rows
    line_row, symbol_row = rows
    assert symbol_row[0] == "OK", symbol_row
    assert line_row[0] != "行号已漂移", f"符号引用有自己的主语，不许拿去判行号：{line_row}"


def test_a_cite_landing_on_a_contentless_line_gets_its_own_cause(tmp_path):
    """只有「行内含名」作证、而被引那一行是空行或只剩收尾符号时，不许判 OK。

    这条桶是第五十三次量出来的：690 格里确实有格落在空行/纯符号行（今天 2 格），
    但先前混在「名字在文件里、却不在被引那一行」那 131 格里，读起来像「写法问题」，
    而它其实是「行号指错了」—— 分成两桶才知道该先修哪一堆。

    **这条用例的名字曾经比它证明的东西大**：头一版叫「空行不许被文档侧证据判 OK」，
    我还照着加了 `_verdict` 里的守卫；MX102（管分支那一支）当场活着回来 —— 因为
    「行内含名」这一档要求名字出现在**被引区间之内**，结构上就到不了空行，那道守卫是死码。
    现在这条只钉成因那一桶（判据由 MX102 钉着），守卫与那条属性测试都删了。
    """
    lines = (REPO / "backend" / "model_settings.py").read_text(encoding="utf-8").splitlines()
    blank_no = next(i + 1 for i, ln in enumerate(lines[20:400], start=20) if not ln.strip())
    punct_no = next(i + 1 for i, ln in enumerate(lines)
                    if ln.strip() and re.fullmatch(r"[\s)\]}]*", ln))
    doc = tmp_path / "nothing-there.md"
    doc.write_text(
        "`storyide_token_absent_from_this_file` 在 `backend/model_settings.py:%d` 这一行\n\n"
        "同一格 `storyide_token_absent_from_this_file` 又写作 `backend/model_settings.py:%d`\n"
        % (blank_no, punct_no),
        encoding="utf-8")
    rows = [row for row in CHECKER.scan(doc, with_cause=True) if row[2] in {1, 3}]
    assert len(rows) == 2, rows
    assert all(row[0] == "无从判断" for row in rows), rows
    assert all("没有信息" in row[4] for row in rows), [row[4] for row in rows]


def test_a_wrong_number_on_a_blank_line_still_reads_as_drift(tmp_path):
    """上一条码在「空行」上的判据不许把「行号写错」降级成不可核 —— 漂移那一档必须优先。

    这条不是补装饰：我第一版就是把守卫放在 `_verdict` 开头，结果 §55 那条逗号续写的用例
    当场红了 —— 它第二格写错的行号恰好是个空行，本来报「行号已漂移」（缺陷、门红），
    被我降级成了「无从判断」（门绿）。一个会藏错行的判据比没有判据更坏。
    """
    lines = (REPO / "backend" / "model_settings.py").read_text(encoding="utf-8").splitlines()
    subject = re.search(r"^def (\w{6,})", "\n".join(lines), re.M).group(1)
    blank_no = next(i + 1 for i, ln in enumerate(lines[5:200], start=5) if not ln.strip())
    status = CHECKER.check_line([subject], [subject], "backend/model_settings.py", blank_no, None)
    assert status[0] == "行号已漂移", status
    assert subject in status[1], status




def test_the_cause_bucket_uses_the_same_tree_path_as_the_verdict():
    """成因那一桶必须走判据**同一条**取树路径，否则会把读得到的引用说成「取不到内容」。

    第五十四次量「目标取不到内容」那 38 格时撞出来的：`_cause_of` 用 `_source_lines`，
    它没有 `_tree_for` 那层「裸写的上游文件名按 `packages/…/src/…` 折回去」的规则；
    于是 `agent-loop.ts:767` 这种判据明明读到了 857 行的引用，成因却印成
    「未 vendored 的上游路径或路径写错」。这一桶里最大的一块（上游那几个 .ts）是**归因错**，
    不是引用错 —— 而 `_cause_of` 的 docstring 正写着「同一套 `_source_lines`」，那句就是自供。
    """
    wrong_bucket = "目标取不到内容（未 vendored 的上游路径或路径写错）"
    _needs_upstream_bytes("agent-loop.ts")
    lines_via_verdict = CHECKER._tree_for("agent-loop.ts", 767, None, [], None, None, ":767")[0]
    assert lines_via_verdict is not None and len(lines_via_verdict) > 500, "前提：判据这条路读得到"
    assert CHECKER._source_lines("agent-loop.ts", None, None) is None, "前提：成因那条路读不到（这就是分叉）"
    cause = CHECKER._cause_of("agent-loop.ts", None, None, 767, 767, ["createAgentLoop"], ["createAgentLoop"])
    assert cause != wrong_bucket, f"取树路径分叉没修：成因把读得到的引用判成 {cause!r}"


def test_a_baseline_commit_that_is_not_in_the_clone_is_not_reported_as_a_missing_file():
    """浅克隆里 `git show 640cfb4:…` 全都失败 —— 那不是「记录写错了」，是这棵树没法回答。

    评审 astra 第 2 条：CI 的默认 checkout 是 depth 1，锚点门在浅克隆里报了 221 处
    「文件不存在」并以退出码 1 失败。那种红会把人送去改**好端端的引用**。所以基准提交
    本身读不到时要有自己的状态名，而且不能算作「文档缺陷」那一类的红。
    """
    lines, status, note = CHECKER._tree_for("backend/agent_harness.py", 808, None, ["agent_harness"],
                                          None, "0000000000000000000000000000000000000000", ":808")
    assert lines is None
    assert status == "基准不可读", (status, note)
    assert "浅" in note or "fetch-depth" in note, note


def test_every_ci_job_that_runs_the_python_suite_fetches_full_history():
    """凡是跑 Python 套件的 job 都不许是浅克隆 —— 套件里的锚点尺子用例要读 `基准 <rev>:<path>`。

    第五十八次那句「全仓只有 `test_release_paths.py` 调 git，用的是索引不是历史，所以只有跑锚点门
    的那个 job 需要 fetch-depth: 0」是错的：`tests/test_docs_anchor_check.py` 自己就通过尺子调
    `git show`，于是 3.10 与 3.11 两个 job 各 6 格在浅克隆里全红（2026-09-24 推送后实测）。
    上一那条守卫只盯「跑锚点门那一步所在的 job」，看不见这一层 —— 所以这条把判据换成
    「凡跑套件者皆要全历史」，并自己核它认出了几个 job（认少了就是一条空断言）。
    """
    workflow = (REPO / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8")
    blocks = re.split(r"^  [\w-]+:\n", workflow, flags=re.M)[1:]
    running = [block for block in blocks if "python -m pytest" in block]
    assert len(running) == 3, (
        f"应正好认出 python、python-floor 与 retrieval-native 三个跑套件的 job，实得 {len(running)} —— "
        "对不上就是这条守卫自己瞎了（改格式或加 job 时它会先红）")
    shallow = [block.strip().splitlines()[0] for block in running if "fetch-depth: 0" not in block]
    assert not shallow, f"这些跑套件的 job 还在用浅克隆，历史基准读不到：{shallow}"
    # 尾注释那一句是给自己的：flow 写法的 floor job 与块状的 python job 都算数，
    # 但两种写法都得让电池的锚点打得中（见 MX114 与 MX118 各盯一个 job）。
