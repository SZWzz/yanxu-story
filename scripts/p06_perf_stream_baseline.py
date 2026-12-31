"""P06 前置：补齐 P01 登记为「P06 前必补」的两项性能基线。

测的是**当前生产路径**（Python core + `OpenAICompatStreamFn`），P10 之后它是唯一引擎：

1. 首事件延迟：从 `POST /api/agent/sessions/{id}/messages` 发出，到客户端收到该回合第一个
   带名 SSE 事件（`run_queued` / `assistant_message_delta` / …，心跳不算）的墙钟。
2. 流式开销：`assistant_message_delta` 帧之间的到达间隔（P50/P95），并给一个**同帧数直连
   stub** 的对照组，用来把「StoryIDE 中转的每帧成本」从「stub 一次性把字节写完」里剥出来。

口径来自 `docs/implementation/v0.6.0-p01-perf-packaging-baseline.md` §3.1：
一次性 vault（绝不碰 `data/.storyide/`）、真 uvicorn + 真 socket（不是 ASGITransport 进程内
捷径）、测前 load 必须低于核数、丢弃每进程首个回合、原始 JSON 落盘可复核。

它**不**证明真 Provider 可用（计划 §8 第 4 条要求独立报告）；桩的回复是固定文本。

用法（旋钮全在环境变量里，`P06_OUT` 必填 —— 见 `_check_invocation`）：
    P06_OUT=p06-ab-core-handover-quiet2.json .venv/bin/python scripts/p06_perf_stream_baseline.py
    P06_OUT=x.json P06_PROCESSES=2 P06_TURNS=5 .venv/bin/python scripts/p06_perf_stream_baseline.py
"""

from __future__ import annotations

import base64
import binascii
import http.client
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
FIXTURE_DIR = REPO / "docs/implementation/fixtures/p01-perf"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

from stub_openai_server import StubProvider  # noqa: E402

PROCESSES = int(os.environ.get("P06_PROCESSES", "3"))
TURNS_PER_PROCESS = int(os.environ.get("P06_TURNS", "9"))
DROP_FIRST_PER_PROCESS = int(os.environ.get("P06_DROP_FIRST", "1"))
TURN_TIMEOUT_S = float(os.environ.get("P06_TIMEOUT", "25"))
CHUNK = int(os.environ.get("P06_CHUNK", "24"))
TCP_NODELAY = os.environ.get("P06_TCP_NODELAY", "0") == "1"
READER = os.environ.get("P06_READER", "http.client")  # http.client | raw
# 桩「憋多久才开口」。0 秒 = provider 秒回，整回合在一次循环占用里跑完；
# 给了延迟才存在「模型正在想」这段时间，也才谈得上「作者有没有看见进度」。
STUB_DELAY = float(os.environ.get("P06_STUB_DELAY", "0"))
HEARTBEAT = "heartbeat"
# 「wall − 单调钟」这条换算常数原来**只在 import 时取一次** —— 中途一次 NTP 步进或机器休眠
# 就能污染整批数字而毫无痕迹。现在每回合现取（`_wall_minus_mono`），同一形状的首末之差当漂移核，
# 超过下面的容差就不作交付判定（`clock_conversion_eligible`）。
CLOCK_DRIFT_TOLERANCE_S = 0.005
ORDERED_ROWS = ["run_queued", "run_started", "model_started", "execution_plan", "run_usage",
                "assistant_message_completed", "run_finished"]
# assistant_message_completed precedes finalize_success and the best-effort memory projection;
# artifact_staged also precedes run_finished. Waiting only for durable run terminals prevents
# the next sequential sample from overlapping the previous turn's finalization.
TERMINAL = {
    "run_finished", "run_failed", "run_canceled", "run_unknown",
}
# 两种形状都要测。Provider 与 `_record_harness_event` 都按 1,024 字符合并后续增量，且有
# 50 ms 最长等待；每回合首个正文增量立即发送。短回答会先看到首帧，后续小帧在超时、非正文
# 帧或终态前刷新。因此「逐 token 帧开销」仍不存在对应物，量的是首段交付、合并批节奏与回合耗时。
SHORT_ANSWER = "灯塔的光每六秒扫过一次。她数到第三下就听见了脚步声。"
# 必须 >1024 字符才会看到合并阈值守卫真的在中间放帧（第一版写成 936 字符，于是两形状都只有
# 一个尾帧，测不到帧间间隔 —— 这正是「口径要对着实现去核」而不是对着措辞去猜）。
LONG_ANSWER = (
    "灯塔的光每六秒扫过一次，她把窗帘拉开一指宽，海平面上一条亮带随后消失。"
    "走廊尽头的门没有关严，风把它推动得极轻，像有人在里面翻身。她数到第三下就听见了脚步声。"
) * 40  # ~3.1k 字符 → 理论上跨过一次 1024 合并阈值
SHAPES = {"short": SHORT_ANSWER, "long": LONG_ANSWER}


def _log(message: str) -> None:
    print(f"[p06-perf] {message}", flush=True)


def _load_gate(load1: float, cores: int) -> bool:
    """硬门（本轮之前就有的一条）：机器爆了就没必要测。**它不是 §3.1 要的「窗口安静」** ——
    10 核机器上 `load1 = 9.9` 也放行。安静那一格由 `_quiet_threshold` + `_quiet_state` 管。
    """
    return load1 < cores


