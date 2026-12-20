"""验收 3 里「旧数据恢复不退化」那一格：旧引擎留下的库，换引擎之后还读得回来、也续得上去。

为什么再开一把量具而不是加一条单测：P09 那批用例（`migrate_sessions` 吃 6 份真实库快照、
两遍迁移逐字节等价、端到端续跑）用的都是**我改过的测试文件**。这一格要的是一条不依赖它们的
证据：**旧树亲自写一份库，两棵树各自打开同一份库**，比的是作者看得见的事实 —— 会话还在、
历史还在、挂在半路的审批卡还弹得出来，批准之后只落一次。

    # 旧树（640cfb4 那棵树）造库：
    cd /tmp/p10-old-tree && <old-tree>/.venv/bin/python \
        scripts/p10_legacy_vault_proof.py --seed /tmp/legacy-vault
    # 两棵树各自读同一份库（读之前复制，绝不拿原库做迁移）：
    ... --read /tmp/legacy-vault --out /tmp/legacy-read-old.json     # 旧树
    ... --read /tmp/legacy-vault --out /tmp/legacy-read-new.json     # 现树
    # 比对（复用差分量具那套「默认全比 + 点名豁免易变值」）：
    .venv/bin/python scripts/p10_legacy_vault_proof.py --compare /tmp/legacy-read-old.json /tmp/legacy-read-new.json

退出码：0 = 差异都在登记过的规则内 / 1 = 有意料之外的差别 / 2 = 输入不可用**或这趟差分根本不成立**。
2 里那三种「不成立」是伪造比较器时补的（专项进度 §32）：两侧 reader 是同一棵树（0.6.0 整个还在
版本库外，两棵树的 `git rev-parse HEAD` 是同一条，只有仓库路径分得出读者）、旧侧不是造库那棵树
（它没资格当「旧数据」的基线）、两侧 `conditions` 不一致（含库身份 `seed` 那一块：端口与两个会话
id 来自同一份种子清单才算读了同一份库）。允许规则按**重数**判，不按集合 —— 集合看不见「批准续跑时
旧树重发一次 `tool_requested`」这类次数差，而它正是这一格实测到的差异之一。
`data/.storyide/` 不在射程内：本脚本只读写它自己 mkdtemp 出来的目录与 `--seed` 指定的目录。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


SCRIPTS = Path(__file__).resolve().parent
PROBE_PATH = SCRIPTS / "p10_engine_contract_probe.py"


def _probe() -> Any:
    spec = importlib.util.spec_from_file_location("contract_probe_for_legacy", PROBE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _stub_module(probe: Any) -> Any:
    spec = importlib.util.spec_from_file_location("stub_openai_for_legacy", probe.REPO / "tests/stub_openai_server.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


MEMORY_PLAN = [[{"id": "call_legacy_mem", "function": {"name": "propose_agent_memory",
                 "arguments": {"kind": "preference", "content": "作者喜欢短句"}}}]]
STUB_TEXT = "夜色压下来，灯塔还在转。"
# 续跑只回正文、不再要工具：两棵树才站在同一件事实上（旧树会弹第二张卡，那测的是对畸形输入
# 的不同反应，不是「旧数据能不能续跑」）。
RESUME_PLAN: list = []


def seed(vault: Path) -> int:
    """用**旧那棵树**造一份「切换之前留下的库」：一张挂着等批准的卡 + 一个正常跑完的会话。"""
    probe = _probe()
    stubs = _stub_module(probe)
    vault.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="legacy-seed-"))
    live = work / "vault"
    live.mkdir()
    provider_port = probe._free_port()      # 库里记的就是这条线；读侧必须原样重开
    stub = stubs.StubProvider(text=STUB_TEXT, tool_plan=MEMORY_PLAN,
                              delay_seconds=0.0, port=provider_port)
    stub.__enter__()
    proc: subprocess.Popen | None = None
    try:
        probe._isolate_provider_config(live)
        probe._seed_vault(live, stub.base_url)
        port = probe._free_port()
        proc = probe._boot(live, port)
        base = f"http://127.0.0.1:{port}"
        pend_status, pend = probe._http("POST", f"{base}/api/agent/sessions", {"authorization_mode": "ask"})
        done_status, done = probe._http("POST", f"{base}/api/agent/sessions", {"authorization_mode": "auto"})
        pend_id, done_id = pend["id"], done["id"]

        reader = probe._SseCollector(port, f"/api/agent/sessions/{pend_id}/events/stream?after=0").start()
        time.sleep(0.3)
        post_status, body = probe._http("POST", f"{base}/api/agent/sessions/{pend_id}/messages",
                                        {"request_id": "legacy-seed-pending", "content": "记一条记忆"})
        reader.wait_quiet()
        reader.stop()
        turn_id = body.get("turn", {}).get("id") if isinstance(body, dict) else None

        reader2 = probe._SseCollector(port, f"/api/agent/sessions/{done_id}/events/stream?after=0").start()
        time.sleep(0.3)
        probe._http("POST", f"{base}/api/agent/sessions/{done_id}/messages",
                    {"request_id": "legacy-seed-quiet", "content": "说一句话"})
        reader2.wait_quiet()
        reader2.stop()

        _, pend_events = probe._http("GET", f"{base}/api/agent/sessions/{pend_id}/events?after=0")
        _, done_events = probe._http("GET", f"{base}/api/agent/sessions/{done_id}/events?after=0")
        stored_p = (pend_events or {}).get("events", [])
        stored_d = (done_events or {}).get("events", [])
        manifest = {
            "seeded_by": str(probe.REPO),
            "seeded_head": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(probe.REPO),
                                           capture_output=True, text=True,
                                           encoding="utf-8").stdout.strip(),
            "pending_session": pend_id, "pending_turn": turn_id, "quiet_session": done_id,
            "provider_port": provider_port, "provider_base_url": stub.base_url,
            "seed_stub": {"tool_plan": MEMORY_PLAN, "text": STUB_TEXT},
            "pending_post_status": post_status, "pending_event_types": [row.get("type") for row in stored_p],
            "quiet_event_types": [row.get("type") for row in stored_d],
        }
        (vault / "seed-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                                  encoding="utf-8")
        target = vault / "vault"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(live, target)
        print(f"[legacy] 造库完成：挂着审批的会话 {pend_id}（{len(stored_p)} 条事件）+ 正常会话 {done_id}"
              f"（{len(stored_d)} 条事件）→ {target}")
        return 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
        stub.__exit__(None, None, None)
        shutil.rmtree(work, ignore_errors=True)


def read(vault: Path, out: Path) -> int:
    """在**副本**上打开这份库：会话/历史/审批卡读回来没有，批准之后是不是只落一次。"""
    probe = _probe()
    stubs = _stub_module(probe)
    source = vault / "vault"
    if not source.is_dir():
        print(f"[legacy] 库不存在：{source}", file=sys.stderr)
        return 2
    manifest = json.loads((vault / "seed-manifest.json").read_text(encoding="utf-8"))
    work = Path(tempfile.mkdtemp(prefix="legacy-read-")).resolve()
    copy = work / "vault"
    shutil.copytree(source, copy)
    # 读侧的桩**不再吐工具调用**：要执行的那一笔来自 checkpoint，不是模型新请求。
    # 第一版让桩把同一个 call_legacy_mem 再吐一遍（退化输入：同一个 tool_call_id 被回两遍），
    # 于是旧树弹第二张卡、新树报 agent_failed —— 那测的不是「旧数据能不能续跑」，
    # 是两棵树对同一个畸形输入的不同反应。改成续跑只回正文，两棵树才站在同一件事实上。
    stub = stubs.StubProvider(text=STUB_TEXT, tool_plan=RESUME_PLAN,
                              delay_seconds=0.0, port=int(manifest["provider_port"]))
    stub.__enter__()
    proc: subprocess.Popen | None = None
    try:
        # 凭据/配置文件本来就跟着库一起复制过来（providers.json 在库里），所以这里只把
        # 环境变量指到副本，**不重写模型设置**：库里那条 provider 线（base_url/model/key）就是
        # 审批卡被挂起时的快照，读侧把桩开在同一个端口上原样接住。改指新 URL 会被
        # 「Provider 配置快照不许漂」那条守卫正确地拒掉 —— 第一次跑就是这样 run_failed 的。
        probe._isolate_provider_config(copy)
        port = probe._free_port()
        proc = probe._boot(copy, port)
        base = f"http://127.0.0.1:{port}"

        _, listing = probe._http("GET", f"{base}/api/agent/sessions")
        sessions = (listing or {}).get("sessions", [])
        report: dict[str, Any] = {
            "tree": str(probe.REPO),
            "reader_tree": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(probe.REPO),
                                          capture_output=True, text=True,
                                          encoding="utf-8").stdout.strip(),
            "seeded_by": manifest["seeded_by"],
            "conditions": {
                "vault": "复制副本后打开；原库只读，不被迁移写脏；data/.storyide 不在射程内",
                "provider": "桩重开在库里记的同一条 base_url（同端口）上；读侧不重写模型设置，"
                          "否则会被「Provider 配置快照不许漂」守卫按设计拒掉",
                # 从真正传给桩的那两个变量里记，不另写旁白：曾经这里写着「一笔 propose_agent_memory」，
                # 而读侧传的是空计划 —— 比对两侧条件时那句假话会被当成证据。
                "stub": {"tool_plan": RESUME_PLAN, "text": STUB_TEXT},
                # 两侧读的是同一份种子库吗：这几格全等才算（端口与会话 id 都来自库里那份清单）。
                "seed": {key: manifest[key] for key in
                         ("seeded_head", "provider_port", "pending_session", "quiet_session", "seed_stub")},
            },
            "session_count": len(sessions),
            "session_keys": sorted(sessions[0]) if sessions else [],
        }
        per_session: dict[str, Any] = {}
        for row in sessions:
            sid = str(row.get("id"))
            _, events = probe._http("GET", f"{base}/api/agent/sessions/{sid}/events?after=0")
            stored = (events or {}).get("events", []) or []
            _, detail = probe._http("GET", f"{base}/api/agent/sessions/{sid}")
            per_session[sid] = {
                "event_types": [item.get("type") for item in stored],
                "detail_keys": sorted(detail) if isinstance(detail, dict) else [],
                "engine": (detail or {}).get("engine") if isinstance(detail, dict) else None,
                "was_pending": sid == manifest["pending_session"],
            }
        report["sessions"] = per_session

        # 关键的一格：挂在半路的审批卡还能不能弹出来、批准之后是不是只落一次。
        pend_id, turn_id = manifest["pending_session"], manifest["pending_turn"]
        pending_row = per_session.get(pend_id, {})
        report["pending_card_still_there"] = "approval_required" in (pending_row.get("event_types") or [])
        _, after = probe._http("GET", f"{base}/api/agent/sessions/{pend_id}/events?after=0")
        rows = (after or {}).get("events", []) or []
        card = next((r for r in rows if r.get("type") == "approval_required"), None)
        report["approval_payload_keys"] = sorted((card or {}).get("payload", {}))
        items = ((card or {}).get("payload") or {}).get("approvals") or []
        body = {"approved": True, "decision": "approve"}
        for field in ("interaction_id", "id", "tool_call_id", "version"):
            if field in (items[0] if items else {}):
                body[field] = items[0][field]
        reader = probe._SseCollector(port, f"/api/agent/sessions/{pend_id}/events/stream?after=0").start()
        time.sleep(0.3)
        resolve_status, resolved = probe._http(
            "POST", f"{base}/api/agent/sessions/{pend_id}/turns/{turn_id}/interaction", body)
        reader.wait_quiet()
        frames = reader.stop()
        _, final = probe._http("GET", f"{base}/api/agent/sessions/{pend_id}/events?after=0")
        final_rows = (final or {}).get("events", []) or []
        report["resume"] = {
            "resolve_status": resolve_status,
            "resolve_body_keys": sorted(resolved) if isinstance(resolved, dict) else [],
            "frame_events": [frame["event"] for frame in frames],
            "event_types": [row.get("type") for row in final_rows],
            "tool_pairing": _tool_pairing(final_rows),
            "result_shape": [sorted((row.get("payload") or {}).get("result") or [])
                             for row in final_rows if row.get("type") == "tool_finished"],
            "memory_rows": _memory_rows(probe, base),
            "candidate_rows": _candidate_memory_rows(probe, base),
            # run_failed 到底说了什么 —— 两棵树都在续跑后失败过一次，不记下 code/message 就
            # 只能猜是量具坏了还是产品坏了。
            "failure": [{"type": row.get("type"),
                         "code": (row.get("payload") or {}).get("code"),
                         "message": str((row.get("payload") or {}).get("message"))[:160]}
                        for row in final_rows if "failed" in str(row.get("type"))
                        or (row.get("payload") or {}).get("code")],
            "turn_status": next((row.get("payload", {}).get("status") for row in final_rows
                                 if row.get("type") in ("turn_completed", "turn_failed", "turn_cancelled")), None),
        }
        # 先停服务再收日志：日志是子进程往同一个 fd 里写的，趁它还活着读会漏掉尾巴。
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=10)
        report["server_log_errors"] = _log_errors(copy / "uvicorn.log")
        for line in report["server_log_errors"]:
            print(f"[log] {line}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
                       encoding="utf-8")
        print(f"[legacy] 读到 {len(sessions)} 个会话；审批卡{'还在' if report['pending_card_still_there'] else '不见了'}"
              f"；批准之后 tool_finished {report['resume']['event_types'].count('tool_finished')} 次 → {out}")
        return 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
        stub.__exit__(None, None, None)
        shutil.rmtree(work, ignore_errors=True)


def _log_errors(path: Path) -> list[str]:
    """服务端日志里最后一段 traceback + 所有「异常形状」的行 —— run_failed 的公开消息是脱敏过的
    通用文案，真要判断是哪一步炸的只能看日志。这一格带路径、行号与端口，比两棵树没有意义，
    故 compare 里点名跳过；它是给人看的诊断，不是契约面。"""
    if not path.is_file():
        return ["<没有日志文件>"]
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    picked = [line.rstrip() for line in lines
              if any(token in line for token in ("Traceback", "Error", "Exception", "raise ", "失败"))]
    start = next((i for i in range(len(lines) - 1, -1, -1)
                  if lines[i].startswith("Traceback (most recent call last)")), None)
    block = [line.rstrip() for line in lines[start:start + 60]] if start is not None else []
    return picked[-12:] + [f"--- 最后一段 traceback（{len(block)} 行）---", *block]


def _memory_rows(probe: Any, base: str) -> int:
    status, body = probe._http("GET", f"{base}/api/agent/memory")
    rows = (body or {}).get("memories") or (body or {}).get("items") or []
    return len(rows) if isinstance(rows, list) else -1


def _candidate_memory_rows(probe: Any, base: str) -> int:
    status, body = probe._http("GET", f"{base}/api/agent/memory")
    rows = (body or {}).get("candidates") or []
    return len(rows) if isinstance(rows, list) else -1


def _tool_pairing(rows: list[dict]) -> dict:
    """批准续跑之后，前端能不能把那笔工具认回它原来那张卡。

    只看事件类型看不出来：旧树在批准后**再发一次** `tool_requested`，新树直接发 `tool_finished`。
    类型集合上两棵树都有 tool_requested，谁也不缺 —— 判据得落在 id 上：每一笔完成的工具都要有
    一笔请求领得过它，且同一笔只能落一次。
    """
    requested = [(row.get("payload") or {}).get("tool_call_id") for row in rows
                 if row.get("type") == "tool_requested"]
    finished = [(row.get("payload") or {}).get("tool_call_id") for row in rows
                 if row.get("type") == "tool_finished"]
    return {
        "requested": requested,
        "finished": finished,
        "orphan_finished": sorted(str(x) for x in set(finished) - set(requested)),
        "unanswered_requested": sorted(str(x) for x in set(requested) - set(finished)),
        "finished_twice": sorted(str(x) for x, n in Counter(finished).items() if n > 1),
    }


# 两棵树读同一份库，**允许**不同处只有这些。每条都要写清「凭什么允许」，而且要窄到只盖住那一件
# 事：允许规则一旦写成「列表能差几点」，差分就成了一枚橡皮章（本轮就是这么抓到第二条的）。
ALLOWED_SCALARS = {
    ("engine",): "会话引擎绑定是 0.6.0 新增的一列，旧树没有；读旧库时由判据写一次即锁",
    ("reader_tree",): "两侧读者各自的 git 短 head，比对时已打印出来给人核对 —— 0.6.0 现在整个在"
                      "版本库外，两棵树会报同一条 commit；等它进去之后又会报两条，所以它两头都不该"
                      "把差分判红",
}
# 真流式增量：新树会把一条或多条 `assistant_message_delta` 发出来，旧树一条都没有（P10 §5.1 补的
# 那一格）。只许「多」，不许「少」，也不许多出别的东西。
DELTA_PATHS = {"resume.frame_events", "resume.event_types"}
# Current scope projection may add one privacy-safe audit event when a memory item is withheld or
# its scope could not be judged. The old reader predates this event; the observed old-vs-current
# replay has exactly one on the resumed turn. Keep this separate from stream deltas so neither
# an arbitrary count nor a removal can be mistaken for the same compatibility change.
SCOPE_AUDIT_PATHS = {"resume.frame_events", "resume.event_types"}
# 批准续跑时旧树会为**同一笔**工具调用再发一次 `tool_requested`，新树从 checkpoint 重建批次后
# 直接执行、不再重发。这条允许必须窄到：每个 id 仍然至少有一笔请求（少掉整格就是红），且两侧
# 的 id 配对都干净 —— 「每一笔完成都认得回它那张卡、且只落一次」才是这张卡的契约面。
REREREQUEST_PATHS = {"resume.frame_events", "resume.event_types", "resume.tool_pairing.requested"}
REREREQUEST_ID_PATH = "resume.tool_pairing.requested"


def _pairing_clean(report: dict) -> bool:
    pairing = (report.get("resume") or {}).get("tool_pairing") or {}
    return not any(pairing.get(key) for key in ("orphan_finished", "unanswered_requested", "finished_twice"))


def _successful_resume_surface_matches(old: dict, new: dict) -> bool:
    old_resume = old.get("resume") or {}
    new_resume = new.get("resume") or {}
    return (
        "result_shape" in old_resume
        and "result_shape" in new_resume
        and old_resume.get("result_shape") == new_resume.get("result_shape")
        and "memory_rows" in old_resume
        and old_resume.get("memory_rows") == new_resume.get("memory_rows")
        and "candidate_rows" in old_resume
        and old_resume.get("candidate_rows") == new_resume.get("candidate_rows")
        and not old_resume.get("failure")
        and not new_resume.get("failure")
        and _pairing_clean(old)
        and _pairing_clean(new)
    )


def _allowed_list_diff(
    path: str,
    left: list,
    right: list,
    pairing_clean: bool,
    successful_resume_matches: bool,
) -> str | None:
    added, removed = Counter(right) - Counter(left), Counter(left) - Counter(right)
    if path == REREREQUEST_ID_PATH:
        # 这一格管的是 id：只许「同一笔少登记几次」，整笔请求消失就是红 —— 类型那一格靠它兜底。
        if added or not removed or set(right) != set(left) or not pairing_clean:
            return None
        return f"同一笔请求不再重复登记 {sum(removed.values())} 次，两侧 id 配对都干净"
    if path not in REREREQUEST_PATHS | DELTA_PATHS or (not added and not removed):
        return None
    allowed_additions = Counter()
    if path in DELTA_PATHS:
        allowed_additions["assistant_message_delta"] = added["assistant_message_delta"]
        if added["request_budget"] == 1 and successful_resume_matches:
            allowed_additions["request_budget"] = 1
    if path in SCOPE_AUDIT_PATHS and added["memory_scope"] == 1:
        allowed_additions["memory_scope"] = 1
    if added != allowed_additions:
        return None
    if removed:
        allowed_removals = {"tool_requested"}
        if removed["artifact_staged"] == 1 and successful_resume_matches:
            allowed_removals.add("artifact_staged")
        if not set(removed) <= allowed_removals or not pairing_clean:
            return None
    parts = []
    if added:
        if added["assistant_message_delta"]:
            parts.append(f"多 {added['assistant_message_delta']} 条真流式增量（P10 §5.1）")
        if added["memory_scope"]:
            parts.append("多 1 条范围审计事件 memory_scope（仅记录 ID/原因/数量）")
        if added["request_budget"]:
            parts.append("多 1 条已成功续跑的 request_budget 评估事件（结果与工具配对相同）")
    if removed:
        if removed["tool_requested"]:
            parts.append(f"少 {removed['tool_requested']} 次批准续跑时重发的 tool_requested（两侧 id 配对都干净）")
        if removed["artifact_staged"]:
            parts.append("新引擎将相同答复保留在 assistant 消息结果中，不再附加旧 artifact_staged 事件")
    return "、".join(parts)


def _allowed_session_keys_diff(left: list, right: list) -> str | None:
    """Only the tested additive session summary field is compatible across these trees."""
    added, removed = Counter(right) - Counter(left), Counter(left) - Counter(right)
    if added == Counter({"attention": 1}) and not removed:
        return "新树增加一个 attention 会话摘要字段"
    return None


def compare(old_path: Path, new_path: Path) -> int:
    probe = _probe()
    old = json.loads(old_path.read_text(encoding="utf-8"))
    new = json.loads(new_path.read_text(encoding="utf-8"))
    if "conditions" not in old or "conditions" not in new:
        print("两侧都不是读完报告，差分无效")
        return 2
    if old.get("tree") == new.get("tree"):
        # 0.6.0 这套运行时整个还在版本库外，两棵树的 `git rev-parse HEAD` 是同一条 640cfb4：
        # 认 HEAD 分不出读者，只有仓库路径能分。同一棵树读两遍，差异恒为零，那不是证据。
        print(f"两侧 reader 是同一棵树（{old.get('tree')}），跨树差分无效")
        return 2
    if old.get("tree") != old.get("seeded_by"):
        # 「旧数据」这三个字的授权来自造库那棵树：旧侧不是 seeder 时它没资格当基线。
        print(f"旧侧读者 {old.get('tree')} 不是造库的那棵树（{old.get('seeded_by')}），旧侧不自证")
        return 2
    if old.get("conditions") != new.get("conditions"):
        drift = [key for key in set(old["conditions"]) | set(new["conditions"])
                 if old["conditions"].get(key) != new["conditions"].get(key)]
        print(f"两侧条件不一致：{sorted(drift)} —— 比出来的「一致」什么都说明不了")
        return 2
    print(f"两侧读者：旧={old['tree']}（{old.get('reader_tree')}）/ 新={new['tree']}（{new.get('reader_tree')}）")
    pairing_clean = _pairing_clean(old) and _pairing_clean(new)
    successful_resume_matches = _successful_resume_surface_matches(old, new)
    flat_a, flat_b = probe._flatten(old), probe._flatten(new)
    unexpected: list[str] = []
    compared = 0
    for path in sorted(set(flat_a) | set(flat_b)):
        if path.startswith("conditions.") or path.startswith("seeded_by") or path.startswith("tree") \
                or path.startswith("server_log_errors"):
            # 条件面已在上面整块比过；服务端日志带时间戳与端口，两棵树不可能相同，它是
            # 「为什么炸」的诊断，不是契约面。
            continue
        compared += 1
        left, right = flat_a.get(path, probe._MISSING), flat_b.get(path, probe._MISSING)
        if left == right:
            continue
        head = tuple(path.split(".")[:2])
        leaf = path.rsplit(".", 1)[-1]
        # 按**重数**比，不按集合：批准之后工具多落一笔（`tool_finished` 出现两次）在集合上
        # 看不出来，而「只落一次」正是这张审批卡续跑的契约面。
        both_lists = isinstance(left, list) and isinstance(right, list)
        if both_lists:
            reason = (_allowed_session_keys_diff(left, right) if path == "session_keys"
                      else _allowed_list_diff(
                          path, left, right, pairing_clean, successful_resume_matches
                      ))
            if reason:
                print(f"  [允许] {path}: {reason}")
                continue
        elif ALLOWED_SCALARS.get(head) or ALLOWED_SCALARS.get((leaf,)) \
                or ALLOWED_SCALARS.get((path.split(".")[0],)):
            key = ALLOWED_SCALARS.get(head) or ALLOWED_SCALARS.get((leaf,)) or ALLOWED_SCALARS.get(path.split(".")[0])
            print(f"  [允许] {path}: {key}")
            continue
        unexpected.append(f"{path}: 旧={json.dumps(left if left is not probe._MISSING else '<没有这一格>', ensure_ascii=False)[:160]}"
                          f" 新={json.dumps(right if right is not probe._MISSING else '<没有这一格>', ensure_ascii=False)[:160]}")
    print(f"\n参与比对的格数 {compared}")
    print(f"意料之外的差异 {len(unexpected)} 条")
    for line in unexpected:
        print("  UNEXPECTED", line)
    return 1 if unexpected else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=Path, help="用当前这棵树造一份遗留库到该目录")
    ap.add_argument("--read", type=Path, help="在副本上打开该目录里的遗留库并报告读到什么")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--compare", nargs=2, type=Path)
    args = ap.parse_args()
    if args.compare:
        return compare(*[p.resolve() for p in args.compare])
    if args.seed:
        return seed(args.seed.resolve())
    if args.read and args.out:
        return read(args.read.resolve(), args.out.resolve())
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
