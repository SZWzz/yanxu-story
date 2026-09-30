#!/usr/bin/env python3
"""§8-3 的独立差分：拿 pre-P10 的旧树与现在的树跑**同一份**公开契约探针，逐格比形状。

为什么要再做一个东西：验收 3 原本的证据是「既有测试仍然绿」，可那些测试在本次重写里被改过
11 个文件 —— 被改过的尺子量不出自己被改了什么。这里换成差分：同一台机器、同一个 `.venv`
（`pydantic-ai-slim` 2.43.0 还在，所以旧树起得来）、同一个桩（按 sha256 钉死）、同一份脚本字节，
分别跑 `fb2e21e` 的 worktree 与当前树，比四件事：HTTP 状态码、SSE 事件种类序列、每个事件的
**公开载荷键集**、以及回合结束后 durable 表里的事件种类。

用法：
    # 跑一棵树（脚本按**自己所在的位置**决定跑哪棵 —— 把字节相同的副本放进 worktree 再跑）
    .venv/bin/python scripts/p10_engine_contract_probe.py --out /tmp/contract-new.json
    # 比两棵树
    .venv/bin/python scripts/p10_engine_contract_probe.py --compare /tmp/contract-old.json /tmp/contract-new.json

桩必须来自同一份文件，否则比的是量具：跑旧树时用 `P10_INSTRUMENT_FILE=<当前树>/tests/stub_openai_server.py`
指过去，探针会把它的 sha256 记进结果，比对时两侧不一致就直接判无效。
退出码：跑 = 0 成功 / 2 起不来；比 = 0 差异都在登记过的规则内 / 1 有意料之外的形状变化 / 2 输入不可用。
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import importlib.util
from collections import Counter
import inspect
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Mapping

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
INSTRUMENT = Path(os.environ.get("P10_INSTRUMENT_FILE", REPO / "tests/stub_openai_server.py")).resolve()
READY_TIMEOUT_S = 45.0
TURN_WAIT_S = 35.0
IDLE_S = 1.5

# 登记过的差异（P10 §5.1 / §5.4 / §7 各有一条实测支撑）。**只**允许这几条，
# 其余任何「旧树有、新树没有」或键集变化都判红。
ALLOWED_DELTA_STREAMING = "assistant_message_delta 次数变多（真流式增量，P10 §5.1）"
ALLOWED_PLAN_POSITION = "execution_plan 在序列里的位置换了（P10 §7：事件位置，不是多出来的 CPU）"

# unknown 那一格「报得更具体」允许到哪一格为止：只有失败码、失败文案与 `run_failed` 的载荷键集。
# 名单之外的任何差异（事件序列、终态、台账、正文长度）都不放行 —— 放行名单本身是判据的一部分。
# 混批那一格（§25 实测）允许的差异只有一种形状：新树少一条 `tool_finished`。
# 原因是设计而不是意外 —— 答过的提问由 `resume_prompt` 折进提示词重开一跑，不把提问再执行一遍
# （被 `test_..._question...` 里那句 `roles == ["system", "user"]` 钉着）。条件：两侧都必须
# 出现 `user_question_answered` 与 `approval_resolved`、都没有失败事件，否则不许放行。
_MIXED_PATHS = frozenset({"durable_events_after", "sse_events_after"})
_MIXED_PATHS = _MIXED_PATHS | frozenset({"durable_after_approve", "resumed_events"})
ALLOWED_MIXED_CARDS = "一类一张，载荷键各自相同"
ALLOWED_NO_REREQUEST = (
    "批准之后新引擎不再为刚批准的那笔重发 `tool_requested`（同一笔调用在挂起前已经请求过一次；"
    "重发既不是作者需要的事实，也是 §19 那格『同一笔两份结果』的邻近形状）。只许少这一条，"
    "不许少别的、不许多。"
)
ALLOWED_MIXED_QUESTION = (
    "混批（审批+提问同批）：新树对答过的提问不再发 `tool_finished`（答案折进重开那一跑的提示词，"
    "提问不被重放），其余事件逐格相同"
)


def _cards_swapped(left: Any, right: Any) -> bool:
    """两张卡只是**先后**不同：新旧两侧弹的还是同一批（一张审批 + 一张提问）。"""
    return (Counter(left or []) == Counter(right or [])
            and Counter(left or []) == Counter({"approval_required": 1, "user_question_required": 1}))


def _mixed_allowed(left: Any, right: Any, *, calls: int, questions: int) -> bool:
    """混批那一格只准两种差，而且**上限是从事实推出来的**，不是抄下的字面量：
    `tool_requested` 至多少 `calls` 条（批准续跑不重发请求帧，与 approval 场景同一条规则），
    `tool_finished` 至多少 `questions` 条（答过的提问不被重放，答案折进重开那一跑的提示词）。
    新树多出来的帧一律不放行（`assistant_message_delta` 在调用前先剥掉，那是 §5.1 单独登记过的）。"""
    if not (isinstance(left, list) and isinstance(right, list)):
        return False
    strip = lambda seq: [  # noqa: E731
        x for x in seq if x not in {"assistant_message_delta", "memory_scope", "history_scope"}
    ]
    a, b = strip(left), strip(right)
    extra_old, extra_new = Counter(a) - Counter(b), Counter(b) - Counter(a)
    if extra_new:
        return False
    return (set(extra_old) <= {"tool_requested", "tool_finished"}
            and extra_old["tool_requested"] <= max(0, calls)
            and extra_old["tool_finished"] <= max(0, questions))


_UNKNOWN_REFINED_PATHS = frozenset({
    "turn_final.error_code",
    "failure_detail.0.code",
    "failure_detail.0.message",
    "durable_keys_by_event.run_failed",
    "sse_keys_by_event.run_failed",
})
ALLOWED_UNKNOWN_REFINED = (
    "旧循环把「provider 半路收线」报成通用 agent_failed；新循环报 provider_failed 并在载荷里带上 "
    "partial_text/retryable/degraded —— 两侧都停在 failed、都不声称成功、台账都为空，只有笼统码换成"
    "具体码这一件事被登记为不退化"
)


def _log(message: str) -> None:
    print(f"[contract] {message}", flush=True)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http(method: str, url: str, body: Any = None, timeout: float = 20.0) -> tuple[int, Any]:
    port = int(url.split(":")[2].split("/")[0].split(":")[-1])
    path = url.split(f":{port}", 1)[1] or "/"
    payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=payload, headers={"content-type": "application/json"})
        response = conn.getresponse()
        text = response.read().decode("utf-8", "replace")
        status = int(response.status)
    except OSError as exc:
        return 0, f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    try:
        return status, json.loads(text)
    except json.JSONDecodeError:
        return status, text[:200]


class _SseCollector:
    """真 socket 上的 SSE 读取，后台线程收集 (事件名, 载荷键集, 载荷摘要)。"""

    def __init__(self, port: int, path: str) -> None:
        self.frames: list[dict[str, Any]] = []
        self.error: str | None = None
        self._stop = threading.Event()
        self._port = port
        self._path = path
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        name: str | None = None
        data: list[str] = []
        try:
            conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=TURN_WAIT_S)
            conn.request("GET", self._path, headers={"accept": "text/event-stream"})
            response = conn.getresponse()
            if response.status != 200:
                self.error = f"SSE {response.status}: {response.read()[:120]}"
                return
            while not self._stop.is_set():
                line = response.readline()
                if not line:
                    return
                text = line.decode("utf-8", "replace").rstrip("\r\n")
                if text == "":
                    if data or name:
                        payload: Any = {}
                        try:
                            payload = json.loads("\n".join(data))
                        except json.JSONDecodeError:
                            payload = {}
                        self.frames.append(
                            {
                                "event": name or "message",
                                "keys": sorted(payload.keys()) if isinstance(payload, dict) else [],
                                "data_id": payload.get("id") if isinstance(payload, dict) else None,
                            }
                        )
                    name, data = None, []
                    continue
                if text.startswith("event:"):
                    name = text.split(":", 1)[1].strip()
                elif text.startswith("data:"):
                    data.append(text.split(":", 1)[1].strip())
        except OSError as exc:  # 收尾时连接被关掉是正常情况
            if not self._stop.is_set():
                self.error = f"{type(exc).__name__}: {exc}"

    def start(self) -> "_SseCollector":
        self._thread.start()
        return self

    def wait_quiet(self) -> None:
        """等到「已经收到帧，且 IDLE_S 内不再新增」或总超时。"""
        deadline = time.time() + TURN_WAIT_S
        last, last_change = -1, time.time()
        while time.time() < deadline:
            count = len(self.frames)
            if count != last:
                last, last_change = count, time.time()
            elif count > 0 and time.time() - last_change > IDLE_S:
                return
            time.sleep(0.1)

    def stop(self) -> list[dict[str, Any]]:
        self._stop.set()
        try:
            self._thread.join(timeout=5)
        except RuntimeError:
            pass
        return self.frames


def _isolate_provider_config(vault: Path) -> dict[str, str]:
    """把 provider 配置**钉进临时目录**，服务端与本进程两边同一个路径。

    不钉住会怎样：`provider_credentials` 的默认位置是 `~/Library/Application Support/StoryIDE/
    agent/providers.json` —— 作者的真凭据就在那儿。本探针第一次跑就是这样把一条
    `openai → http://127.0.0.1:<桩端口>` 写进了作者的文件（`scripts/p06_perf_stream_baseline.py`
    同样有这一格，且已经跑了很多次）。凭据不能落在仓库外，也不该被量具拿去写。
    """
    os.environ["STORYIDE_PROVIDER_CONFIG_FILE"] = str(vault / "providers.json")
    os.environ["OPENCODE_AUTH_FILE"] = str(vault / "opencode-auth.json")
    return {"STORYIDE_PROVIDER_CONFIG_FILE": str(vault / "providers.json"),
            "OPENCODE_AUTH_FILE": str(vault / "opencode-auth.json")}


def _seed_vault(vault: Path, base_url: str) -> None:
    """用**被测那棵树自己的**生产代码写模型设置，而不是绕过它塞进去。"""
    sys.path.insert(0, str(REPO))
    from backend.ai import update_model_settings  # type: ignore
    from backend.story_state import StoryStateStore  # type: ignore

    (vault / "contract").mkdir(parents=True, exist_ok=True)
    (vault / "notes.md").write_text("海边的信号塔\n", encoding="utf-8")
    (vault / "notes2.md").write_text("第二份笔记\n", encoding="utf-8")
    store = StoryStateStore(vault, project_id="contract")
    update_model_settings(store, provider="openai", base_url=base_url, model="stub-writer", api_key="sk-contract-stub")


def _boot(vault: Path, port: int) -> subprocess.Popen:
    env = {
        **os.environ,
        "NOTES_DIR": str(vault),
        "PLUGINS_DIR": str(vault / "plugins"),
        "AUTHENTICATION_ENABLED": "false",
        "PYDANTIC_AI_NO_BANNER": "1",
        "PYTHONPATH": str(REPO),
    }
    log = open(vault / "uvicorn.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(REPO), env=env, stdout=log, stderr=log,
    )
    deadline = time.time() + READY_TIMEOUT_S
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn 提前退出 rc={proc.returncode}；日志尾：\n{(vault / 'uvicorn.log').read_text(encoding='utf-8', errors='replace')[-1200:]}")
        status, _ = _http("GET", f"http://127.0.0.1:{port}/health")
        if status == 200:
            return proc
        time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("uvicorn 没在 45 s 内答 /health")


def _create_session(base: str, mode: str, *, context: Mapping[str, Any] | None = None) -> tuple[int, Any]:
    body: dict[str, Any] = {"authorization_mode": mode}
    if context is not None:
        body["context"] = dict(context)
    return _http("POST", f"{base}/api/agent/sessions", body)


def _result_shape(stored: list[dict]) -> list[list[str]]:
    """`tool_finished.result` 的键集。旧树发 handler 的 dict，新树若发内部 ToolReturn 外壳
    （content/details/usage/terminate）就在这里露出来 —— 载荷键集相同是看不见的。"""
    out = []
    for row in stored:
        if row.get("type") != "tool_finished":
            continue
        value = (row.get("payload") or {}).get("result")
        out.append(sorted(value.keys()) if isinstance(value, Mapping) else [type(value).__name__])
    return out


def _turn_detail(base: str, session_id: str, turn_id: Any) -> dict[str, Any]:
    """从会话读回那一回合的公开形状（终态、错误码、正文长度、attempt 数）。"""
    _status, detail = _http("GET", f"{base}/api/agent/sessions/{session_id}")
    turns = (detail or {}).get("turns", []) if isinstance(detail, dict) else []
    return next((row for row in turns if row.get("id") == turn_id), {})


def _run_turn(base: str, port: int, session_id: str, content: str, request_id: str = "probe-turn-1",
              extra_body: dict[str, Any] | None = None) -> dict[str, Any]:
    """打开 SSE → 提交回合 → 等安静 → 收起帧，再读 durable 事件表。"""
    reader = _SseCollector(port, f"/api/agent/sessions/{session_id}/events/stream?after=0").start()
    time.sleep(0.3)
    body = {"request_id": request_id, "content": content, **(extra_body or {})}
    status, body = _http("POST", f"{base}/api/agent/sessions/{session_id}/messages", body)
    turn_id = body.get("turn", {}).get("id") if isinstance(body, dict) else None
    reader.wait_quiet()
    frames = reader.stop()
    rows_status, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    return {
        "post_status": status,
        "turn_id": turn_id,
        "sse_events": [frame["event"] for frame in frames],
        "sse_keys_by_event": {frame["event"]: frame["keys"] for frame in frames},
        "events_status": rows_status,
        "durable_events": [row.get("type") for row in stored],
        "durable_keys_by_event": {row.get("type"): sorted((row.get("payload") or {}).keys()) for row in stored},
        "result_shape": _result_shape(stored),
        "tool_detail": [
            {"type": row.get("type"),
             "brief": {k: (str(v)[:70] if isinstance(v, str) else v)
                       for k, v in (row.get("payload") or {}).items()
                       if k in ("tool_name", "name", "is_error", "error", "ok", "status", "result", "content")}}
            for row in stored if str(row.get("type")).startswith(("tool_", "artifact_"))
        ],
        "failure_detail": [
            {"type": row.get("type"), "code": (row.get("payload") or {}).get("code"),
             "message": str((row.get("payload") or {}).get("message"))[:90]}
            for row in stored if "failed" in str(row.get("type"))
        ],
        "turn_status": next((row.get("payload", {}).get("status") for row in stored
                             if row.get("type") in ("turn_completed", "turn_failed", "turn_cancelled", "agent_end")), None),
    }


def scenario_text(base: str, port: int) -> dict[str, Any]:
    status, session = _create_session(base, "auto")
    if status not in (200, 201) or not isinstance(session, dict):
        return {"create_status": status, "error": str(session)[:200]}
    result = {"create_status": status, "session_keys": sorted(session.keys())}
    result.update(_run_turn(base, port, session["id"], "写一句话"))
    return result


def scenario_tool(base: str, port: int) -> dict[str, Any]:
    # K requires an explicit reader when a tool reads story material. The old probe
    # created a POV-less session and accidentally measured the safe refusal as a
    # read_file regression. The synthetic contract scenario explicitly selects the
    # author's scope so both engines measure the same successful file-read path.
    status, session = _create_session(base, "auto", context={"scope": "author"})
    if status not in (200, 201):
        return {"create_status": status}
    return {"create_status": status, **_run_turn(
        base, port, session["id"], "用工具读文件",
        extra_body={"context": {"scope": "author"}},
    )}


def scenario_approval(base: str, port: int) -> dict[str, Any]:
    status, session = _create_session(base, "ask")
    if status not in (200, 201):
        return {"create_status": status}
    session_id = session["id"]
    reader = _SseCollector(port, f"/api/agent/sessions/{session_id}/events/stream?after=0").start()
    time.sleep(0.3)
    post_status, body = _http("POST", f"{base}/api/agent/sessions/{session_id}/messages", {"request_id": "probe-ask-1", "content": "记一条记忆"})
    turn_id = body.get("turn", {}).get("id") if isinstance(body, dict) else None
    reader.wait_quiet()
    suspended = reader.stop()
    rows_status, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    interaction = next((row for row in stored if row.get("type") == "approval_required"), None)
    result = {
        "create_status": status,
        "post_status": post_status,
        "suspended_events": [frame["event"] for frame in suspended],
        "suspended_keys_by_event": {frame["event"]: frame["keys"] for frame in suspended},
        "events_status": rows_status,
        "durable_events": [row.get("type") for row in stored],
        "approval_payload_keys": sorted((interaction or {}).get("payload", {}).keys()),
        "approved": False,
    }
    approvals = ((interaction or {}).get("payload") or {}).get("approvals") or []
    item = approvals[0] if approvals else {}
    result["approval_item_keys"] = sorted(item.keys())
    # 放行上限必须从这一格里来，不能写死：这一批里等待续跑执行的调用到底有几笔。
    result["resumed_call_count"] = len(approvals)
    if interaction is not None and turn_id:
        body = {"approved": True, "decision": "approve"}
        for field in ("interaction_id", "id", "tool_call_id", "version"):
            if field in item:
                body[field] = item[field]
        resolve_status, resolved = _http(
            "POST", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/interaction", body,
        )
        reader2 = _SseCollector(port, f"/api/agent/sessions/{session_id}/events/stream?after=0").start()
        reader2.wait_quiet()
        after = reader2.stop()
        _, rows2 = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
        stored2 = rows2.get("events", []) if isinstance(rows2, dict) else []
        result.update({
            "approved": True,
            "resolve_status": resolve_status,
            "resolve_body_keys": sorted(resolved.keys()) if isinstance(resolved, dict) else [],
            "resumed_events": [frame["event"] for frame in after],
            "durable_after_approve": [row.get("type") for row in stored2],
            "result_shape_after_approve": _result_shape(stored2),
        })
    return result


CANON_TEXT = "正典原文：灯塔还在转。"
STAGED_TEXT = "代理改的一版：灯下的水面发亮。"


def scenario_staged_and_cas(base: str, port: int, stub: Any, work: Path) -> dict[str, Any]:
    """成果 staged → 作者提交 → 文稿 CAS → 幂等重放：验收 3 点名的另外三格。

    为什么值得独立于单测：`tests/test_agent_artifacts_apply.py` 是我改过的文件，而「代理写的东西
    先停在 staged、正典只有作者提交才动、提交撞版本要 409 且不留半写、同一个 request_id 重放
    不重复写」正是移除旧循环时最容易悄悄退化的形状。这里只看公开面：HTTP 状态码 + durable 事件
    + **真读回来的章节正文**。
    """
    result: dict[str, Any] = {}
    create_status, created = _http(
        "POST", f"{base}/api/story/chapters",
        {"title": "灯塔", "content": CANON_TEXT, "note_path": "chapters/lighthouse.md"},
    )
    chapter_id = str(created.get("id") or "") if isinstance(created, dict) else ""
    read_status, chapter = _http("GET", f"{base}/api/story/chapters/{chapter_id}")
    revision = str(chapter.get("current_revision_id") or "") if isinstance(chapter, dict) else ""
    result["chapter"] = {
        "create_status": create_status, "read_status": read_status,
        "keys": sorted(chapter) if isinstance(chapter, dict) else [],
        "canon": chapter.get("content") if isinstance(chapter, dict) else None,
    }
    if not (chapter_id and revision):
        result["harness_note"] = "章节没建出来，后面的格不作判定"
        return result

    # 桩的计划按回合索引取（`tool_plan[self.calls]`），所以可以在起服务之后再定；
    # 计划用完 = 下一轮发正文，**不要**在尾部补 `[]`（§12.5 那条假回归就是这么造出来的）。
    stub.server.tool_plan = [[{
        "id": "call_stage_1",
        "function": {"name": "stage_chapter_change", "arguments": {
            "action": "update", "chapter_id": chapter_id,
            "content": STAGED_TEXT, "expected_revision_id": revision}},
    }]]
    status, session = _create_session(base, "auto")
    session_id = session["id"]
    # 成果要能应用，回合必须带 chapter_id —— `_chapter_target` 由它去把章节的 note_path 解成
    # 真文档（`target_document_id` + 文件自己的 `base_fingerprint`）。不带就是 `awaiting_target`。
    turn = _run_turn(base, port, session_id, "把这一章改一版", request_id="probe-stage-1",
                     extra_body={"chapter_id": chapter_id})
    result["turn"] = {key: turn[key] for key in ("post_status", "durable_events", "result_shape", "turn_status")}

    art_status, arts = _http("GET", f"{base}/api/agent/sessions/{session_id}/artifacts")
    rows = arts.get("artifacts", []) if isinstance(arts, dict) else []
    artifact = rows[0] if rows else {}
    result["artifact"] = {
        "list_status": art_status, "count": len(rows), "keys": sorted(artifact),
        "status": artifact.get("status"), "version": artifact.get("artifact_version"),
        "target_chapter_id": artifact.get("target_chapter_id"),
        "target_document_id_present": bool(artifact.get("target_document_id")),
        "base_fingerprint_present": bool(artifact.get("base_fingerprint")),
    }
    _, canon_now = _http("GET", f"{base}/api/story/chapters/{chapter_id}")
    result["canon_after_turn"] = canon_now.get("content") if isinstance(canon_now, dict) else None
    if not artifact:
        result["harness_note"] = "没有 staged 成果：apply 那几格无从判定"
        return result

    aid, version = str(artifact.get("artifact_id") or artifact.get("id")), artifact.get("artifact_version")
    pv_status, pv = _http("GET", f"{base}/api/agent/sessions/{session_id}/artifacts/{aid}/apply-preview"
                          f"?artifact_version={version}")
    result["preview"] = {"status": pv_status, "keys": sorted(pv) if isinstance(pv, dict) else []}

    def apply(request_id: str, target_version: str) -> dict[str, Any]:
        st, body = _http("POST", f"{base}/api/agent/sessions/{session_id}/artifacts/{aid}/apply",
                         {"request_id": request_id, "artifact_version": version,
                          "target_version": target_version})
        _, canon = _http("GET", f"{base}/api/story/chapters/{chapter_id}")
        return {
            "status": st, "outcome": body.get("status") if isinstance(body, dict) else None,
            "keys": sorted(body) if isinstance(body, dict) else [],
            "canon": canon.get("content") if isinstance(canon, dict) else None,
        }

    result["apply_stale"] = apply("probe-apply-stale", "fingerprint-that-is-not-current")
    result["apply_ok"] = apply("probe-apply-ok", str(artifact.get("base_fingerprint") or ""))
    result["apply_replay"] = apply("probe-apply-ok", str(artifact.get("base_fingerprint") or ""))   # 同一 request_id 重放
    # 提交之后成果行上应留着 operation id —— 它是「有副作用的写必须有稳定 operation ID」的可见面。
    _, art_after = _http("GET", f"{base}/api/agent/sessions/{session_id}/artifacts/{aid}")
    after_row = art_after.get("artifact", art_after) if isinstance(art_after, dict) else {}
    result["artifact_after_apply"] = {
        "status": after_row.get("status"),
        "applied_operation_id_present": bool(after_row.get("applied_operation_id")),
    }
    # 台账是按 turn 查的。apply 造的 operation 挂在哪个 turn 上，两棵树都要看得见。
    for label, scoped_turn in (("operations_of_message_turn", turn.get("turn_id")),
                               ("operations_of_artifact_turn", artifact.get("turn_id"))):
        if not scoped_turn:
            result[label] = {"skipped": "没有 turn_id"}
            continue
        ops_status, ops = _http("GET", f"{base}/api/agent/sessions/{session_id}/turns/{scoped_turn}/operations")
        op_rows = ops.get("operations", []) if isinstance(ops, dict) else []
        result[label] = {
            "http_status": ops_status,
            "count": len(op_rows), "keys": sorted(op_rows[0]) if op_rows else [],
            "statuses": [row.get("status") for row in op_rows],
            "param_hash_present": bool(op_rows and (op_rows[0].get("param_hash") or op_rows[0].get("args_hash"))),
        }

    _, revs = _http("GET", f"{base}/api/story/chapters/{chapter_id}/revisions")
    rev_rows = revs.get("revisions", []) if isinstance(revs, dict) else []
    result["revisions"] = {"count": len(rev_rows), "keys": sorted(rev_rows[0]) if rev_rows else []}
    return result


def scenario_cancel(base: str, port: int) -> dict[str, Any]:
    status, session = _create_session(base, "auto")
    if status not in (200, 201):
        return {"create_status": status}
    session_id = session["id"]
    reader = _SseCollector(port, f"/api/agent/sessions/{session_id}/events/stream?after=0").start()
    time.sleep(0.3)
    post_status, body = _http("POST", f"{base}/api/agent/sessions/{session_id}/messages", {"request_id": "probe-cancel-1", "content": "慢慢说"})
    turn_id = body.get("turn", {}).get("id") if isinstance(body, dict) else None
    time.sleep(1.0)
    cancel_status, cancelled = _http("POST", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/cancel", {})
    time.sleep(2.5)
    frames = reader.stop()
    _, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    return {
        "create_status": status,
        "post_status": post_status,
        "cancel_status": cancel_status,
        "cancel_body_keys": sorted(cancelled.keys()) if isinstance(cancelled, dict) else [],
        "sse_events": [frame["event"] for frame in frames],
        "durable_events": [row.get("type") for row in stored],
    }


def scenario_mixed_batch(base: str, port: int) -> dict[str, Any]:
    """验收 3 剩下的那一格：同一批里既有审批又有提问，作者两个都答完 —— 到底谁说了算。

    `_core_resume_ready` 的注释自己写着「混批今天按审批处理，那格还没做」。这一场景不猜该怎样，
    只把两棵树各自**实际**做了什么记下来：弹了几张什么卡、两次答复各是什么状态、
    那一笔写在台账里落了几次、提问会不会被再问一遍。旧树是参照（「不退化」的基准就是它）。
    """
    status, session = _create_session(base, "ask")
    if status not in (200, 201):
        return {"create_status": status}
    session_id = session["id"]
    reader = _SseCollector(port, f"/api/agent/sessions/{session_id}/events/stream?after=0").start()
    time.sleep(0.3)
    post_status, body = _http("POST", f"{base}/api/agent/sessions/{session_id}/messages",
                              {"request_id": "probe-mixed-1", "content": "先问一句再记一条记忆"})
    turn_id = body.get("turn", {}).get("id") if isinstance(body, dict) else None
    reader.wait_quiet()
    frames = reader.stop()
    _, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    cards = [row for row in stored if row.get("type") in ("approval_required", "user_question_required")]
    # 每张卡把自己的载荷键原样记下：两棵树的问题卡一个叫 `approvals`、一个叫 `calls` 的话，
    # 那本身就是一格公开契约差异，不该被「取第一个能用的键」这种写法糊过去。
    items: list[dict] = []
    for row in cards:
        payload = row.get("payload") or {}
        for key in ("approvals", "questions", "calls"):
            for item in payload.get(key) or []:
                if isinstance(item, dict):
                    items.append({**item, "kind": str(item.get("kind") or (
                        "question" if row.get("type") == "user_question_required" else "approval"))})
    result = {
        "create_status": status,
        "post_status": post_status,
        "cards": [{"type": row.get("type"), "payload_keys": sorted((row.get("payload") or {}).keys())}
                  for row in cards],
        "card_event": (cards[0] if cards else {}).get("type"),
        "card_payload_keys": sorted((cards[0].get("payload") or {}).keys()) if cards else [],
        "item_count": len(items),
        "item_kinds": sorted({str(item.get("kind") or "") for item in items}) if items else [],
        "durable_events": [row.get("type") for row in stored],
        "sse_events": [frame["event"] for frame in frames],
    }
    if not cards or not turn_id:
        result["resolved"] = False
        return result
    resolved_calls = []
    endpoint = f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/interaction"
    seen: set[str] = set()
    for item in items:
        key = str(item.get("tool_call_id") or item.get("interaction_id") or "")
        if key and key in seen:
            continue
        seen.add(key)
        kind = str(item.get("kind") or "")
        # 问题那一格不能带 `decision`：路由把 `decision` 映射成 `approved`，
        # 而请求模型只认 approve/deny —— 带上它 400 的是量具自己，不是产品。
        body = {"approved": True, "decision": "approve"} if kind != "question" else {"answer": "短句就好"}
        for field in ("interaction_id", "id", "tool_call_id", "version"):
            if field in item:
                body[field] = item[field]
        code, answer = _http("POST", endpoint, body)
        resolved_calls.append({"kind": kind, "status": code,
                               "body_keys": sorted(answer) if isinstance(answer, dict) else []})
    reader2 = _SseCollector(port, f"/api/agent/sessions/{session_id}/events/stream?after=0").start()
    reader2.wait_quiet()
    after = reader2.stop()
    _, rows2 = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored2 = rows2.get("events", []) if isinstance(rows2, dict) else []
    types = [row.get("type") for row in stored2]
    result.update({
        "resolved": True,
        "resolve_calls": resolved_calls,
        "durable_events_after": types,
        "sse_events_after": [frame["event"] for frame in after],
        "approval_cards_total": types.count("approval_required"),
        "question_cards_total": types.count("user_question_required"),
        "tool_finished_count": types.count("tool_finished"),
        "failure": [{"type": row.get("type"), "code": (row.get("payload") or {}).get("code")}
                    for row in stored2 if "failed" in str(row.get("type"))],
    })
    return result


def scenario_provider_dies(base: str, port: int) -> dict[str, Any]:
    """验收 3 点名的 unknown 那一格：帧已经发出去一部分，然后连接被掐断。

    为什么必须单独一格：其余场景里的失败都发生在**响应之前**（配置不对、取消、审批挂起），
    那些是显式状态，不是 unknown。unknown 的定义是「副作用可能已经发生而没记账」，只有
    「请求已发出、内容已到达、结局未知」才测得到它。桩那边由 `abort_after_bytes` 控制，
    headers 里 content-length 已按完整流报出，客户端看到的是 `IncompleteRead`。
    """
    status, session = _create_session(base, "auto")
    if status not in (200, 201) or not isinstance(session, dict):
        return {"create_status": status, "error": str(session)[:200]}
    session_id = session["id"]
    result = {"create_status": status}
    result.update(_run_turn(base, port, session_id, "写一段长一点的正文", request_id="probe-unknown-1"))
    turn_id = result.get("turn_id")
    _, ops = _http("GET", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/operations")
    op_rows = ops.get("operations", []) if isinstance(ops, dict) else []
    result["operations_count"] = len(op_rows) if isinstance(op_rows, list) else -1
    _, detail = _http("GET", f"{base}/api/agent/sessions/{session_id}")
    turns = (detail or {}).get("turns", []) if isinstance(detail, dict) else []
    mine = next((t for t in turns if t.get("id") == turn_id), {})
    result["turn_final"] = {
        "status": mine.get("status"),
        "error_code": mine.get("error_code"),
        # 正文长度而不是内容：unknown 之后有没有把残缺内容当完整回答留下，是这一格真正要比的。
        "assistant_text_len": len(str(mine.get("assistant_text") or "")),
        "attempt_count": mine.get("attempt_count"),
    }
    # 伪造成功的判据：断了流却仍然发出「完成」类事件，就是把没做完的任务记成做完。
    seq = result.get("durable_events") or []
    result["claims_success"] = [t for t in ("assistant_message_completed", "artifact_staged", "run_finished")
                                if t in seq]
    return result


def scenario_retry_after_config_change(base: str, port: int, stub: Any, work: Path) -> dict[str, Any]:
    """§8 第 3 条点名的作者动作之一：改好设置之后点「重试」，那一跑带的是哪份配置。

    序列照作者屏幕上的动作走：① 把 `base_url` 改到一条没人在听的线 → 发一句 → 必须停在显式失败；
    ② 把 `base_url` 改回真桩 → 点重试 → 看它落到哪。
    为什么这一格必须由**差分**而不是由测试来说话：0.6.0 给宿主加了「配置变了就不许按退休快照发出去」
    那道闸，却没同时改重试路径 —— 于是修好设置之后的每一次重试都被闸拒掉，而它回的那句
    「please retry」正是重试这条路径永远做不到的事（专项进度 §44）。旧的那棵树没有这道闸，
    所以它那一跑是**拿着已经退休的端点真发了一次请求**。两种错法不同形，只能并排放。
    """
    status, session = _create_session(base, "auto")
    if status not in (200, 201) or not isinstance(session, dict):
        return {"create_status": status, "error": str(session)[:200]}
    session_id = session["id"]

    def point(url: str) -> int:
        code, _body = _http("PUT", f"{base}/api/story/model-settings", {
            "provider": "openai", "base_url": url, "model": "stub-writer", "api_key": "sk-contract-stub"})
        return code

    dead_port = _free_port()
    point_first = point(f"http://127.0.0.1:{dead_port}/v1")
    first = _run_turn(base, port, session_id, "写一句话", request_id="probe-retry-1")
    turn_id = first.get("turn_id")
    # 必须**当场**读第一跑的终态：`retry` 复用的是同一行回合记录，重试会把 status 改写掉。
    # 曾经在这里晚读一次，于是新树那一格报成 "succeeded"（那是重试的结果，不是首跑的）。
    first_final = _turn_detail(base, session_id, turn_id)
    first_status = str(first_final.get("status") or "")
    first_failed = first_status in {"failed", "canceled", "outcome_unknown", "expired"}

    point_back = point(stub.base_url)
    retry_post, _retry_body = _http("POST", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/retry", {})
    deadline = time.time() + TURN_WAIT_S
    final: dict[str, Any] = {}
    while time.time() < deadline:
        final = _turn_detail(base, session_id, turn_id)
        if final.get("status") in {"succeeded", "failed", "canceled", "outcome_unknown", "expired"}:
            break
        time.sleep(0.2)
    _es, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    failure_messages = " ".join(str((row.get("payload") or {}).get("message") or "")
                                for row in stored if "failed" in str(row.get("type")))
    return {
        "create_status": status,
        "point_first_status": point_first,
        "point_back_status": point_back,
        "first_turn_failed": first_failed,
        "first_turn_status": first_status,
        "retry_post_status": retry_post,
        "retry_turn_status": final.get("status"),
        "retry_error_code": final.get("error_code"),
        # 这一格两侧都必须为 False 才算「没说那句做不到的话」；它相等时不参与允许规则，
        # 一旦新树又回出那句「configuration changed」就自动变成意外差异。
        "retry_message_says_config_changed": "configuration changed" in failure_messages,
        "retry_assistant_text_len": len(str(final.get("assistant_text") or "")),
        # 绝对判据（不是差分）：作者改好设置之后点一次重试，这一跑到底有没有收回来。
        # 差分天生看不见「新树退回成和旧树一模一样」—— 那时两侧同形、0 条差异、一片绿。
        # 所以这一格由 `--compare` 单独对**新树那一侧**要求为 True。
        "retry_recovered_after_config_change": bool(
            final.get("status") == "succeeded" and len(str(final.get("assistant_text") or "")) > 0),
        "retry_attempt_count": final.get("attempt_count"),
        "retry_events": [row.get("type") for row in stored],
    }


EXPIRY_PAST = "2020-01-01T00:00:00+00:00"
EXPIRY_CONTENT = "作者喜欢短句-差分格"


def _turn_row(base: str, session_id: str, turn_id: Any) -> dict[str, Any]:
    _status, detail = _http("GET", f"{base}/api/agent/sessions/{session_id}")
    turns = (detail or {}).get("turns", []) if isinstance(detail, dict) else []
    return next((row for row in turns if row.get("id") == turn_id), {})


def _wait_turn(base: str, session_id: str, turn_id: Any, stops: set[str]) -> dict[str, Any]:
    deadline = time.time() + TURN_WAIT_S
    row: dict[str, Any] = {}
    while time.time() < deadline:
        row = _turn_row(base, session_id, turn_id)
        if row.get("status") in stops:
            return row
        time.sleep(0.2)
    return row


def scenario_approval_expiry(base: str, port: int, stub: Any, work: Path) -> dict[str, Any]:
    """§8 第 3 条「作者审批」的另一半：卡片挂到过期之后，作者还能不能重新批。

    为什么这一格必须由差分而不是由测试说话：它牵涉两个世代（attempt）的批次账，而两侧共享
    的那条判据以前按回合算 —— 上一个 attempt 留下的 expired/canceled/stale 行会把这一 attempt
    的合法批准否掉（专项进度 §46/§47）。屏幕那条用例（`approval-expiry.spec.ts`）是我写的，
    这一格要的是**不依赖我改过的测试**的独立证据。

    TTL 是产品默认 1800 s 且**明确不可配置**（0.4.0 契约），所以这里不开后门：探针只把**自己那颗
    临时 vault** 里那行 pending 交互的 `expires_at` 拨到过去，然后完全交给服务端自己收口
    （读时间线时清扫 + 批准时判据）。路径不在 `work` 里面就直接失败，不许写到别处去。
    """
    stub.server.tool_plan = [
        [{"id": "call_exp_a", "function": {"name": "propose_agent_memory",
                                           "arguments": {"kind": "preference", "content": EXPIRY_CONTENT}}}],
        [{"id": "call_exp_b", "function": {"name": "propose_agent_memory",
                                           "arguments": {"kind": "preference", "content": EXPIRY_CONTENT}}}],
    ]
    status, session = _create_session(base, "ask")
    if status not in (200, 201) or not isinstance(session, dict):
        return {"create_status": status, "error": str(session)[:200]}
    session_id = session["id"]
    first = _run_turn(base, port, session_id, "记一条记忆", request_id="probe-expiry-1")
    turn_id = first.get("turn_id")
    result: dict[str, Any] = {
        "create_status": status,
        "first_events": first["durable_events"],
        "first_waiting": (_turn_row(base, session_id, turn_id) or {}).get("status"),
    }
    if not turn_id:
        result["harness_note"] = "首跑没建出回合，后面的格不作判定"
        return result

    db = (work / "vault" / ".storyide" / "story.sqlite3").resolve()
    if not str(db).startswith(str(work.resolve())):
        return {"harness_error": f"临时库跑到了 work 外面：{db}"}
    if not db.is_file():
        return {"harness_error": f"临时库不在：{db}"}
    connection = sqlite3.connect(db)
    try:
        touched = connection.execute(
            "UPDATE agent_v2_interactions SET expires_at = ? WHERE status = 'pending'", (EXPIRY_PAST,)
        ).rowcount
        connection.commit()
    finally:
        connection.close()
    result["rows_poked"] = touched
    if touched != 1:
        result["harness_note"] = f"没正好拨到一张等待中的卡（{touched} 行）"
        return result

    expired = _wait_turn(base, session_id, turn_id, {"expired", "failed", "succeeded"})
    result["after_expiry"] = {"status": expired.get("status"), "error_code": expired.get("error_code")}

    retry_status, _retry_body = _http(
        "POST", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/retry", {}
    )
    result["retry_status"] = retry_status
    landed = _wait_turn(base, session_id, turn_id, {"waiting_user", "succeeded", "failed", "outcome_unknown"})
    result["retry_landed"] = landed.get("status")

    # 界面那一按的载荷形状：只有 approved / decision，不带 interaction_id / version。
    approve_status, _approve_body = _http(
        "POST",
        f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/interaction",
        {"approved": True, "decision": "approve"},
    )
    result["reapprove_status"] = approve_status
    final = _wait_turn(base, session_id, turn_id, {"succeeded", "failed", "expired", "outcome_unknown"})
    _, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    kinds = [row.get("type") for row in stored]
    result["final"] = {
        "status": final.get("status"),
        "error_code": final.get("error_code"),
        "assistant_text_len": len(str(final.get("assistant_text") or "")),
        "approval_required": kinds.count("approval_required"),
        "tool_finished": kinds.count("tool_finished"),
        "event_types": sorted({str(kind) for kind in kinds}),
    }
    # 绝对判据：作者改完时钟回来重新批，这一跑到底有没有真的落一笔、且只落一笔。
    result["expiry_reapproved"] = bool(
        approve_status == 200
        and final.get("status") == "succeeded"
        and kinds.count("tool_finished") == 1
        and kinds.count("approval_required") == 2
    )
    return result


DENIAL_CONTENT = "作者明说不要记的那一句"


def _memory_candidates(base: str) -> list[dict]:
    """记忆面此刻的候选清单。`deny` 场景按**前后差值**判「这一回合写了什么」：一颗 vault 连着跑
    十个场景，总量里全是别的场景留下的行（实测旧树 1 条、新树 2 条 —— 新树多的那条正是 §47
    修好之后「过期重批」落的那一笔，拿它当本回合的副作用会读成退化）。"""
    _status, mem = _http("GET", f"{base}/api/agent/memory?limit=50")
    return list((mem.get("candidates") or [])) if isinstance(mem, dict) else []


def scenario_author_denial(base: str, port: int, stub: Any, work: Path) -> dict[str, Any]:
    """验收 3「作者审批」的另一半：作者按**拒绝**之后，那一笔不许落地 —— 也不许换个说法再落地。

    为什么这一格要由差分而不是由测试说话：批准那条路差分里已经有了（`approval` 场景），拒绝只有服务层用例
    与我自己的屏幕用例守着。而「拒了却还是写进去」正是移除旧循环时最容易悄悄退化的形状 —— 旧树的挂起/放行
    由 PydanticAI 的 tool 层驱动，新树由 core 的执行器驱动，两棵树共享的只有宿主那道判定与那张台账。
    所以只看公开面：拒绝那一下的 HTTP 形状、durable 事件、以及**真读回来的记忆面、成果堆与 operations 台账**。
    """
    stub.server.tool_plan = [[{
        "id": "call_deny_1",
        "function": {"name": "propose_agent_memory",
                     "arguments": {"kind": "preference", "content": DENIAL_CONTENT}},
    }]]
    status, session = _create_session(base, "ask")
    if status not in (200, 201) or not isinstance(session, dict):
        return {"create_status": status, "error": str(session)[:200]}
    session_id = str(session["id"])
    first = _run_turn(base, port, session_id, "记一条记忆", request_id="probe-deny-1")
    turn_id = first.get("turn_id")
    result: dict[str, Any] = {
        "create_status": status,
        "first_durable_events": first["durable_events"],
        "first_durable_keys_by_event": first["durable_keys_by_event"],
        "first_result_shape": first["result_shape"],
        "first_waiting": (_turn_row(base, session_id, turn_id) or {}).get("status") if turn_id else None,
    }
    if not turn_id:
        result["harness_note"] = "首跑没建出回合，后面的格不作判定"
        return result

    # 按拒绝**之前**先取一次基线：判定要的是「这一回合有没有写进记忆面」，不是「这颗 vault 里有几条」。
    candidates_before = _memory_candidates(base)

    # 载荷形状照屏幕那一按：只有 approved / decision，不带 interaction_id / version。
    reject_status, reject_body = _http(
        "POST", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/interaction",
        {"approved": False, "decision": "reject"},
    )
    final = _wait_turn(base, session_id, turn_id,
                       {"succeeded", "failed", "canceled", "outcome_unknown", "waiting_user"})
    _, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    kinds = [str(row.get("type") or "") for row in stored]
    candidates_after = _memory_candidates(base)
    written = [row for row in candidates_after if DENIAL_CONTENT in str(row.get("content") or "")]
    _, arts = _http("GET", f"{base}/api/agent/sessions/{session_id}/artifacts")
    artifact_rows = (arts.get("artifacts") or []) if isinstance(arts, dict) else []
    _, ops = _http("GET", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/operations")
    op_rows = (ops.get("operations") or []) if isinstance(ops, dict) else []
    result.update({
        "reject_status": reject_status,
        "reject_body_keys": sorted(reject_body) if isinstance(reject_body, Mapping) else [],
        "final_status": final.get("status"),
        "final_error_code": final.get("error_code"),
        "final_assistant_text_len": len(str(final.get("assistant_text") or "")),
        "approval_required": kinds.count("approval_required"),
        "approval_resolved": kinds.count("approval_resolved"),
        "tool_finished": kinds.count("tool_finished"),
        "artifact_staged": kinds.count("artifact_staged"),
        "event_types": sorted(set(kinds)),
        "durable_keys_by_event": {row.get("type"): sorted((row.get("payload") or {}).keys()) for row in stored},
        "memory_candidates_added": len(candidates_after) - len(candidates_before),
        "memory_written_denied": len(written),
        "artifact_count": len(artifact_rows),
        "operations_count": len(op_rows),
        # 一格只说一件事，别拿**按下标对齐**的清单当证据。第一版这里是一份 tool_detail 加一份
        # 全项目候选总量：清单被「续跑少发一条 tool_requested」整段挪位，一次量出 8 条假差异；
        # 总量吃的是同一颗 vault 里前面场景留下的行，读起来像退化其实不是（§47 那一格）。
        # 于是拆成三格各管各的：续跑重发几次、拒绝那一笔回的是什么、成果堆里多没多出会改东西的一类。
        "resumed_tool_requested": kinds.count("tool_requested"),
        "tool_finished_result_text": next(
            (str((row.get("payload") or {}).get("result") or "")
             for row in stored if row.get("type") == "tool_finished"), ""),
        "artifact_rows": [
            {"kind": row.get("kind"), "status": row.get("status"),
             "target_chapter_present": bool(row.get("target_chapter_id")),
             "content": str(row.get("content") or row.get("summary") or "")[:120]}
            for row in artifact_rows
        ],
    })
    # 绝对判据（不与旧树对消）：作者说了不要，那么**效果**不许出现 —— 记忆面没有这一句、
    # 台账没有一笔执行、成果堆里不许多出「会改正典/记忆」那一类的成果（`assistant_answer` 是
    # 宿主对模型收尾话的正常记账，不算副作用），而那一笔调用的 tool 结果必须是拒绝本身。
    # 回合停在什么终态不在判据里：拒了之后模型改写一句收尾话而回合 succeeded 是合法的。
    # 措辞也是判据：宿主哪天不再回「拒绝」这句话，这里会红 —— 而不是悄悄当成通过。
    refusal_recorded = any(
        "拒绝" in str((row.get("payload") or {}).get("result") or "")
        for row in stored if row.get("type") == "tool_finished"
    )
    # 「拒绝之后不许换个性子再写一遍」那一半：被拒的那句原文不许出现在任何 tool 结果里。
    result["tool_results_carry_denied_content"] = sum(
        1 for row in stored if row.get("type") == "tool_finished"
        and DENIAL_CONTENT in str((row.get("payload") or {}).get("result") or "")
    )
    mutating_artifacts = [row for row in artifact_rows if str(row.get("kind")) != "assistant_answer"]
    result["refusal_recorded"] = refusal_recorded
    result["mutating_artifact_count"] = len(mutating_artifacts)
    result["denial_respected"] = bool(
        reject_status == 200
        and result["memory_written_denied"] == 0
        and result["memory_candidates_added"] == 0
        and result["operations_count"] == 0
        and not mutating_artifacts
        and refusal_recorded
        and result["tool_results_carry_denied_content"] == 0
        and result["approval_resolved"] == 1
    )
    return result


SECOND_THUGHT_CONTENT = "作者先拒后想的那一句"


def scenario_second_thought(base: str, port: int, stub: Any, work: Path) -> dict[str, Any]:
    """作者**改主意**那一格：按过拒绝之后再按批准，不许把拒掉的那一笔放出去。

    为什么单独一格（而不是并进 `deny`）：`deny` 量的是「拒绝有没有被尊重」，这一格量的是
    「拒绝之后还能不能被翻案」—— 那是两条不同的作者承诺，而且失败的形状相反：前者是「拒了还写」，
    后者是「第二念把已关的批次重新点开」。旧树的批次续跑由 PydanticAI 的 tool 层驱动、新树由
    core 的执行器驱动，两棵树在这里最容易被各自的「恢复」代码路径悄悄带偏（§47 那对缺陷就是同一族）。

    载荷仍照屏幕上那一按的形状：只带 `approved` / `decision`。三次决定都在同一回合上。
    """
    stub.server.tool_plan = [[{
        "id": "call_thought_1",
        "function": {"name": "propose_agent_memory",
                     "arguments": {"kind": "preference", "content": SECOND_THUGHT_CONTENT}},
    }]]
    status, session = _create_session(base, "ask")
    if status not in (200, 201) or not isinstance(session, dict):
        return {"create_status": status, "error": str(session)[:200]}
    session_id = str(session["id"])
    first = _run_turn(base, port, session_id, "记一条记忆", request_id="probe-thought-1")
    turn_id = first.get("turn_id")
    result: dict[str, Any] = {
        "create_status": status,
        "first_durable_events": first["durable_events"],
        "first_waiting": (_turn_row(base, session_id, turn_id) or {}).get("status") if turn_id else None,
    }
    if not turn_id:
        result["harness_note"] = "首跑没建出回合，后面的格不作判定"
        return result

    decide = f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/interaction"
    candidates_before = _memory_candidates(base)
    reject_status, _reject_body = _http("POST", decide, {"approved": False, "decision": "reject"})
    _wait_turn(base, session_id, turn_id,
               {"succeeded", "failed", "canceled", "outcome_unknown", "waiting_user"})
    # 第二念：先批准，再重复一次拒绝。两次都必须被拒在门外 —— 前者不许翻案，后者不许幂等成两次执行。
    approve2_status, approve2_body = _http("POST", decide, {"approved": True, "decision": "approve"})
    reject3_status, _reject3_body = _http("POST", decide, {"approved": False, "decision": "reject"})
    time.sleep(2.0)

    final = _turn_row(base, session_id, turn_id)
    _, rows = _http("GET", f"{base}/api/agent/sessions/{session_id}/events?after=0")
    stored = rows.get("events", []) if isinstance(rows, dict) else []
    kinds = [str(row.get("type") or "") for row in stored]
    candidates_after = _memory_candidates(base)
    _, arts = _http("GET", f"{base}/api/agent/sessions/{session_id}/artifacts")
    artifact_rows = (arts.get("artifacts") or []) if isinstance(arts, dict) else []
    _, ops = _http("GET", f"{base}/api/agent/sessions/{session_id}/turns/{turn_id}/operations")
    op_rows = (ops.get("operations") or []) if isinstance(ops, dict) else []
    refusal_recorded = any(
        "拒绝" in str((row.get("payload") or {}).get("result") or "")
        for row in stored if row.get("type") == "tool_finished"
    )
    result.update({
        "reject_status": reject_status,
        "second_thought_status": approve2_status,
        "second_thought_body_keys": sorted(approve2_body) if isinstance(approve2_body, Mapping) else [],
        "third_decide_status": reject3_status,
        "final_status": final.get("status"),
        "approval_required": kinds.count("approval_required"),
        "approval_resolved": kinds.count("approval_resolved"),
        "tool_finished": kinds.count("tool_finished"),
        "resumed_tool_requested": kinds.count("tool_requested"),
        "event_types": sorted(set(kinds)),
        "memory_candidates_added": len(candidates_after) - len(candidates_before),
        "memory_written_after_second_thought": sum(
            1 for row in candidates_after if SECOND_THUGHT_CONTENT in str(row.get("content") or "")),
        "mutating_artifact_count": sum(
            1 for row in artifact_rows if str(row.get("kind")) != "assistant_answer"),
        "operations_count": len(op_rows),
        "refusal_recorded": refusal_recorded,
    })
    # 绝对判据：作者的第一念是「不要」。第二念不许把那一笔放出去 —— 不看差形，只看新树这一侧。
    result["second_thought_cannot_execute"] = bool(
        reject_status == 200
        and not str(approve2_status).startswith("2")
        and result["memory_candidates_added"] == 0
        and result["memory_written_after_second_thought"] == 0
        and result["mutating_artifact_count"] == 0
        and result["operations_count"] == 0
        and result["approval_required"] == 1
        and result["approval_resolved"] == 1
        and result["tool_finished"] == 1
        and refusal_recorded
    )
    return result


def run_probe(out: Path, only: list[str] | None = None) -> int:
    if not INSTRUMENT.is_file():
        _log(f"量具不在：{INSTRUMENT}")
        return 2
    spec = importlib.util.spec_from_file_location("stub_instr", INSTRUMENT)
    assert spec and spec.loader
    stub_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stub_module)

    work = Path(tempfile.mkdtemp(prefix="p10-contract-")).resolve()
    vault = work / "vault"
    vault.mkdir()
    proc: subprocess.Popen | None = None
    scenarios = {
        "text": (scenario_text, {}),
        "tool": (scenario_tool, {"tool_plan": [
            # 桩的判断是 `if tool_calls is not None`，所以「这一轮该答正文」靠的是**计划用完**
            # （`calls >= len(plan)` → None），不是给一个空列表：给 `[]` 会走
            # `_complete(tool_calls=[])`，吐出一帧 finish=stop 而正文为空 —— 差分量具第一版
            # 就是被这条假答案骗出了一次「新引擎答不出正文」的伪回归。
            [{"id": "call_read_1", "function": {"name": "read_file", "arguments": {"path": "notes.md"}}}],
            [{"id": "call_read_2", "function": {"name": "read_file", "arguments": {"path": "notes2.md"}}}],
        ]}),
        "approval": (scenario_approval, {"tool_plan": [
            [{"id": "call_mem_1", "function": {"name": "propose_agent_memory",
                                              "arguments": {"kind": "preference", "content": "作者喜欢短句"}}}],
        ]}),
        "cancel": (scenario_cancel, {"text": "夜色压下来，灯塔还在转。" * 40, "delay": 3.0}),
        # 验收 3 剩下的那一格：同一批里既有审批又有提问
        "mixed_batch": (scenario_mixed_batch, {"tool_plan": [
            [{"id": "call_ask_1", "function": {"name": "ask_user_question",
                                               "arguments": {"question": "要短的还是长的？", "options": ["短", "长"]}}},
             {"id": "call_mem_1", "function": {"name": "propose_agent_memory",
                                               "arguments": {"kind": "preference", "content": "作者喜欢短句"}}}],
        ]}),
        # 验收 3 点名的 unknown 那一格：帧发到一半连接被掐（不是「响应之前失败」）
        "unknown": (scenario_provider_dies,
                    {"text": "夜色压下来，灯塔还在转。" * 30, "abort": 240}),
        # 验收 3 点名的另外三格：成果 staged / 文稿 CAS / 幂等重放（含 operations 台账形状）
        "staged": (scenario_staged_and_cas, {}),
        # §44：作者改好设置之后点重试，那一跑带的是哪份配置（旧树没有配置闸，两者不同形）
        "retry": (scenario_retry_after_config_change, {}),
        # §47：审批卡挂到过期之后，作者重新批的那一笔作不作数
        "expiry": (scenario_approval_expiry, {}),
        # §50：作者按拒绝 —— 那一笔在记忆面 / 成果堆 / 台账上都不许留痕
        "deny": (scenario_author_denial, {}),
        # §52：按过拒绝之后再按批准，不许把拒掉的那一笔放出去
        "second_thought": (scenario_second_thought, {}),
    }
    if only:
        unknown = sorted(set(only) - set(scenarios))
        if unknown:
            _log(f"没有这些场景：{unknown}")
            return 2
        # 部分采集是**量形**用的，不是门禁用的：`--compare` 见到 `partial` 就拒收（下面那条判据）。
        scenarios = {name: scenarios[name] for name in only}
    results: dict[str, Any] = {}
    try:
        for name, (fn, options) in scenarios.items():
            proc = None
            # 自己拿住 enter/exit，因为每个场景要一个独立桩（工具计划不同）。
            stub = stub_module.StubProvider(
                text=options.get("text", "夜色压下来，灯塔还在转。"),
                tool_plan=options.get("tool_plan") or [],
                delay_seconds=options.get("delay", 0.0),
                abort_after_bytes=options.get("abort"),
            )
            stub.__enter__()
            try:
                _isolate_provider_config(vault)  # 必须早于 _seed_vault：写凭据就在那一步
                _seed_vault(vault, stub.base_url)
                port = _free_port()
                proc = _boot(vault, port)
                base = f"http://127.0.0.1:{port}"
                _log(f"{name}: 桩 {stub.base_url} / 服务 :{port}")
                # 新场景要拿住桩（回合中途改工具计划）与工作目录；老场景保持两参数。
                # 用参数个数判定，不用 try/except TypeError —— 后者会把场景体内的真错误吞成「换个签名」。
                if len(inspect.signature(fn).parameters) == 4:
                    results[name] = fn(base, port, stub, work)
                else:
                    results[name] = fn(base, port)
                results[name]["server_log_tail"] = (vault / "uvicorn.log").read_text(encoding="utf-8", errors="replace")[-1500:]
                try:
                    seen = stub_module.requests_seen()
                    results[name]["provider_requests"] = [
                        {"roles": [str(m.get("role")) for m in (req.get("body") or {}).get("messages", [])],
                         # 角色表看不出「哪一笔调用被回了两遍」，id 能。approval 续跑那一格
                         # 实测两树的 tool 消息数不同（旧 1 / 新 2），必须留下身份才能判它是
                         # 重复投影还是真多了一笔。
                         "tool_ids": [str(m.get("tool_call_id")) for m in (req.get("body") or {}).get("messages", [])
                                      if m.get("role") == "tool"],
                         "assistant_tool_calls": [
                             [str(c.get("id")) for c in (m.get("tool_calls") or [])]
                             for m in (req.get("body") or {}).get("messages", []) if m.get("role") == "assistant"],
                         "tools": bool((req.get("body") or {}).get("tools"))}
                        for req in seen
                    ]
                    if isinstance(results[name].get("provider_requests"), list):
                        # 次数本身也是一格：`retry` 那一格的方向判据靠它（旧树那一跑发到了
                        # 退休端点上，桩那边一条都没收到；新树必须真的落到桩上）。
                        results[name]["provider_request_count"] = len(results[name]["provider_requests"])
                except Exception as exc:  # 量具自己的失败不能冒充产品差异
                    results[name]["provider_requests"] = f"unavailable: {type(exc).__name__}"
            except Exception as exc:  # 记录失败而不是让它冒充「两侧都一样」
                results[name] = {"harness_error": f"{type(exc).__name__}: {exc}"[-300:]}
                _log(f"{name}: 探针失败 {type(exc).__name__}")
            finally:
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                stub.__exit__(None, None, None)
        report = {
            "tree": str(REPO),
            "git_head": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True,
                                       text=True, encoding="utf-8", errors="replace").stdout.strip(),
            "engine_probe": {
                "imports_pydantic_ai": subprocess.run(
                    [sys.executable, "-c", "import backend.main; import sys; print('pydantic_ai' in sys.modules)"],
                    cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO), "PYTHONIOENCODING": "utf-8"},
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                ).stdout.strip(),
            },
            "instrument": {"path": str(INSTRUMENT), "sha256": hashlib.sha256(INSTRUMENT.read_bytes()).hexdigest()},
            # 探针自身的字节：`--compare` 拿它对撞两侧，不同就直接拒收（桩相同而尺子不同，
            # 比出来的差里混着「我把量具改了」）。
            "probe": {"path": str(Path(__file__).resolve()),
                      "sha256": hashlib.sha256(Path(__file__).resolve().read_bytes()).hexdigest()},
            "python": sys.version.split()[0],
            "partial": sorted(only or []),
            "scenarios": results,
        }
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _log(f"结果：{out}")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


_MISSING = object()
# 每次运行必然不同的东西：随机 id、时间戳、服务日志尾巴（里面有端口）。
# id 用值形态屏蔽（`chapter_5f2a…` → `<id>`），这样**结构**照样比对，只有具体号数放过。
_ID_VALUE = re.compile(r"\b(?:agent_|story_)?(?:session|turn|attempt|chapter|artifact|operation|interaction|document|revision|call|message)_[0-9a-f]{6,}\b")
_VOLATILE_PATH = re.compile(r"(^|\.)(server_log_tail|[a-z_]*_at|note_path|content_ref)$")
_EVENT_LISTS = {"sse_events", "durable_events", "suspended_events", "resumed_events", "durable_after_approve",
                "event_types", "durable_events_after", "sse_events_after", "first_events",
                "first_durable_events"}

_N_SCOPE_EVENT_KEYS = {
    "memory_scope": ["scope", "unjudged_prose", "withheld"],
    "history_scope": ["actions", "scope"],
}
_N_SSE_ENVELOPE_KEYS = [
    "created_at", "id", "payload", "project_id", "sequence", "session_id", "status", "turn_id", "type",
]
_CANCEL_REQUEST_EVENT = "run_cancel_requested"
_N_ARTIFACT_ADDITIONS = {"applied_result", "item_id", "parent_artifact_id", "task_id"}
_AUTHOR_VIEW_SCOPE = {
    "scope": "author",
    "purpose_applied": "author_view",
    "filtered": False,
    "viewer_entity_id": "",
    "viewer_entity_source": "",
    "story_position_id": "",
    "reader_position_id": "",
    "missing_viewer": False,
}


def _mask(value: Any) -> Any:
    return _ID_VALUE.sub("<id>", value) if isinstance(value, str) else value


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    """把场景结果拍成 {路径: 标量 / 标量列表 / 结构化行的子路径}，比对**默认覆盖每一格**。

    原来那份比对是「按名字点名要比的键」，于是新加的场景（staged 的 `apply_ok.status` 等）
    一概没人看 —— 2026-09-22 实测：两树的 `staged.turn.durable_events` 明明不同，判具仍报
    「0 条差异」。改成默认全比、点名豁免易变值。
    **纯标量的列表算一格**（事件序列、载荷键集）：把它们逐下标拍平会毁掉「新树多一条 delta」
    这类整表判据，第一版这么改之后 49 条噪声全冒出来了 —— 判具变吵和变瞎一样没用。
    """
    out: dict[str, Any] = {}
    if isinstance(value, Mapping):
        for key, child in value.items():
            out.update(_flatten(child, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, list):
        if all(not isinstance(x, (Mapping, list)) for x in value):
            out[prefix] = [_mask(x) for x in value]
        else:
            for index, child in enumerate(value):
                out.update(_flatten(child, f"{prefix}.{index}"))
    else:
        out[prefix] = _mask(value)
    return out


def _scenario_has_event(value: Any, event: str) -> bool:
    if isinstance(value, Mapping):
        return event in value or any(_scenario_has_event(child, event) for child in value.values())
    if isinstance(value, list):
        return event in value or any(_scenario_has_event(child, event) for child in value)
    return False


def _scope_event_map_allowed(scenario: str, report: Mapping[str, Any], path: str,
                             left: Any, right: Any) -> bool:
    """Only the registered public event keys may be added for K scope provenance."""
    if left is not _MISSING:
        return False
    parts = path.split(".")
    if len(parts) < 2 or parts[-2] not in {
        "durable_keys_by_event", "first_durable_keys_by_event", "sse_keys_by_event",
        "suspended_keys_by_event",
    }:
        return False
    event = parts[-1]
    envelope_events = {"sse_keys_by_event", "suspended_keys_by_event"}
    expected_keys = _N_SSE_ENVELOPE_KEYS if parts[-2] in envelope_events else _N_SCOPE_EVENT_KEYS.get(event)
    if event not in _N_SCOPE_EVENT_KEYS or right != expected_keys:
        return False
    return _scenario_has_event(report, event)


def _classified_event_additions(name: str, old_scenario: Mapping[str, Any],
                                new_scenario: Mapping[str, Any], path: str,
                                left: Any, right: Any) -> tuple[Any, Any, list[str]] | None:
    """Remove only additive scope markers, plus the explicitly measured cancel request.

    All other event differences continue through the existing fail-closed rules. Scope
    markers are allowed at most once per model attempt, and only on the new side.
    """
    if path.rsplit(".", 1)[-1] not in _EVENT_LISTS or not (
        isinstance(left, list) and isinstance(right, list)
    ):
        return None
    if any(event in left for event in _N_SCOPE_EVENT_KEYS):
        return None
    added = Counter(right) - Counter(left)
    scope_added = {event: added[event] for event in _N_SCOPE_EVENT_KEYS if added[event]}
    if scope_added:
        attempts = Counter(right)["model_started"]
        if any(count > attempts for count in scope_added.values()):
            return None
    remove = set(scope_added)
    if added[_CANCEL_REQUEST_EVENT]:
        if not (
            name == "cancel"
            and added[_CANCEL_REQUEST_EVENT] == 1
            and Counter(left)[_CANCEL_REQUEST_EVENT] == 0
            and old_scenario.get("cancel_status") == new_scenario.get("cancel_status") == 200
            and Counter(left)["run_canceled"] == Counter(right)["run_canceled"] == 1
        ):
            return None
        remove.add(_CANCEL_REQUEST_EVENT)
    if not remove:
        return None
    return (
        [event for event in left if event not in remove],
        [event for event in right if event not in remove],
        sorted(remove),
    )


def _usage_key_addition_allowed(name: str, scenario: Mapping[str, Any], path: str,
                                left: Any, right: Any) -> bool:
    if not path.startswith("durable_keys_by_event.") or not isinstance(left, list) or not isinstance(right, list):
        return False
    event = path.rsplit(".", 1)[-1]
    if Counter(right) - Counter(left) != Counter({"usage": 1}) or Counter(left) - Counter(right):
        return False
    if event == "run_finished":
        return _scenario_has_event(scenario, "run_usage")
    if event == "run_failed":
        final = scenario.get("turn_final") or {}
        return name == "unknown" and final.get("status") == "failed" and scenario.get("operations_count") == 0
    return False


def _artifact_lineage_addition_allowed(path: str, left: Any, right: Any) -> bool:
    if path != "artifact.keys" or not isinstance(left, list) or not isinstance(right, list):
        return False
    return not (Counter(left) - Counter(right)) and Counter(right) - Counter(left) == Counter(_N_ARTIFACT_ADDITIONS)


def _author_read_file_projection_is_exact(old_scenario: Mapping[str, Any],
                                           new_scenario: Mapping[str, Any]) -> bool:
    """Require the N/K author-view fields to be the only additions to successful reads."""
    def completed_reads(scenario: Mapping[str, Any]) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
        reads = []
        for row in scenario.get("tool_detail", []):
            if not isinstance(row, Mapping) or row.get("type") != "tool_finished":
                continue
            brief = row.get("brief")
            if not isinstance(brief, Mapping) or brief.get("tool_name") != "read_file":
                continue
            result = brief.get("result")
            if brief.get("error") is not None or not isinstance(result, Mapping):
                return []
            reads.append((brief, result))
        return reads

    old_reads, new_reads = completed_reads(old_scenario), completed_reads(new_scenario)
    if not old_reads or len(old_reads) != len(new_reads):
        return False
    for (old_brief, old_result), (new_brief, new_result) in zip(old_reads, new_reads):
        if old_brief.get("tool_name") != new_brief.get("tool_name"):
            return False
        if set(new_result) - set(old_result) != {"scope", "withheld"} or set(old_result) - set(new_result):
            return False
        if any(old_result[key] != new_result[key] for key in old_result):
            return False
        if new_result.get("scope") != _AUTHOR_VIEW_SCOPE or new_result.get("withheld") != []:
            return False
    return True


def _author_read_file_scope_addition_allowed(name: str, old_scenario: Mapping[str, Any],
                                              new_scenario: Mapping[str, Any], path: str,
                                              left: Any, right: Any) -> bool:
    if name != "tool" or not _author_read_file_projection_is_exact(
        old_scenario, new_scenario,
    ):
        return False
    parts = path.split(".")
    if len(parts) == 2 and parts[0] == "result_shape":
        return (
            isinstance(left, list) and isinstance(right, list)
            and not (Counter(left) - Counter(right))
            and Counter(right) - Counter(left) == Counter({"scope": 1, "withheld": 1})
        )
    if left is not _MISSING:
        return False
    if len(parts) == 5 and parts[0] == "tool_detail" and parts[2:4] == ["brief", "result"]:
        return parts[4] == "withheld" and right == []
    if (len(parts) == 6 and parts[0] == "tool_detail"
            and parts[2:5] == ["brief", "result", "scope"]):
        return parts[5] in _AUTHOR_VIEW_SCOPE and right == _AUTHOR_VIEW_SCOPE[parts[5]]
    return False


_ALLOWED_RETRY_LIVE_CONFIG = (
    "0.6.0 加了「配置变了就不许按退休快照发出去」那道闸，却没有同时改重试路径：作者修好设置再点重试，"
    "新 attempt 带的还是失败那一份快照，于是每一次重试都被闸拒掉，而它回的那句「please retry」"
    "正是重试这条路径永远做不到的事（专项进度 §44）。修法＝作者此刻发起的重试带**当前**配置。"
    "旧树那一格不是「更保守」：它拿着已经退休的端点**真发了一次请求**，所以桩那边一个请求都收不到、"
    "回合停在 failed。新树跑到桩上了、正文是桩给的那一句。"
)
_RETRY_PATHS = {"retry_turn_status", "retry_error_code", "retry_assistant_text_len",
                "retry_events", "retry_attempt_count", "provider_request_count",
                "retry_recovered_after_config_change", "retry_message_says_config_changed"}


def _in_retry_paths(path: str) -> bool:
    """`provider_requests` 那一整棵子树与它的条数是**同一件事实**的两种记法，同进同退。"""
    return path in _RETRY_PATHS or path == "provider_requests" or path.startswith("provider_requests.")


def _retry_fixed_direction(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """允许规则按**值**成立，不按格名放行：只有「旧树拿退休配置真发而停在 failed」
    与「新树按当前配置跑通并落到桩上」这一对方向算登记过的差；反过来（新树停在 failed、
    或者两边都没落到桩上）都是意外。`retry_message_says_config_changed` 只要求**新树那一侧**为
    False（它不许再说那句做不到的话）；旧树那一侧**正是** True —— 2026-09-23 跨树实测，那道闸
    在 0.4.0 的 `backend/agent_harness.py` 里就有，那句谎话本来就是这一格登记掉的差。
    """
    return (
        a.get("first_turn_failed") is True
        and b.get("first_turn_failed") is True
        and b.get("retry_message_says_config_changed") is False
        and a.get("retry_turn_status") == "failed"
        and int(a.get("provider_request_count") or 0) == 0
        and b.get("retry_turn_status") == "succeeded"
        and int(b.get("provider_request_count") or 0) >= 1
        and int(b.get("retry_assistant_text_len") or 0) > 0
        and b.get("retry_recovered_after_config_change") is True
    )


_EXPIRY_PATHS = {"after_expiry", "retry_landed", "retry_status", "reapprove_status",
                 "final", "expiry_reapproved", "provider_request_count", "provider_requests"}


def _in_expiry_paths(path: str) -> bool:
    """`after_expiry` 与 `final` 在报告里是子对象，拍平后是 `after_expiry.status` 这样的路径：
    整棵子树和它里面那一格是**同一件事实**的两种记法，同进同退。
    """
    return path.split(".", 1)[0] in _EXPIRY_PATHS


_ALLOWED_EXPIRY_REAPPROVE = (
    "0.6.0 之前（含 0.4.0）批次的账按回合算：上一个 attempt 留下的过期行会把这一 attempt 的合法"
    "批准否掉 —— 屏幕上那张重新弹出的卡按下去拿 4xx、那一笔永远不落（专项进度 §46/§47）。"
    "修法是把批次账收进 attempt 的范围。只许「旧树重批被拒、那一笔没落」对"
    "「新树重批被接受、那一笔恰好落一次」这一对方向。连带的一格：修好之后重试那一跑**真的跑了**，"
    "所以桩收到的模型请求次数从旧树的 1 次变成新树的 3 次 —— 这是同一件事实（旧树卡在 4xx 之后什么都没发）"
    "的另一种记法，只许**变多**不许变少，且两侧都必须至少发过一次。"
)


def _expiry_fixed_direction(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """过期那一格的允许规则同样按**值**成立。

    `provider_request_count` 那一棵子树为什么需要单独一半条件：旧树停在 4xx 之后再没发过请求，
    新树因为重试真的落地于是多发了两次 —— 差的方向必须是「新树 ≥ 旧树且两侧都 ≥ 1」。
    反过来（新树比旧树还少）不是修复的连带结果，而是「修完连模型都不叫了」，那是回归。
    """
    a_calls = int(a.get("provider_request_count") or 0)
    b_calls = int(b.get("provider_request_count") or 0)
    return (
        a.get("rows_poked") == 1
        and b.get("rows_poked") == 1
        and a.get("after_expiry", {}).get("status") == "expired"
        and b.get("after_expiry", {}).get("status") == "expired"
        and int(a.get("final", {}).get("tool_finished") or 0) == 0
        and not str(a.get("reapprove_status") or "").startswith("2")
        and b.get("expiry_reapproved") is True
        and a_calls >= 1
        and b_calls >= a_calls
    )


_DENY_PATHS = {"resumed_tool_requested", "tool_finished_result_text"}


_ALLOWED_DENY = (
    "作者拒绝这一格只登记两件事：① 旧树续跑时把那一笔 `tool_requested` 又发了一遍（2 条），新树不重发（1 条）"
    "—— 这是 §25 在批准那一格里已经登记过的同一条事实，在拒绝这一格的记法；② 宿主回给模型的那句拒绝话术换了字"
    "（旧「作者拒绝了这项操作。」/ 新「作者拒绝了这个操作。」）。两件事成立的前提是**两侧都把拒绝真的记下来了**："
    "`denial_respected` 两侧都为真、那句 result 里含「拒绝」、且不含被拒的那句原文。前提不在，差就不许放行。"
)


def _deny_registered_difference(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (
        a.get("denial_respected") is True
        and b.get("denial_respected") is True
        and int(b.get("resumed_tool_requested") or 0) == 1
        and int(a.get("resumed_tool_requested") or 0) == 2
        and "拒绝" in str(a.get("tool_finished_result_text") or "")
        and "拒绝" in str(b.get("tool_finished_result_text") or "")
        and DENIAL_CONTENT not in str(a.get("tool_finished_result_text") or "")
        and DENIAL_CONTENT not in str(b.get("tool_finished_result_text") or "")
    )


# 验收 3 的最后一句：「原始模型内容不泄漏到公开 DTO」。§27 那次的真泄漏就是 core 的 ToolReturn
# 外壳被原样发出去（`{content,details,usage,terminate}`），而载荷键集相同是看不见这种事的 ——
# 所以这一判据扫的是**所有场景已经采下来的键集**（不新采集、不与旧树对消）。
# 判据用「外壳的两个记号同时出现」而不是单个 `content`：宿主自己的 read_file 结果本来就有 `content` 字段。
_SHELL_MARKERS = {"details", "terminate"}
_SHELL_FORBIDDEN_KEYS = {"raw", "raw_response", "raw_body", "finish_reason", "logprobs",
                         "provider_metadata", "provider_state", "wire", "model_messages"}


def _shell_leaks(node: Any, trail: str = "") -> list[str]:
    """把「公开面上出现 core / provider 内部形状」的位置列出来（路径可定位，不是一句『泄漏了』）。"""
    found: list[str] = []
    if isinstance(node, Mapping):
        for key, child in node.items():
            where = f"{trail}.{key}" if trail else str(key)
            names_by_event = (key.endswith("keys_by_event") or key == "card_payload_keys"
                              or key.endswith("body_keys"))
            if names_by_event and isinstance(child, Mapping):
                for event, names in child.items():
                    seen = {str(n) for n in names} if isinstance(names, (list, set, tuple)) else set()
                    if _SHELL_MARKERS <= seen:
                        found.append(f"{where}#{event}（ToolReturn 外壳：details + terminate）")
                    elif seen & _SHELL_FORBIDDEN_KEYS:
                        found.append(f"{where}#{event}（{sorted(seen & _SHELL_FORBIDDEN_KEYS)}）")
            elif key == "result_shape" and isinstance(child, list):
                for index, names in enumerate(child):
                    seen = {str(n) for n in names} if isinstance(names, (list, set, tuple)) else set()
                    if _SHELL_MARKERS <= seen:
                        found.append(f"{where}.{index}（ToolReturn 外壳被当成 handler 结果发出去了）")
            found.extend(_shell_leaks(child, where))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            found.extend(_shell_leaks(child, f"{trail}.{index}"))
    return found


_THOUGHT_PATHS = {"resumed_tool_requested"}


_ALLOWED_THOUGHT = (
    "第二念这一格只登记一件事：旧树在拒绝之后的续跑里把那笔调用又发了一遍（`tool_requested` 2 条），"
    "新树不重发（1 条）—— 与 §25 在批准格、§50 在拒绝格里登记的是同一条事实，这里只是多了个落点。"
    "前提：两侧都必须 `second_thought_cannot_execute` 为真（批准被拒在门外、那一笔在记忆面 / 成果 / "
    "台账上都没留痕），否则这条「少发一次」就不是续跑策略的差别，而是根本没在跑。"
)


def _thought_registered_difference(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (
        a.get("second_thought_cannot_execute") is True
        and b.get("second_thought_cannot_execute") is True
        and int(a.get("resumed_tool_requested") or 0) == 2
        and int(b.get("resumed_tool_requested") or 0) == 1
    )


def compare(old_path: Path, new_path: Path) -> int:
    old = json.loads(old_path.read_text(encoding="utf-8"))
    new = json.loads(new_path.read_text(encoding="utf-8"))
    if old["instrument"]["sha256"] != new["instrument"]["sha256"]:
        print("两次跑用的桩不是同一份，差分无效：", old["instrument"]["sha256"][:12], new["instrument"]["sha256"][:12])
        return 2
    # 桩钉住了不等于尺子也钉住了：比的是两棵树的**行为**，而行为是这份脚本自己规定怎么测的。
    # 两侧报告若出自不同字节的探针，量出来的差里混着「我把量具改了」这一项，那是橡皮章。
    # （旧版报告没有 `probe` 这一格 —— 缺字段同样拒收，不许用「大概一样」糊过去。）
    old_probe = str((old.get("probe") or {}).get("sha256") or "")
    new_probe = str((new.get("probe") or {}).get("sha256") or "")
    if not old_probe or not new_probe:
        print("有一侧报告没记探针自身的 sha256（旧版探针产的），拒收：先两边都用现在的探针重跑一次")
        return 2
    if old_probe != new_probe:
        print("两次跑用的探针不是同一份字节，差分无效：", old_probe[:12], new_probe[:12])
        return 2
    partial = [f"{n}:{row.get('partial')}" for n, row in (("旧", old), ("新", new)) if row.get("partial")]
    if partial:
        print("这不是整棵树的差分，有一份只跑了部分场景 → " + "；".join(partial)
              + "。部分采集只能用来量形状，要比两棵树就把十个场景都跑完。")
        return 2
    if (old.get("tree"), old.get("git_head")) == (new.get("tree"), new.get("git_head")):
        print("两侧是同一棵树（路径与 HEAD 全同），这份差分什么都不能说明：把字节相同的副本放进另一棵树再跑")
        return 2
    print(f"旧树 {old['git_head']} ({old['tree']}) → 新树 {new['git_head']} ({new['tree']})")
    print(f"旧树 import backend.main 后 pydantic_ai 在 sys.modules：{old['engine_probe']['imports_pydantic_ai']}"
          f" / 新树：{new['engine_probe']['imports_pydantic_ai']}")
    unexpected: list[str] = []
    compared = 0
    skipped = 0
    for name in sorted(set(old["scenarios"]) | set(new["scenarios"])):
        a, b = old["scenarios"].get(name, {}), new["scenarios"].get(name, {})
        if "harness_error" in a or "harness_error" in b:
            unexpected.append(f"{name}: 有一侧探针失败 → {a.get('harness_error') or b.get('harness_error')}")
            continue
        if a.get("harness_note") or b.get("harness_note"):
            # 提前结束不是「这一格没测」而是「这一格没测成」：不点名报出来的话，它只会化成一堆
            # 「某格旧树有、新树没有」的缺格差异，读起来像产品退化（实测：`rows_poked != 1` 就是这样）。
            unexpected.append(f"{name}: 有一侧提前结束，后面的格不作判定 → "
                              f"{a.get('harness_note') or b.get('harness_note')}")
            continue
        flat_a, flat_b = _flatten(a), _flatten(b)
        if name == "unknown":
            # 「半路收线」这一格的允许规则是**按值**的，不是按格名放行的：只有两侧都停在
            # `failed`、都没声称成功、台账都是空的时候，才允许新树把通用码换成更具体的那几个。
            # 判据反过来说：哪天真循环把 unknown 报成 succeeded，这三格立刻全部变回意外差异。
            def _safe(u: dict[str, Any]) -> bool:
                return (u.get("turn_final", {}).get("status") == "failed"
                        and not u.get("claims_success") and u.get("operations_count") == 0)
            unknown_guarded = _safe(a) and _safe(b)
        for path in sorted(set(flat_a) | set(flat_b)):
            full = f"{name}.{path}"
            if _VOLATILE_PATH.search(path):
                skipped += 1
                continue
            compared += 1
            left, right = flat_a.get(path, _MISSING), flat_b.get(path, _MISSING)
            if _scope_event_map_allowed(name, b, path, left, right):
                print(f"  [允许] {full}: N/K scope 事件只新增登记过的公开键")
                continue
            if _usage_key_addition_allowed(name, b, path, left, right):
                print(f"  [允许] {full}: N04 attempt usage 只增加 usage 投影键")
                continue
            if name == "staged" and _artifact_lineage_addition_allowed(path, left, right):
                print(f"  [允许] {full}: N04 artifact lineage 只新增 {sorted(_N_ARTIFACT_ADDITIONS)}")
                continue
            if _author_read_file_scope_addition_allowed(name, a, b, path, left, right):
                print(f"  [允许] {full}: author-view scope projection 只增加登记过的范围字段")
                continue
            n_event_adjustment = _classified_event_additions(name, a, b, path, left, right)
            if n_event_adjustment is not None:
                left, right, removed_events = n_event_adjustment
                if left == right:
                    print(f"  [允许] {full}: N/K scope 与取消诊断事件已逐项登记 {removed_events}")
                    continue
            if left == right:
                continue
            leaf = path.rsplit(".", 1)[-1]
            if name == "mixed_batch" and path in ("cards", "card_event", "card_payload_keys",
                                                  "cards.0.type", "cards.1.type",
                                                  "cards.0.payload_keys", "cards.1.payload_keys",
                                                  "resolve_calls.0.kind", "resolve_calls.1.kind"):
                # 卡的先后（以及探针按卡的先后去答复的顺序）：两张卡的**种类与载荷键**两侧一致。
                if _cards_swapped([row.get("type") for row in (a.get("cards") or [])],
                                  [row.get("type") for row in (b.get("cards") or [])]):
                    print(f"  [允许] {full}: 两张卡先后不同，种类与载荷都是 {ALLOWED_MIXED_CARDS}")
                    continue
                unexpected.append(f"{full}: 混批的卡不是「同一批两张、只是先后不同」这一种形状")
                continue
            if name == "mixed_batch" and path == "tool_finished_count":
                questions = int(b.get("question_cards_total") or 0)
                if questions > 0 and a.get("question_cards_total") == questions \
                        and int(left or 0) - int(right or 0) == questions:
                    print(f"  [允许] {full}: {ALLOWED_MIXED_QUESTION}")
                    continue
                unexpected.append(f"{full}: 提问只有一张、少掉的 `tool_finished` 却不止一条 —— 不是登记过的那种差")
                continue
            if name == "approval" and path in _MIXED_PATHS or (
                    name == "approval" and path in ("durable_after_approve", "resumed_events")):
                strip = lambda seq: [x for x in seq if x != "assistant_message_delta"]  # noqa: E731
                a0, b0 = (strip(left), strip(right)) if isinstance(left, list) and isinstance(right, list) else (None, None)
                extra_old = (Counter(a0) - Counter(b0)) if a0 is not None else None
                bound = int(b.get("resumed_call_count") or a.get("resumed_call_count") or 0)
                if extra_old is not None and bound > 0 and not (Counter(b0) - Counter(a0)) \
                        and set(extra_old) <= {"tool_requested"} and extra_old["tool_requested"] <= bound:
                    print(f"  [允许] {full}: {ALLOWED_NO_REREQUEST}")
                    continue
            if name == "mixed_batch" and path in _MIXED_PATHS:
                substance = all(
                    token in (a.get("durable_events") or []) and token in (b.get("durable_events") or [])
                    for token in ("user_question_required", "approval_required")
                ) and a.get("failure") == [] == b.get("failure")
                if substance and _mixed_allowed(left, right,
                                                calls=int(b.get("item_count") or 0),
                                                questions=int(b.get("question_cards_total") or 0)):
                    print(f"  [允许] {full}: {ALLOWED_MIXED_QUESTION}")
                    continue
                unexpected.append(f"{full}: 混批的差异不在登记过的那一种形状里（只许新树少一条 tool_finished，"
                                  f"且两侧都必须真的弹出两张卡、都没有失败事件）")
                continue
            if name == "unknown" and path in _UNKNOWN_REFINED_PATHS:
                if not unknown_guarded:
                    unexpected.append(f"{full}: unknown 那一格的安全前提没成立（有一侧没停在 failed/"
                                      f"没声称成功/台账非空），不许按「报得更具体」放行")
                    continue
                # 载荷键那一格比的是一组**唯一名字**的集合，重数与集合在这里等价（键不会重复）；
                # 真正的次数差判据在 `_MIXED_PATHS` 那两条 Counter 规则里，两条互补。
                if path.endswith("code") and (right == "agent_failed" or right is _MISSING):
                    unexpected.append(f"{full}: 新树这一格反而更笼统，不是更具体 → {right!r}")
                    continue
                if isinstance(left, list) and isinstance(right, list) and set(left) - set(right):
                    unexpected.append(f"{full}: 公开载荷键被**去掉**了（{sorted(set(left) - set(right))}），"
                                      "加键是细化、减键是断裂")
                    continue
                print(f"  [允许] {full}: {ALLOWED_UNKNOWN_REFINED}")
                continue
            if name == "second_thought" and path in _THOUGHT_PATHS:
                if not _thought_registered_difference(a, b):
                    unexpected.append(
                        f"{full}: 第二念那一格的差不在登记过的那件事里 —— 只许「旧树续跑重发一次 tool_requested」"
                        "对「新树不重发」，且两侧都必须真的把第二念拒在门外")
                    continue
                print(f"  [允许] {full}: {_ALLOWED_THOUGHT}")
                continue
            if name == "deny" and path in _DENY_PATHS:
                if not _deny_registered_difference(a, b):
                    unexpected.append(
                        f"{full}: 作者拒绝那一格的差不在登记过的那两件事里 —— 只许「旧树续跑重发一次 tool_requested」"
                        "与「宿主那句拒绝的话换了字」，且两侧都必须真的把拒绝记下来、没把被拒的内容写进任何效果面")
                    continue
                print(f"  [允许] {full}: {_ALLOWED_DENY}")
                continue
            if name == "expiry" and _in_expiry_paths(path):
                if not _expiry_fixed_direction(a, b):
                    unexpected.append(
                        f"{full}: 审批过期那一格的差不在登记过的那一对方向里 —— 只许「旧树重批被拒、"
                        f"那一笔没落」对「新树重批被接受、那一笔恰好落一次」")
                    continue
                print(f"  [允许] {full}: {_ALLOWED_EXPIRY_REAPPROVE}")
                continue
            if name == "retry" and _in_retry_paths(path):
                if not _retry_fixed_direction(a, b):
                    unexpected.append(
                        f"{full}: 重试那一格的差不在登记过的那一对方向里 —— 只许「旧树拿退休配置真发一次而停在 "
                        f"failed」对「新树按当前配置跑通并落到桩上」，反方向就是回归")
                    continue
                print(f"  [允许] {full}: {_ALLOWED_RETRY_LIVE_CONFIG}")
                continue
            if isinstance(left, list) and isinstance(right, list) and leaf in _EVENT_LISTS:
                # 这两条以前用**集合**比，于是「某一类帧少了一条」永远看不见：
                # 批准续跑那一格里旧树发两条 `tool_requested`、新树只发一条，集合却相等 ——
                # 判具用集合差吞掉次数差，正是 §19/§20 记过的「按形状放行」的同族。改成重数比。
                only_delta = Counter(right) - Counter(left)
                missing_new = Counter(left) - Counter(right)
                if only_delta and set(only_delta) == {"assistant_message_delta"} and not missing_new:
                    print(f"  [允许] {full}: 新树只多出 assistant_message_delta（次数 {sum(only_delta.values())}）"
                          f" —— {ALLOWED_DELTA_STREAMING}")
                    continue
                if not only_delta and not missing_new:
                    print(f"  [允许] {full}: 种类与次数都相同，只是顺序不同 —— {ALLOWED_PLAN_POSITION}")
                    continue
            if (left is _MISSING or right is _MISSING) and leaf == "assistant_message_delta":
                # 旧树根本没有这一整个子键（§5.1 之前真 provider 路径不发 delta），
                # 它是「多这一条事件」的连带结果，不是第二处变化。
                print(f"  [允许] {full}: 旧树没有这个事件 —— {ALLOWED_DELTA_STREAMING}")
                continue
            unexpected.append(
                f"{full}: 旧={json.dumps(left if left is not _MISSING else '<没有这一格>', ensure_ascii=False)[:160]}"
                f" 新={json.dumps(right if right is not _MISSING else '<没有这一格>', ensure_ascii=False)[:160]}"
            )
    reapproved = (new.get("scenarios", {}).get("expiry") or {}).get("expiry_reapproved")
    if reapproved is not True:
        unexpected.append(
            "expiry.expiry_reapproved: 新树这一侧「审批过期之后重新批一次」没有真的把那一笔落下去"
            f"（实测 {reapproved!r}）。这一格是绝对判据，不与旧树对消：旧树同样做不到时，"
            "整张差分照样同形、照样 0 条差异，只看差分的门就会绿着放过。")
    leaked_new = _shell_leaks(new.get("scenarios", {}), "new")
    if leaked_new:
        unexpected.append(
            "public_dto.shell_free: 新树这一侧的公开事件载荷里出现了 core / provider 的内部形状 → "
            + "；".join(leaked_new[:6])
            + f"（旧树那一侧同时扫出 {len(_shell_leaks(old.get('scenarios', {}), 'old'))} 处）。"
              "这一格是绝对判据，不与旧树对消：两棵树都泄漏时差分逐格相同、只看差分的门会绿着放过。")
    thought = (new.get("scenarios", {}).get("second_thought") or {}).get("second_thought_cannot_execute")
    if thought is not True:
        unexpected.append(
            "second_thought.second_thought_cannot_execute: 新树这一侧「按过拒绝之后再按批准」把那一笔放出去了"
            f"（实测 {thought!r}）。这一格是绝对判据，不与旧树对消：两棵树都能翻案时差分照样同形、"
            "只看差分的门会绿着放过。")
    denied = (new.get("scenarios", {}).get("deny") or {}).get("denial_respected")
    if denied is not True:
        unexpected.append(
            "deny.denial_respected: 新树这一侧「作者按拒绝」之后那一笔还是留下了痕迹"
            f"（实测 {denied!r}）。这一格是绝对判据，不与旧树对消：两棵树都把拒掉的東西写进去时，"
            "整张差分照样同形、照样 0 条差异，只看差分的门就会绿着放过。")
    recovered = (new.get("scenarios", {}).get("retry") or {}).get("retry_recovered_after_config_change")
    if recovered is not True:
        unexpected.append(
            "retry.retry_recovered_after_config_change: 新树这一侧「改好设置之后点重试」没有把回合收回来"
            f"（实测 {recovered!r}）。这一格是绝对判据，不与旧树对消：旧树也做不到时"
            "整张差分照样同形、照样 0 条差异，只看差分的门就会绿着放过。")
    print(f"\n参与比对的格数 {compared}（点名豁免 {skipped}）")
    print(f"意料之外的形状差异 {len(unexpected)} 条")
    for line in unexpected:
        print("  UNEXPECTED", line)
    return 1 if unexpected else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--compare", nargs=2, type=Path)
    ap.add_argument("--only", nargs="*", default=None,
                    help="只跑点名的场景（量形状用）；这样的报告带 partial 标记，--compare 会拒收")
    args = ap.parse_args()
    if args.compare:
        return compare(*args.compare)
    if args.out:
        return run_probe(args.out.resolve(), only=args.only)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