def _quiet_threshold(cores: int) -> float | None:
    """§3.1「窗口内无并发负载」的机器版本：默认 `min(2, cores/4)`，`P06_QUIET_LOAD1` 可覆盖。

    覆盖值写错时返回 None（= 拒绝测量），**不**退回默认：让操作者以为自己设了一个门、
    实际跑的是另一个门，是这类量具最容易骗自己的方式。
    """
    raw = os.environ.get("P06_QUIET_LOAD1", "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            return None
        return value if value > 0 else None
    return min(2.0, cores / 4)


def _quiet_state(samples: list[float], threshold: float) -> dict[str, Any]:
    """安静与否看**窗口内峰值**：跑前 1.0、中途 6.2、跑完落回 1.1 的那趟不是安静的。

    采样值一起写进样本 —— 「安静」如果不是可复核的事实，就和手写承诺没有区别。
    """
    peak = max(samples) if samples else None
    return {"threshold": round(threshold, 3),
            "samples": [round(s, 3) for s in samples],
            "peak_load1": None if peak is None else round(peak, 3),
            "ok": peak is not None and peak < threshold}


class _LoadSampler:
    """测量期间每 `interval` 秒采一次 load1（要挡的正是「中间有人起了一次编译」）。"""

    def __init__(self, interval: float = 2.0):
        self.interval = interval
        self.samples: list[float] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _run(self) -> None:
        while not self._stop.is_set():
            self.samples.append(os.getloadavg()[0])
            self._stop.wait(self.interval)

    def __enter__(self) -> "_LoadSampler":
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.interval * 2)


def _finish(report: dict[str, Any], quiet: dict[str, Any], out: Path) -> int:
    """落样本并给退出码。两条「不作判定」的理由：窗口不安静、或者一个成功样本都没有。

    两种都照样写文件（这一份自己声明它不作判定，是条件记录），但退出码非 0 ——
    以前它会在负载下写完样本再正常返回 0，于是「这趟能不能拿来裁预算」全看人记不记得。
    """
    empty = not any(p_.get("ok") for p_ in report["passes"].values())
    report.setdefault("conditions", {})["quiet_window"] = quiet
    # 「交付延迟那一格能不能裁预算」单独判：桩秒回时它量的不是交付（§3.10），
    # 窗口不安静时它连条件都不干净。整回合与帧间隔那两行不受这条影响。
    # 单位陷阱（我自己刚踩的）：`P06_STUB_DELAY` 是**秒**，而且是**每帧之间**的间隔
    # （§3.10 用的 0.3 = 每帧 300 ms）；资格判定按毫秒算，所以这里必须换算一次。
    # `passes[形状]["samples"]` 是个**计数**，不是样本列表 —— 我第一版就是这么当列表用的；
    # 漂移改从每形状自己报的 `clock_spread_s` 取，取不到（或该形状只有一回合、根本量不出漂移）
    # 就当作未知（不作判定），不当 0 用。
    spreads = [float(blk["clock_spread_s"]) for blk in report["passes"].values()
               if isinstance(blk, dict) and isinstance(blk.get("clock_spread_s"), (int, float))
               and blk.get("clock_spread_measurable", True)]
    drift_s = max(spreads) if spreads else None
    delivery_ok, delivery_why = (clock_conversion_eligible(drift_s, bool(quiet.get("ok")), STUB_DELAY * 1000)
                                 if drift_s is not None else (False, "没取到换算常数样本：漂移未知，不作交付判定"))
    report["conditions"]["generation_to_delivery_budget"] = {
        "eligible": delivery_ok,
        "clock_drift_s": round(drift_s, 6) if drift_s is not None else None,
        "clock_drift_tolerance_s": CLOCK_DRIFT_TOLERANCE_S,
        "stub_delay_s": STUB_DELAY,          # 环境变量原本的单位（秒，且是每帧之间）
        "stub_delay_ms": STUB_DELAY * 1000,  # 与阈值同单位的那一份，别把秒标成毫秒
        "min_stub_delay_ms": MIN_STUB_DELAY_MS,
        "reason": delivery_why,
    }
    if empty:
        report["verdict_withheld"] = "没有任何成功样本"
    elif not quiet["ok"]:
        report["verdict_withheld"] = (f"环境阻塞：窗口内峰值负载 {quiet['peak_load1']} "
                                      f"≥ 阈值 {quiet['threshold']}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8", newline="\n")
    where = out.relative_to(REPO) if out.is_relative_to(REPO) else out
    _log(f"原始样本落 {where}")
    if empty:
        _log("没有任何成功样本 —— 环境阻塞，不产出数字")
        return 1
    if not quiet["ok"]:
        _log(f"判定：环境阻塞 —— 窗口内峰值 load1 {quiet['peak_load1']} ≥ 阈值 "
             f"{quiet['threshold']}（采样 {len(quiet['samples'])} 次）。这份样本只记条件，不作预算判定。")
        return 1
    return 0


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _http(method: str, url: str, payload: Any = None, timeout: float = 10.0) -> tuple[int, Any]:
    body = None
    headers = {"content-type": "application/json"}
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:  # 401/404 要原样报出来，不能当成 0 延迟
        return exc.code, exc.read().decode("utf-8", "replace")[:400]


def _wait_ready(port: int, proc: subprocess.Popen, deadline_s: float = 40.0) -> None:
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn 提前退出 rc={proc.returncode}")
        try:
            status, _ = _http("GET", f"http://127.0.0.1:{port}/health", timeout=2.0)
        except (urllib.error.URLError, OSError):
            status = None  # 还在起进程，端口没监听 —— 这是等待期的常态，不是错误
        if status == 200:
            return
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("服务在 40s 内没有就绪")


def _seed_vault(vault: Path, base_url: str) -> None:
    """把 provider 配置写进一次性 vault —— 走的是生产同一套 settings 代码，不是注入 model_factory。

    先把凭据文件钉进这趟的临时目录：`provider_credentials` 的默认位置是
    `~/Library/Application Support/StoryIDE/agent/providers.json`（作者的真凭据），不钉住就会
    被这里写进一条 `openai → 127.0.0.1:<桩端口>`。2026-09-22 真的发生过（同一格也存在于
    `p10_engine_contract_probe.py` 的第一版），所以这条不是假设性的。
    """
    os.environ["STORYIDE_PROVIDER_CONFIG_FILE"] = str(vault / "providers.json")
    os.environ["OPENCODE_AUTH_FILE"] = str(vault / "opencode-auth.json")
    from backend.ai import update_model_settings
    from backend.story_state import StoryStateStore

    (vault / "perf").mkdir(parents=True, exist_ok=True)
    store = StoryStateStore(vault, project_id="perf")
    update_model_settings(
        store, provider="openai", base_url=base_url, model="stub-writer", api_key="sk-perf-stub"
    )


