"""作者审批的**线级**契约：界面那颗「拒绝」按钮发出去的 `decision`，服务端得认。

这一格此前两侧各自都绿、边界没人测：
* 服务端 `AgentInteractionRequest.decision` 只收 `approve` / `reject`；
* 界面 `resolveInteraction` 把自己的词汇 `deny` 原样放进 body。
于是作者每按一次「拒绝」得到的是一个 400「invalid Agent request」，卡片永远挂在那里，
而服务层的 declined 用例（`test_core_service_flow.py` 走 `resolve_interaction(approved=False)`）
根本不经过这道校验，所以两边都看不出问题。§15 那次「后端发 `text_delta`、界面读 `text`」
是同一族的缺陷：**两侧各自绿，不比一比就永远不知道它们说的是两个词**。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from backend.agent_contracts import (
    AgentInteractionRequest,
    AgentMessageRequest,
    AgentOperationReconcileRequest,
    AgentSessionRequest,
)

REPO = Path(__file__).resolve().parents[2]
CLIENT = REPO / "frontend/src/services/agent.ts"


def _client_decision_values() -> set[str]:
    """从界面源码里读出它会往线上放的 `decision` 取值，不复制常量。"""
    source = CLIENT.read_text(encoding="utf-8")
    match = re.search(r"resolveInteraction\([\s\S]{0,500}?decision\??: '([a-z]+)'(?: \| '([a-z]+)')?", source)
    assert match, "界面里 resolveInteraction 的 decision 形状变了，这道守卫就该红而不是静默跳过"
    return {group for group in match.groups() if group}


def _server_decision_values() -> set[str]:
    from typing import Literal, get_args

    stack = [AgentInteractionRequest.model_fields["decision"].annotation]
    while stack:
        current = stack.pop()
        if getattr(current, "__origin__", None) is Literal:
            return {str(arg) for arg in get_args(current)}
        stack.extend(get_args(current))
    pytest.fail("服务端 decision 那一格不是 Literal，词汇读不出来就别当通过")


def test_the_author_decision_words_match_across_the_boundary() -> None:
    # 只要求「界面发得出去的词，服务端都收」：服务端多一个词是合法的历史面，不该红；
    # 少一个词才是那个症状 —— 作者按下按钮拿到 400。
    assert _client_decision_values() <= _server_decision_values(), (
        f"界面发的是 {sorted(_client_decision_values())}，服务端只收 {sorted(_server_decision_values())}"
        " —— 作者按下那个按钮会被 400 挡回来"
    )


def test_the_deny_button_payload_is_accepted_by_the_api_model() -> None:
    """界面 body 的形状（不含 interaction_id / version）必须真能过校验。"""
    for decision in sorted(_client_decision_values()):
        payload = {"approved": decision == "approve", "decision": decision}
        try:
            request = AgentInteractionRequest.model_validate(payload)
        except Exception as exc:  # noqa: BLE001 - 症状就是这条异常
            pytest.fail(f"服务端拒绝了界面为「{decision}」发出的 body {payload}：{exc}")
        assert request.approved is (decision == "approve"), (
            f"decision={decision} 推出来的 approved 与按钮语义不符：{request.approved}"
        )


def test_no_agent_call_put_sends_an_invented_http_method() -> None:
    """取消那颗按钮以前把动作名当 HTTP 方法发出去（`CANCEL`），协议层直接 400。

    这一条不需要跟服务端比：任何**不是字面量动词**的方法实参都是同一种写法错误 ——
    动作名与 HTTP 方法是两回事，把前者大写当成后者，请求就到不了端点。
    """
    source = CLIENT.read_text(encoding="utf-8")
    first_args = re.findall(r"await send\(\s*([^,\n]+),", source)
    assert len(first_args) >= 10, f"只读到 {len(first_args)} 个 send() 调用，这道守卫已经收不到东西了"
    literal = re.compile(r"^'([A-Z]+)'$")
    offenders = [arg.strip() for arg in first_args if not literal.match(arg.strip())]
    assert not offenders, f"这些方法实参不是字面量 HTTP 动词，请求发不出去：{offenders}"
    verbs = {literal.match(a.strip()).group(1) for a in first_args if literal.match(a.strip())}
    assert verbs <= {"GET", "POST", "PUT", "PATCH", "DELETE"}, f"不认识的 HTTP 动词：{sorted(verbs)}"


AGENT_CALL_RE = re.compile(
    r"await send\(\s*'([A-Z]+)',\s*`(/api/agent/[^`]*)`", re.S
)


def _collapse(path: str) -> str:
    # 界面写 `${encodeURIComponent(sessionId)}` 与服务端写 `{session_id}` 是同一个洞，
    # 全部收成 `{}` 再比；查询串（`?${query(projectId)}`）不参与路由匹配。
    without_query = path.split("?", 1)[0]
    return re.sub(r"\$\{[^}]*\}", "{}", without_query)


def test_every_agent_call_the_ui_makes_exists_on_the_server() -> None:
    """作者能按的东西不许再有第二条「界面有、服务端没有」的路。

    §40（拒绝的词汇）与 §41（取消的动词）都是同一族：两侧各自绿、这条线没人走。逐个补用例
    补不完，所以这里把整条边界一次核过去 —— 界面 `send()` 出去的每个 (方法, 路径) 都得在
    FastAPI 的路由表里存在。
    """
    from backend import main

    # 业务路由现在按领域嵌套在 APIRouter 中。公开 OpenAPI 会展开 include 树，
    # 因而检查的是实际暴露给客户端的 method/path，而不是内部容器当前是否扁平。
    served: set[tuple[str, str]] = set()
    for path, operations in main.app.openapi()["paths"].items():
        if not path.startswith("/api/agent"):
            continue
        for method in operations.keys() & {"get", "post", "put", "patch", "delete"}:
            served.add((method.upper(), re.sub(r"\{[^}]*\}", "{}", path)))
    assert len(served) >= 20, f"只看到 {len(served)} 条 agent 路由，路由表没读到别说「都对着」"

    called = [
        (verb, _collapse(template))
        for verb, template in AGENT_CALL_RE.findall(CLIENT.read_text(encoding="utf-8"))
    ]
    assert len(called) >= 10, f"只从界面读出 {len(called)} 个 agent 调用，这道守卫已经收不到东西了"
    missing = sorted({c for c in called if c not in served})
    assert not missing, f"这些作者动作发出去的 (方法, 路径) 服务端没有：{missing}"


def _client_body_keys(fn_name: str) -> set[str]:
    """读界面某个动作函数第一次 `body: { … }` 最外层的键名。

    只认最外层，外加一种形状：`...(条件 ? { 键: … } : {})` —— 条件展开里那个键也是真的会被
    发出去的顶层键，而它写在第二层括号里。别的嵌套（如 `context: {…}` 的内部键）不算，
    因为服务端那些是字典值，不是字段。
    """
    source = CLIENT.read_text(encoding="utf-8")
    start = source.index(f"export async function {fn_name}(")
    nxt = source.find("\nexport ", start + 10)
    head = source[start : nxt if nxt > 0 else len(source)]
    # 两种写法都认：`send(..., { body: { … } })` 与 `const body = { … }` 再逐条 `body.x = …`
    # （`sendMessage` 是后者）。读不到任何一种就红，不许当成「这个动作没有载荷」。
    found = re.search(r"(?:body:\s*\{|const body[^=]*=\s*\{)", head)
    assert found, f"{fn_name} 里没有 body 那一格，读法已经过期"
    open_at = found.end() - 1
    depth = 0
    keys: set[str] = set()
    for match in re.finditer(r"[{}]|(?:\.\.\.\(\s*[^?]*\?\s*\{\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:|(?<![.:\w])([A-Za-z_][A-Za-z0-9_]*)\s*:", head[open_at:]):
        token, spread_key, plain_key = match.group(0), match.group(1), match.group(2)
        if token == "{":
            depth += 1
            continue
        if token == "}":
            depth -= 1
            if depth == 0:
                break
            continue
        if spread_key and depth == 1:
            keys.add(spread_key)
        elif plain_key and depth == 1:
            keys.add(plain_key)
    keys.update(re.findall(r"\bbody\.([A-Za-z_][A-Za-z0-9_]*)\s*=", head))
    return keys


@pytest.mark.parametrize(
    ("fn_name", "model"),
    [
        ("resolveInteraction", AgentInteractionRequest),
        ("createSession", AgentSessionRequest),
        ("sendMessage", AgentMessageRequest),
        # 0.6.0 F04 第 2 片：作者判定 in-doubt 写入的那一笔也上屏幕了，载荷同样只有服务端收的那一个键。
        ("reconcileOperation", AgentOperationReconcileRequest),
    ],
)
def test_the_author_action_bodies_use_only_fields_the_server_accepts(fn_name, model) -> None:
    """`extra="forbid"` 意味着一个多余键就是一份 400 —— 词汇之外，形状也会坏。

    §40 是值不对（`deny` vs `reject`），这一条盯的是键不对：界面 `resolveInteraction`
    至今还带着一个服务端没有的 `answers`（服务端收的是单数 `answer`）。今天没人传它，
    但那条「回答代理的提问」的界面一补上，作者就会拿到一份和取消同样安静的 400。
    """
    sent = _client_body_keys(fn_name)
    assert sent, f"{fn_name} 里读不到 body 的键，这道守卫收不到东西"
    unknown = {key for key in sent if key not in model.model_fields}
    assert not unknown, f"{fn_name} 发了 {model.__name__} 没有的键：{sorted(unknown)}"


# ── 反方向的边界：服务端有的**可变**路由，界面要么叫它，要么给一份查得到的豁免 ──────────

# 路由 → （为什么界面没有它，一句人话；那份「确实测到了」的证据 `文件::符号`）。
# 豁免必须带符号：只写文件名是不够的 —— 那条线我在文档索引上踩过（索引指向一份我没写过的文件）。
#
# 0.6.0 F04 第 2 片之前，这里挂着唯一一条豁免：`…/operations/{operation_id}/reconcile`，
# 理由写的是「屏幕上从来没有这个按钮」。现在按钮有了（`agent.ts::reconcileOperation` +
# `Timeline.tsx::UnknownRecovery`），那条理由已经和代码不符，所以整条撤销 ——
# 留着它就是一份会说谎的记录，比少一条守卫更糟。
EXEMPT_MUTATING_ROUTES: dict[str, tuple[str, str]] = {
    "POST /api/agent/tasks/{task_id}/batches": (
        "N03-A exposes the durable batch record before N03-D connects its progress controls to the UI.",
        "tests/test_agent_tasks.py::test_task_batch_binds_selected_item_to_existing_turn_and_attempt",
    ),
    "POST /api/agent/tasks/{task_id}/batches/{batch_id}/pause": (
        "N03-B persists the pause request before N03-D adds the in-conversation pause control.",
        "tests/test_agent_tasks.py::test_pause_requested_survives_store_reopen_and_blocks_queued_attempt_claim",
    ),
    "POST /api/agent/tasks/{task_id}/batches/{batch_id}/resume": (
        "N03-C exposes explicit, revalidated resume before N03-D adds the in-conversation resume control.",
        "tests/test_agent_tasks.py::test_resume_task_batch_route_is_idempotent_and_uses_control_cas",
    ),
}


def _client_corpus() -> str:
    files = [p for p in sorted((REPO / "frontend/src").rglob("*.ts")) if not p.name.endswith(".test.ts")]
    assert len(files) >= 20, f"只读到 {len(files)} 个前端源文件 —— 空读数会让这道守卫全绿"
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _mutating_agent_routes() -> list[str]:
    from backend import main

    out: list[str] = []
    for path, operations in main.app.openapi()["paths"].items():
        if not path.startswith("/api/agent"):
            continue
        out += [
            f"{method.upper()} {path}"
            for method in sorted(operations.keys() & {"post", "put", "patch", "delete"})
        ]
    assert len(out) >= 14, f"只看到 {len(out)} 条可变 agent 路由，路由表没读到不许说「都对着」"
    return sorted(out)


def test_every_mutating_agent_route_is_either_called_by_the_ui_or_explained() -> None:
    """§40（拒绝的词汇）与 §41（取消的动词）都是**这个方向**上的洞。

    既有那道守卫问的是「界面叫的服务端有没有」，所以一条「服务端有、没人叫」的路由在它眼里
    不存在 —— 而作者的按钮如果恰好落在那条路上，两侧各自绿、卡片挂在那儿。本轮量出来的
    两处读数坑也一并记在这：memory 一族的路径拼在 `services/memory.ts`（`const BASE = ...`），
    而 `agent.ts` 把 turn 动作的最后一段写成模板变量 `${method}` —— 任何只认字面整路径的
    读法都会把它们误报成「没人叫」。

    所以匹配是**故意偏放行**的：动词字面量在界面里出现 + 路由最后一段字面量以 `/xxx` 出现，就算被叫。
    它保证的是「没人叫又没解释」会红，不保证「叫的那次形状对」—— 后者由上面两道守卫
    （(方法,路径) 与 body 键）管。
    """
    corpus = _client_corpus()
    unexplained: list[str] = []
    for route in _mutating_agent_routes():
        method, path = route.split(" ", 1)
        if route in EXEMPT_MUTATING_ROUTES:
            reason, proof = EXEMPT_MUTATING_ROUTES[route]
            assert reason.strip(), f"{route} 的豁免没有理由"
            proof_file, _, proof_symbol = proof.partition("::")
            file = REPO / proof_file
            assert file.is_file(), f"{route} 的豁免指向不存在的文件：{proof_file}"
            assert proof_symbol and proof_symbol in file.read_text(encoding="utf-8"), (
                f"{route} 的豁免声称 {proof} 测到了它，但那份文件里没有这个符号")
            continue
        literal_segments = [segment for segment in path.split("/") if segment and not segment.startswith("{")]
        tail = literal_segments[-1] if literal_segments else ""
        # 尾段可以出现在路径模板里（`/activate`），也可以作为字符串字面量出现 —— `agent.ts:263`
        # 把 turn 动作的最后一段写成类型联合 `method: 'cancel' | 'retry'` 再拼进 `${method}`，
        # 所以「界面有没有这个词」只能这样认。（认法是**偏放行**的：宁可放过也不误报。）
        if f"'{method}'" in corpus and tail and (f"/{tail}" in corpus or f"'{tail}'" in corpus):
            continue
        unexplained.append(route)
    assert not unexplained, (
        f"这些可变 agent 路由服务端有、界面从不叫、也没有带证据的豁免：{unexplained}。"
        "要么补一条真的走过 HTTP 的屏幕用例，要么在 EXEMPT_MUTATING_ROUTES 里写清理由并指到测试。")