class _SseReader:
    """一个真实 socket 上的 SSE 增量读取：返回 (事件名, data, 到达时刻)。"""

    def __init__(self, port: int, path: str) -> None:
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=TURN_TIMEOUT_S)
        if TCP_NODELAY:
            # 量具自己的 Nagle 开关：SSE 每帧一两百字节，客户端 socket 若开着 Nagle，
            # 「第一帧什么时候到我手上」就有相当一部分是 TCP 的行为而不是宿主的。
            self.conn.connect()
            self.conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.conn.request("GET", path, headers={"accept": "text/event-stream"})
        self.response = self.conn.getresponse()
        if self.response.status != 200:
            raise RuntimeError(f"SSE 打开失败 {self.response.status}: {self.response.read()[:200]}")
        self._name: str | None = None
        self._id: str | None = None      # N07 的 `id:` 是不透明恢复游标；旧协议也可能发数字 sequence。
        self._data: list[str] = []

    def __call__(self):
        while True:
            line = self.response.readline()
            if not line:
                return
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            if text == "":
                if self._data or self._name:
                    yield (self._name or "message", "\n".join(self._data),
                           time.perf_counter_ns(), self._id)
                self._name, self._data, self._id = None, [], None
                continue
            if text.startswith("event:"):
                self._name = text.split(":", 1)[1].strip()
            elif text.startswith("id:"):
                self._id = text.split(":", 1)[1].strip()
            elif text.startswith("data:"):
                self._data.append(text.split(":", 1)[1].strip())

    def close(self) -> None:
        try:
            self.conn.close()
        except OSError:
            pass


class _RawSseReader:
    """裸 socket 的 SSE 读取：`recv` 到什么就按那一瞬间打时间戳，不经过 `http.client` 的缓冲层。

    为什么要第二条读法：`http.client.HTTPResponse.readline()` 会自己攒缓冲，
    「帧到的时刻」可能变成「它把那一块凑齐的时刻」。要判断到底是**服务端一次冲刷**
    还是**客户端读法把到达时间抹平了**，只能换一把不掺进来的尺子。
    """

    def __init__(self, port: int, path: str) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=TURN_TIMEOUT_S)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nAccept: text/event-stream\r\n\r\n".encode())
        self._buffer = b""
        while b"\r\n\r\n" not in self._buffer:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("SSE 连接在响应头之前断开")
            self._buffer += chunk
        head, self._buffer = self._buffer.split(b"\r\n\r\n", 1)
        if b" 200 " not in head.split(b"\r\n", 1)[0]:
            raise RuntimeError("SSE 打开失败：" + head.split(b"\r\n", 1)[0].decode("latin-1"))
        self._name: str | None = None
        self._id: str | None = None      # N07 的 `id:` 是不透明恢复游标；旧协议也可能发数字 sequence。
        self._data: list[str] = []

    def __call__(self):
        while True:
            try:
                chunk = self.sock.recv(65536)
            except (TimeoutError, OSError):
                return
            if not chunk:
                return
            arrived = time.perf_counter_ns()  # 一次 recv = 一个到达瞬间；同一块里的帧本来就是一起到手的
            lines = chunk.split(b"\n")
            if self._buffer:
                lines[0] = self._buffer + lines[0]
                self._buffer = b""
            if not chunk.endswith(b"\n"):
                self._buffer = lines.pop()
            for raw_line in lines:
                text = raw_line.decode("utf-8", "replace").rstrip("\r")
                if text == "":
                    if self._data or self._name:
                        yield (self._name or "message", "\n".join(self._data), arrived, self._id)
                    self._name, self._data, self._id = None, [], None
                    continue
                if text.startswith("event:"):
                    self._name = text.split(":", 1)[1].strip()
                elif text.startswith("id:"):
                    self._id = text.split(":", 1)[1].strip()
                elif text.startswith("data:"):
                    self._data.append(text.split(":", 1)[1].strip())

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


PROGRESS_EVENTS = ("run_queued", "run_started", "model_started", "execution_plan")
MIN_STUB_DELAY_MS = 200


START_POINT = "事件生成（append_event 取时间戳，在 BEGIN IMMEDIATE 之前）"
SPANS = ["写锁等待", "INSERT", "commit", "进程内发布", "传输", "客户端解析"]


def generation_to_delivery_ms(frames, wall_minus_mono: float) -> dict[str, Any]:
    """#23 批准的口径：**事件生成 → 客户端完整接收并解析该事件** 的延迟（按事件游标配对）。

    起点核实过才敢命名：`backend/agent_store.py` 的 `append_event` 先 `now = _now()` 再
    `BEGIN IMMEDIATE`，所以 `created_at` 是**生成时刻**，不是提交时刻。这一段因此含着
    写锁等待 + INSERT + commit + 进程内发布 + 传输 + 客户端解析 —— 全都算作者的等待，
    但**不能叫"提交后"**，否则"锁等了三毫秒"会被记成网络的账。

    边界（作者裁定要求写明）：
      * **配对**：N07 SSE `id:` 是 Base64URL 不透明游标，解开后核对 durable 行的 `sequence`、
        `project_id` 和 `session_id`。仍兼容旧版数字 `id:`。不一致的帧不进统计，单独列进
        `mismatches` —— 宁可少一格数字，不给你一个配不上行的延迟。
      * **时钟**：到达是 `perf_counter_ns()`（单调），`created_at` 是服务端墙钟；两者靠
        `wall − monotonic` 的差换算，**每回合重取一次**（`_wall_minus_mono`）—— 原来只在
        import 时取一次，中途一次 NTP 步进或机器休眠就能污染整批数字而不留痕迹。剩下的误差
        是两次取值之间未被察觉的拖动，量级由每形状自己报的 `clock_spread_s` 给出；超过
        `CLOCK_DRIFT_TOLERANCE_S` 时 `clock_conversion_eligible` 直接不作交付判定。
        算出来为负（到达早于生成）一律判成时钟异常，单独进 `clock_anomalies`，不进分位数。
      * **客户端边界**：时间戳打在**解析出完整一帧之后**（`json.loads` 成功），不是字节到手那一瞬；
        所以它含了"帧到 → 客户端能读"的排队与解析，正是作者要看的那一段。`TCP_NODELAY`
        只能说明**这一条 socket** 关了 Nagle（`_RawSseReader` 那把尺子另证客户端读法没抹平），
        它排除不了服务端写出侧、回环栈里其它环节的缓冲 —— 所以这一格是「含传输」，不是「纯服务端」。
      * 心跳帧没有 `created_at`，不参与。
    """
    by_event: dict[str, float] = {}
    pairs: list[tuple[str, float]] = []
    mismatches: list[dict[str, Any]] = []
    clock_anomalies: list[dict[str, Any]] = []
    for name, frame_id, created_at, arrival_ns, payload_proof in frames:
        if created_at is None:
            continue

        if isinstance(payload_proof, Mapping):
            payload_sequence = payload_proof.get("sequence", payload_proof.get("id"))
            payload_project = payload_proof.get("project_id")
            payload_session = payload_proof.get("session_id")
        else:  # Existing synthetic/legacy callers pass the row id directly.
            payload_sequence = payload_proof
            payload_project = payload_session = None

        cursor_claim: Mapping[str, Any] | None = None
        if frame_id and str(frame_id).isdigit():
            cursor_sequence: Any = int(str(frame_id))
        elif frame_id:
            try:
                padded = str(frame_id) + "=" * (-len(str(frame_id)) % 4)
                raw = base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
                decoded = json.loads(raw.decode("utf-8"))
                if isinstance(decoded, Mapping) and decoded.get("v") == 1:
                    cursor_claim = decoded
                    cursor_sequence = decoded.get("sequence")
                else:
                    cursor_sequence = None
            except (binascii.Error, UnicodeDecodeError, ValueError, json.JSONDecodeError):
                cursor_sequence = None
        else:
            cursor_sequence = None

        valid_sequence = (
            isinstance(cursor_sequence, int)
            and not isinstance(cursor_sequence, bool)
            and cursor_sequence >= 0
            and payload_sequence is not None
            and str(cursor_sequence) == str(payload_sequence)
        )
        scope_mismatch = False
        if cursor_claim is not None:
            scope_mismatch = (
                not cursor_claim.get("project_id")
                or not cursor_claim.get("session_id")
                or (payload_project is not None and cursor_claim.get("project_id") != payload_project)
                or (payload_session is not None and cursor_claim.get("session_id") != payload_session)
            )
        if not valid_sequence or scope_mismatch:
            mismatches.append({
                "event": name,
                "cursor_sequence": cursor_sequence,
                "payload_sequence": payload_sequence,
                "scope_mismatch": scope_mismatch,
            })
            continue
        delivered_ms = (arrival_ns / 1e9 + wall_minus_mono - float(created_at)) * 1000
        if delivered_ms < 0:
            # 到达不可能早于生成 —— 只有两种解释：两套钟没对齐（NTP 步进、机器休眠），
            # 或者 produced 与到达被不同进程记错。两种都不许悄悄进分位数。
            clock_anomalies.append({"event": name, "sequence": cursor_sequence,
                                    "computed_ms": round(delivered_ms, 3)})
            continue
        pairs.append((name, round(delivered_ms, 3)))
        by_event.setdefault(name, delivered_ms)
    progress = [ms for name, ms in pairs if name in PROGRESS_EVENTS]
    return {
        "by_event_ms": by_event,
        "pairs": pairs,
        "mismatches": mismatches,
        "clock_anomalies": clock_anomalies,
        "start_point": START_POINT,
        "includes": SPANS,
        "progress_events": list(PROGRESS_EVENTS),
        # 每回合自己带一份进度格的分布（`_quantiles` 自带 n 与"样本不够"的声明）：
        # 读单个样本时不必回头再拼一次，也不给"两个数就当分位数"留位置。
        "progress_ms": _quantiles(progress),
    }


def _wall_minus_mono() -> float:
    """每回合重取一次 wall − monotonic；调用处拿它跟首值比漂移。"""
    return time.time() - time.perf_counter()


def clock_conversion_eligible(drift_s: float, quiet: bool, stub_delay_ms: float) -> tuple[bool, str]:
    ok, why = delivery_budget_eligibility(stub_delay_ms, quiet)
    if not ok:
        return ok, why
    if abs(float(drift_s)) > CLOCK_DRIFT_TOLERANCE_S:
        return False, (f"wall↔monotonic 换算在本趟里漂移 {round(float(drift_s) * 1000, 3)} ms "
                       f"> 容差 {CLOCK_DRIFT_TOLERANCE_S * 1000} ms：跨钟相减的数不可信，只记条件")
    return True, ""


def delivery_budget_eligibility(stub_delay_ms: float, quiet: bool) -> tuple[bool, str]:
    """`P06_STUB_DELAY ≥ 200 ms` 是**"事件能在生成结束前送达"的前提**，不是延迟预算的一部分。

    桩秒回时整回合在末刻一次冲刷，这时"首事件"量的其实是回合跑完 + 一个送达常数（perf §3.10
    的原文结论），所以那种条件下不能给出交付延迟的预算判定。窗口不安静同样不给（§59 那条门）。
    """
    if float(stub_delay_ms) < MIN_STUB_DELAY_MS:
        return False, (f"P06_STUB_DELAY={stub_delay_ms} < {MIN_STUB_DELAY_MS} ms：桩秒回时事件在回合末一次冲刷，"
                       "这一格测的不是交付延迟，不作预算判定")
    if not quiet:
        return False, "窗口不安静：条件可以记，判定不作（同 §59 那条安静门）"
    return True, ""


def _open_reader(port: int, path: str):
    return _RawSseReader(port, path) if READER == "raw" else _SseReader(port, path)


def _measure_turn(port: int, base: str) -> dict[str, Any]:
    """一个回合：先开流，再 POST，记录首事件与逐帧到达。"""
    status, session = _http("POST", f"{base}/agent/sessions", {"title": "perf"})
    if status != 200 or not isinstance(session, dict):
        raise RuntimeError(f"创建会话失败 {status}: {session}")
    session_id = session["id"]

    wall_minus_mono = _wall_minus_mono()
    reader = _open_reader(port, f"/api/agent/sessions/{session_id}/events/stream?after=0")
    events: list[tuple[str, int]] = []
    delta_lengths: list[int] = []
    delta_raw: list[str] = []
    done = threading.Event()

    row_created: dict[str, float] = {}
    first_arrival: dict[str, int] = {}
    delivery_frames: list[tuple[str, str | None, float | None, int, Any]] = []

    def pump() -> None:
        try:
            for name, data, at, row_id in reader():
                events.append((name, at))
                first_arrival.setdefault(name, at)
                frame_created: float | None = None
                frame_payload_proof: Any = None
                try:
                    body = json.loads(data)
                    if isinstance(body, dict):
                        stamp = body.get("created_at")
                        frame_created = datetime.fromisoformat(str(stamp)).timestamp() if stamp else None
                        frame_payload_proof = {
                            "sequence": body.get("sequence", body.get("id")),
                            "project_id": body.get("project_id"),
                            "session_id": body.get("session_id"),
                        }
                except (json.JSONDecodeError, TypeError, ValueError):
                    pass
                delivery_frames.append((name, row_id, frame_created, at, frame_payload_proof))
                if name not in row_created:
                    try:
                        stamped = json.loads(data).get("created_at")
                        row_created[name] = datetime.fromisoformat(str(stamped)).timestamp()
                    except (json.JSONDecodeError, TypeError, ValueError):
                        pass  # 没有 created_at 的帧（心跳）不参与这一格的拆分
                if name == "assistant_message_delta":
                    if not delta_raw:
                        delta_raw.append(data)
                    try:
                        body = json.loads(data)
                        inner = body.get("payload") if isinstance(body.get("payload"), dict) else body
                        delta_lengths.append(len(str(inner.get("text_delta") or "")))
                    except (json.JSONDecodeError, TypeError, AttributeError):
                        delta_lengths.append(-1)
                if name in TERMINAL:
                    break
        except (OSError, ValueError, AttributeError) as exc:
            # 主线程收尾时 close() 会让阻塞中的 readline 抛错：那是本脚本自己的动作，
            # 不是被测系统的行为，记下来但不让它在 stderr 里刷栈。
            events.append((f"reader-closed:{type(exc).__name__}", time.perf_counter_ns()))
        finally:
            done.set()

    poster = threading.Thread(target=pump, daemon=True)
    poster.start()
    t_post = time.perf_counter_ns()
    status, submission = _http(
        "POST",
        f"{base}/agent/sessions/{session_id}/messages",
        {"request_id": f"perf-{time.time_ns()}", "content": "把这一段改紧一点"},
        timeout=TURN_TIMEOUT_S,
    )
    if status not in (200, 201, 202):
        reader.close()
        raise RuntimeError(f"提交消息失败 {status}: {submission}")
    t_post_return = time.perf_counter_ns()

    finished = done.wait(TURN_TIMEOUT_S)
    reader.close()
    deltas = [at for name, at in events if name == "assistant_message_delta"]
    named_after_post = [at for name, at in events if name != HEARTBEAT and at >= t_post]
    if not named_after_post or len(deltas) < 1:
        return {
            "ok": False,
            "reason": f"未完成（events={[n for n, _ in events]}, deltas={len(deltas)}, waited_out={finished}）",
        }
    gaps = [(b - a) / 1e6 for a, b in zip(deltas, deltas[1:])]
    return {
        "ok": True,
        "delta_lengths": delta_lengths,
        "delta_raw_first": delta_raw[:1],
        "first_event_ms": (min(named_after_post) - t_post) / 1e6,
        # 首事件这一格把两件事混在一起了：POST 处理程序自己跑多久（`run_queued` 是在它内部
        # 落库的，见 `agent_service.py:984`），以及落库之后 SSE 多久送到客户端。
        # 超预算时必须能说出超在哪一段，否则「机器更忙」和「派发路径变慢」长得一样。
        "post_handler_ms": (t_post_return - t_post) / 1e6,
        "sse_delivery_ms": (min(named_after_post) - t_post_return) / 1e6,
        # 每个带名事件相对 POST 的偏移：40 ms 到底花在「worker 领取 + 第一次落库」还是
        # 「落库之后才送达」，只有这张表能分开，而它决定该去查派发路径还是查 SSE 端点。
        "event_offsets_ms": {name: round((at - t_post) / 1e6, 2) for name, at in events if name != HEARTBEAT},
        "wall_minus_mono": wall_minus_mono,
        "generation_to_delivery": generation_to_delivery_ms(delivery_frames, wall_minus_mono),
        "first_delta_ms": (min(deltas) - t_post) / 1e6,
        "turn_ms": (max(deltas) - t_post) / 1e6,
        "delta_frames": len(deltas),
        "delta_chars": sum(d for d in delta_lengths if d > 0),
        "incomplete_reason_deltas": len(deltas),
        "frame_gaps_ms": gaps,
        "event_names": [name for name, _ in events],
        # 把「首事件慢」拆成服务端与送达两半，用的是生产自己写的 `created_at`，不加任何生产打点：
        #   server_side_ms = run_started 行 − run_queued 行（worker 领取 + 前言头两段落库）
        #   delivery_ms    = 客户端读到 run_queued 的时刻 − run_queued 行的 created_at
        # delivery 跨进程，靠**本回合**取的那一份 wall − monotonic 换算（`_wall_minus_mono`）；
        # 它的用途是「哪一半」，不是第三位小数。
        "server_side_ms": round((row_created["run_started"] - row_created["run_queued"]) * 1000, 3)
        if "run_started" in row_created and "run_queued" in row_created else None,
        "delivery_ms": round((min(named_after_post) / 1e9 + wall_minus_mono - row_created["run_queued"]) * 1000, 3)
        if "run_queued" in row_created else None,
        # 逐事件：这条 durable 行从「服务端写完」到「客户端读到」隔了多久。如果前面几条都背着
        # 几十毫秒而最后几条接近 0，说明它们是一次冲刷一起出来的 —— 循环被前面那段同步工作占住，
        # 而不是「每一帧都要这么久」。行间隔则是服务端自己的节奏，不跨进程，无钟差。
        "delivery_by_event_ms": {
            name: round((first_arrival[name] / 1e9 + wall_minus_mono - created) * 1000, 2)
            for name, created in row_created.items()
            if name in first_arrival
        },
        "row_gaps_ms": {
            a + "->" + b: round((row_created[b] - row_created[a]) * 1000, 2)
            for a, b in zip(ORDERED_ROWS, ORDERED_ROWS[1:])
            if a in row_created and b in row_created
        },
    }


def _control_group(base_url: str) -> dict[str, Any]:
    """同帧数、同文本直连逐帧桩：测绕过 StoryIDE 转发时的帧间隔下界。"""
    payload = json.dumps({"model": "stub-writer", "messages": [{"role": "user", "content": "x"}], "stream": True}).encode()
    url = urllib.request.Request(f"{base_url}/chat/completions", data=payload, method="POST",
                                 headers={"content-type": "application/json"})
    arrivals: list[int] = []
    frames = 0
    with urllib.request.urlopen(url, timeout=20.0) as response:
        while True:
            line = response.readline()
            if not line:
                break
            if line.startswith(b"data: "):
                frames += 1
                arrivals.append(time.perf_counter_ns())
    content_frames = max(0, frames - 3)  # role 帧、usage 帧、[DONE]
    gaps = [(b - a) / 1e6 for a, b in zip(arrivals, arrivals[1:])]
    return {"frames": frames, "content_frames": content_frames, "gaps_ms": gaps[:200]}


# n=20 时「p95」就是第二大的样本 —— 那是次序统计量，不是分位数。§3.11 曾把这两个东西混用过一次，
# 于是留下「预算判据依赖样本量」这条硬伤（#23）。现在让每一格自己带着样本量够不够的声明落盘。
MIN_N_FOR_PERCENTILE = 100


def _quantiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    ordered = sorted(values)

    def pct(p: float) -> float:
        index = min(len(ordered) - 1, max(0, int(round(p * (len(ordered) - 1)))))
        return ordered[index]

    return {
        "n": len(ordered),
        "p50": round(pct(0.50), 3),
        "p95": round(pct(0.95), 3),
        "worst": round(ordered[-1], 3),
        "mean": round(statistics.fmean(ordered), 3),
        "thin_sample": len(ordered) < MIN_N_FOR_PERCENTILE,
        "n_note": ("" if len(ordered) >= MIN_N_FOR_PERCENTILE else
                   f"n<{MIN_N_FOR_PERCENTILE}：这里的 p95 只是次序统计量（第 {int(round(0.95 * (len(ordered) - 1))) + 1} 大的样本），"
                   "不能当分位数引用，更不能拿它去裁预算"),
    }


def _summarize(samples: list[dict[str, Any]], failures: list[str]) -> dict[str, Any]:
    good = [s for s in samples if s["ok"]]
    gaps: list[float] = []
    for sample in good:
        gaps.extend(sample["frame_gaps_ms"])
    d2d_all = [s.get("generation_to_delivery", {}) for s in samples]
    d2d_good = [s.get("generation_to_delivery", {}) for s in good]
    return {
        "samples": len(samples),
        "ok": len(good),
        "incomplete": [s["reason"] for s in samples if not s["ok"]],
        # 「这趟的钟有没有中途跳过」必须是数据，不是我的心算：同一形状里换算常数首末之差。
        # 只有回合数 ≥2 才量得到；单回合趟这里恒 0.0，此时漂移**未知**而不是"没漂"。
        "clock_spread_s": (lambda vals: round(max(vals) - min(vals), 6) if len(vals) > 1 else 0.0)(
            [float(s["wall_minus_mono"]) for s in samples if isinstance(s.get("wall_minus_mono"), (int, float))]),
        "clock_spread_measurable": sum(1 for s in samples if isinstance(s.get("wall_minus_mono"), (int, float))) > 1,
        # 异常与错配按**全部**样本数（含未完成回合）：一个后来失败的回合留下的错配照样是量具的账，
        # 只数成功样本等于把坏消息跟着回合一起丢掉。
        "delivery_id_mismatches": sum(len(b.get("mismatches", [])) for b in d2d_all),
        "delivery_clock_anomalies": sum(len(b.get("clock_anomalies", [])) for b in d2d_all),
        "failed": failures,
        "first_event_ms": _quantiles([s["first_event_ms"] for s in good]),
        "post_handler_ms": _quantiles([s["post_handler_ms"] for s in good]),
        "sse_delivery_ms": _quantiles([s["sse_delivery_ms"] for s in good]),
        "server_side_ms": _quantiles([v for v in (s.get("server_side_ms") for s in good) if v is not None]),
        "delivery_ms": _quantiles([v for v in (s.get("delivery_ms") for s in good) if v is not None]),
        # #23 的口径：**事件生成 → 客户端交付**（校验 opaque cursor 与 durable sequence/scope；起点在 BEGIN IMMEDIATE
        # 之前，所以这段含写锁与 commit，见 `generation_to_delivery_ms`）。旧 `first_event_ms`
        # 保留作诊断，但**不再当预算那行** —— §3.10 已证明桩秒回时它量的是回合跑完 + 送达常数。
        "generation_to_delivery_progress_ms": _quantiles(
            [ms for b in d2d_good for name, ms in b.get("pairs", []) if name in PROGRESS_EVENTS]
        ),
        "generation_to_delivery_progress_n": sum(
            sum(1 for name, _ in b.get("pairs", []) if name in PROGRESS_EVENTS) for b in d2d_good),
        # 正文 delta 帧单独一行：它背着"每一帧都等一次模型"，与「作者什么时候看得见进度」不同一格。
        "generation_to_delivery_delta_ms": _quantiles(
            [ms for b in d2d_good for name, ms in b.get("pairs", []) if name not in PROGRESS_EVENTS]
        ),
        "generation_to_delivery_delta_n": sum(
            sum(1 for name, _ in b.get("pairs", []) if name not in PROGRESS_EVENTS) for b in d2d_good),
        "generation_to_delivery_n": sum(len(b.get("pairs", [])) for b in d2d_good),
        "first_delta_ms": _quantiles([s["first_delta_ms"] for s in good]),
        "turn_wall_ms": _quantiles([s["turn_ms"] for s in good]),
        "delta_frames_per_turn": sorted({s["delta_frames"] for s in good}),
        "delta_chars_per_turn": sorted({s.get("delta_chars", 0) for s in good}),
        "delta_lengths_first": (good[0].get("delta_lengths") or [])[:12] if good else [],
        "delta_payload_sample": (good[0].get("delta_raw_first") or [""])[0] if good else "",
        "inter_delta_gap_ms": _quantiles(gaps),
        "event_sequence_example": good[0]["event_names"] if good else [],
        "delivery_by_event_first": good[0].get("delivery_by_event_ms", {}) if good else {},
        "row_gaps_first": good[0].get("row_gaps_ms", {}) if good else {},
        "delivery_by_event_p50": {
            name: round(statistics.median(
                [s["delivery_by_event_ms"][name] for s in good if name in s.get("delivery_by_event_ms", {})]
            ), 2)
            for name in ORDERED_ROWS
            if any(name in s.get("delivery_by_event_ms", {}) for s in good)
        },
        "raw_samples": samples,
    }


def _run_pass(shape: str, answer: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """一个形状一趟：独立一次性 vault + 独立 stub + 若干 uvicorn 进程。"""
    vault = Path(tempfile.mkdtemp(prefix=f"storyide-p06-{shape}-"))
    samples: list[dict[str, Any]] = []
    failures: list[str] = []
    try:
        with StubProvider(
            text=answer,
            chunk_size=CHUNK,
            delay_seconds=STUB_DELAY,
            stream_frames=True,
        ) as stub:
            _seed_vault(vault, stub.base_url)
            control = _control_group(stub.base_url)
            _log(f"[{shape}] 对照组（直连 stub）帧数 {control['frames']}，帧间隔 {_quantiles(control['gaps_ms'])}")
            for index in range(PROCESSES):
                port = _free_port()
                env = {**os.environ, "NOTES_DIR": str(vault), "PYTHONPATH": str(REPO),
                       "STORYIDE_PROVIDER_CONFIG_FILE": str(vault / "providers.json"),
                       "OPENCODE_AUTH_FILE": str(vault / "opencode-auth.json")}
                log_path = vault / f"uvicorn-{index}.log"
                with log_path.open("wb") as log:
                    proc = subprocess.Popen(
                        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
                         "--port", str(port), "--log-level", "warning"],
                        cwd=str(REPO), env=env, stdout=log, stderr=subprocess.STDOUT,
                    )
                try:
                    try:
                        _wait_ready(port, proc)
                    except Exception as exc:
                        failures.append(f"proc{index} 启动失败: {exc} / 日志尾: {_tail(log_path)}")
                        break
                    base = f"http://127.0.0.1:{port}/api"
                    for turn in range(TURNS_PER_PROCESS):
                        try:
                            sample = _measure_turn(port, base)
                        except Exception as exc:
                            failures.append(f"proc{index} turn{turn}: {type(exc).__name__}: {exc}")
                            continue
                        if turn < DROP_FIRST_PER_PROCESS:
                            continue
                        sample["process"] = index
                        samples.append(sample)
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
    finally:
        shutil.rmtree(vault, ignore_errors=True)
    control_summary = {
        "frames": control["frames"],
        "content_frames": control["content_frames"],
        "gaps_ms": _quantiles(control["gaps_ms"]),
        "note": "桩逐帧写出且不加延迟；直连的帧间隔是绕过 StoryIDE 转发的下界，不是生产到达节奏",
    }
    return _summarize(samples, failures), control_summary


def _tail(path: Path, lines: int = 20) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError as exc:
        return f"<读不到日志: {exc}>"


_KNOBS = (
    "P06_OUT（必填：样本文件名）P06_PROCESSES P06_TURNS P06_DROP_FIRST P06_TIMEOUT "
    "P06_CHUNK P06_STUB_DELAY P06_READER P06_TCP_NODELAY P06_SHAPES（逗号分隔：short / long）"
)


def _shapes_selected() -> dict[str, str]:
    """`P06_SHAPES` 挑形状；**不写就两个都跑**。

    为什么要有这个旋钮：注入等待（`P06_STUB_DELAY ≥ 200 ms`）那一扇窗口里，长答是
    130 帧 × 250 ms ≈ 33 秒/回合，跑够 n 要一小时以上；而 #23 那格要的进度帧在短答里
    一样会出现。省时间可以，**偷偷换口径不行** —— 所以跑到的形状要落进 `conditions`。
    """
    pick = [s.strip() for s in os.environ.get("P06_SHAPES", "").split(",") if s.strip()]
    if not pick:
        return dict(SHAPES)
    if unknown := [s for s in pick if s not in SHAPES]:
        raise SystemExit(f"[p06-perf] 拒绝测量：未知形状 {unknown}，可选 {sorted(SHAPES)}")
    return {s: SHAPES[s] for s in pick}


def _check_invocation(argv: list[str]) -> int | None:
    """返回退出码；None 才允许开测。

    两条规则各对应一件在这台机器上真发生过的事：
    1. 脚本原先不读 argv，所以一句 `--help` 直接开了一次测量；
    2. 默认输出名 `p06-stream-baseline.json` 是 §3.8 钉版那一份样本，已经被两次复测冲掉过
       （perf 文档 §3.9 第 3 条）—— 光写进文档没守住，所以改成拒绝。
    """
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__.strip() + f"\n\n旋钮（全部走环境变量）：{_KNOBS}")
        return 0
    if unknown := [a for a in argv if a not in ("-h", "--help")]:
        print(f"[p06-perf] 拒绝测量：未理解的参数 {unknown}。本脚本没有位置参数，"
              f"旋钮全部走环境变量：{_KNOBS}", file=sys.stderr)
        return 2
    if not os.environ.get("P06_OUT", "").strip():
        print("[p06-perf] 拒绝测量：必须用 P06_OUT 给这份样本起名，默认名会覆盖 §3.8 钉版那一份。",
              file=sys.stderr)
        return 2
    return None


def main() -> int:
    if (code := _check_invocation(sys.argv[1:])) is not None:
        return code
    cores = os.cpu_count() or 1
    load1 = os.getloadavg()[0]
    threshold = _quiet_threshold(cores)
    if threshold is None:
        _log(f"拒绝测量：P06_QUIET_LOAD1 = {os.environ.get('P06_QUIET_LOAD1')!r} 不是正数。"
             "写错这一格等于「你以为设了一个门，实际跑的是另一个门」。")
        return 2
    if not _load_gate(load1, cores):
        _log(f"拒绝测量：1 分钟负载 {load1:.2f} ≥ 核数 {cores}（硬门：机器爆了）")
        return 2
    _log(f"起始负载 {load1:.2f}（硬门 < {cores}；安静门窗口峰值 < {threshold}）；"
         f"每形状 {PROCESSES} 进程 × {TURNS_PER_PROCESS} 回合"
         f"（丢每进程首 {DROP_FIRST_PER_PROCESS} 个）；stub 帧大小 {CHUNK} 字符")

    passes: dict[str, Any] = {}
    shapes = _shapes_selected()
    with _LoadSampler() as sampler:
        for shape, answer in shapes.items():
            summary, control = _run_pass(shape, answer)
            passes[shape] = {"answer_chars": len(answer), "control": control, **summary}
            _log(f"[{shape}] 首事件 {summary['first_event_ms']}")
            _log(f"[{shape}] 首事件拆解 POST {summary['post_handler_ms']} / SSE 送达 {summary['sse_delivery_ms']}")
            _log(f"[{shape}] 拆分：服务端 {summary['server_side_ms']} / 生成→客户端 {summary['delivery_ms']}")
            _log(f"[{shape}] #23 生成→交付（进度帧）{summary['generation_to_delivery_progress_ms']}"
                 f" n={summary['generation_to_delivery_progress_n']}")
            _log(f"[{shape}] #23 生成→交付（正文帧）{summary['generation_to_delivery_delta_ms']}"
                 f" n={summary['generation_to_delivery_delta_n']}")
            _log(f"[{shape}] #23 记录侧：id 错配 {summary['delivery_id_mismatches']}，"
                 f"时钟异常 {summary['delivery_clock_anomalies']}，本形状换算漂移 {summary['clock_spread_s']} s")
            _log(f"[{shape}] 首个 delta {summary['first_delta_ms']} / 帧数分布 {summary['delta_frames_per_turn']}")
            _log(f"[{shape}] 帧间隔 {summary['inter_delta_gap_ms']} / 整回合 {summary['turn_wall_ms']}")
            _log(f"[{shape}] 事件序列样例 {summary['event_sequence_example']}")
            _log(f"[{shape}] 逐事件送达 P50 {summary['delivery_by_event_p50']}")
            _log(f"[{shape}] 首个回合行间隔 {summary['row_gaps_first']}")

    report = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "conditions": {
            "python": sys.version.split()[0],
            "interpreter": sys.executable,
            "cores": cores,
            "load1": round(load1, 3),
            "stub_chunk_size": CHUNK,
            "stub_delay_seconds": STUB_DELAY,
            "stub_stream_mode": "frame-by-frame",
            "client_tcp_nodelay": TCP_NODELAY,
            "sse_reader": READER,
            "processes": PROCESSES,
            "turns_per_process": TURNS_PER_PROCESS,
            "dropped_first_per_process": DROP_FIRST_PER_PROCESS,
            # 形状是不是全跑了，直接决定这份样本能不能拿去对 §3.2 那三条预算 —— 落进条件里，
            # 不靠我记得在报告正文里写一句。
            "shapes_run": sorted(shapes),
            "shapes_available": sorted(SHAPES),
            "shapes_narrowed_by_env": sorted(SHAPES) != sorted(shapes),
            "vault": "每形状一个一次性临时目录，跑完删除；未触碰 data/.storyide/",
            "transport": "真 uvicorn 子进程 + 真 socket + 真 SSE 解析（不是 ASGITransport 捷径）",
            "provider": "本地 OpenAI 形状桩 tests/stub_openai_server.py，逐帧发送，不是真 Provider（§8 第 4 条另报告）",
        },
        "delta_coalescing_policy": {
            "code": "backend/agent_service_streaming.py#_record_harness_event + backend/agent_runtime/provider.py#OpenAICompatStream",
            "rule": "每回合首个 assistant delta 立即发送；后续增量累计到 1024 字符或等待 50 ms 刷新；遇非正文帧及终态先刷新",
            "consequence": "短回答可在终态前交付首段正文；逐 token 帧开销仍不适用于当前路径",
        },
        "passes": passes,
    }
    quiet = _quiet_state(sampler.samples, threshold)
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    # 输出名可由环境指定：基线（钉版）与 .venv 对照是两份不同的东西，
    # 不能用一个文件复制成另一个 —— 第一版就这么造出了一个「两份字节相同、标签不同」的假对照。
    out = FIXTURE_DIR / os.environ["P06_OUT"]
    return _finish(report, quiet, out)


if __name__ == "__main__":
    sys.exit(main())
