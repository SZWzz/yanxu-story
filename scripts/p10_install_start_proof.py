#!/usr/bin/env python3
"""P10 的那一格硬性验证：把 wheel 装进一个干净目录，在**仓库外**启动它并答一个真请求。

计划 §8 要求「wheel 必须包含新子包，并在仓库外的干净环境安装启动验证，不能借源码路径导入」。
`scripts/p01_packaging_proof.sh` 证的是 packages 清单会不会静默丢子包（合成项目，不装依赖）；
这里证的是另一半：装好的发行物**跑不跑得起来**。两件事都要，因为仓库根的 `config.yaml` 与
`VERSION` 都不进 wheel（第 3 步会把它测出来），而 `backend.main` 在导入期就要读它们 ——
2026-09-22 之前它是在导入期直接抛 FileNotFoundError 的。

为什么用 `pip install --target` 而不是新建 venv：新 venv 要重装整套依赖（慢，且要网络），
而本步要证的只是「装好的那份代码自己起得来、不回头找源码树」。依赖是否齐全由
`docs/implementation/v0.6.0-p01-perf-packaging-baseline.md` §4 那份 requirements-only 干净环境
证明负责，那一格跑的是另一件事。

用法：`.venv/bin/python scripts/p10_install_start_proof.py`
退出码：0 全部断言成立；1 任一断言不成立；2 环境/构建本身失败。
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
REPORT_PATH = REPO / "docs" / "implementation" / "fixtures" / "p01-perf" / "p10-install-start.json"
START_TIMEOUT_S = 40.0
# 真实库的哨兵文件：本脚本一个字节都不该写到 data/.storyide 里。
REAL_VAULT = REPO / "data" / ".storyide" / "story.sqlite3-wal"

CLAIMS: list[dict[str, Any]] = []


def claim(name: str, ok: bool, detail: Any) -> None:
    CLAIMS.append({"claim": name, "ok": bool(ok), "detail": detail})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if not ok:
        print("        ^ 断言不成立", file=sys.stderr)


def run(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=600)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 10.0) -> tuple[int, Any]:
    """返回 (HTTP 状态码, 解析后的 body 或前 200 字文本)。"""
    payload = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=payload, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(response.status)
            text = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", "replace")[:200]
    except OSError as exc:
        return 0, f"{type(exc).__name__}: {exc}"
    try:
        return status, json.loads(text)
    except json.JSONDecodeError:
        return status, text[:200]


def vault_stamp() -> dict[str, int] | None:
    if not REAL_VAULT.exists():
        return None
    stat = REAL_VAULT.stat()
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def main() -> int:
    # resolve()：macOS 的 /var 是 /private/var 的软链接，子进程里 `Path.cwd()` 拿回来的是
    # 解析过的路径，不解析两边就对不上（第一次跑就在这里红了一次）。
    work = Path(tempfile.mkdtemp(prefix="p10-install-proof-")).resolve()
    out = work / "out"
    site = out / "site"
    run_dir = work / "run"  # 仓库外的那个「干净环境」
    out.mkdir(parents=True)
    site.mkdir(parents=True)
    run_dir.mkdir(parents=True)
    server_log = None
    server: subprocess.Popen[bytes] | None = None
    wheel: Path | None = None
    try:
        print(f"[1/6] 构建 wheel（{REPO}）")
        built = run([sys.executable, "-m", "pip", "wheel", str(REPO), "--no-deps", "-w", str(out)])
        wheels = glob.glob(str(out / "*.whl"))
        if not wheels:
            print(built.stderr[-3000:], file=sys.stderr)
            return 2
        wheel = Path(wheels[0])
        print(f"      {wheel.name}")

        print("[2/6] 装进干净目录（pip install --no-deps --target）")
        installed = run([sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(site), str(wheel)])
        if installed.returncode != 0:
            print(installed.stderr[-3000:], file=sys.stderr)
            return 2

        names = zipfile.ZipFile(wheel).namelist()
        print("[3/6] 发行物形状")
        claim("wheel 含 backend.agent_core 子包", any("backend/agent_core/" in n for n in names),
              f"{sum(1 for n in names if 'backend/agent_core/' in n)} 条")
        claim("wheel 含 backend.agent_runtime 子包", any("backend/agent_runtime/" in n for n in names),
              f"{sum(1 for n in names if 'backend/agent_runtime/' in n)} 条")
        # 本脚本从**工作树**构建，所以它看不见「文件存在但没进版本库」这一类缺口：
        # 一个只 clone HEAD 的环境拿不到这些模块，而这里的 16 条断言照样全绿。
        # 2026-09-22 实测：整个 backend/agent_core 与 backend/agent_runtime 从未 git add，
        # 而 pyproject.toml 的 packages 已经把它们声明成发行包的一部分。这里把它印出来，
        # 并写进报告的 git_worktree_blind_spot —— 判据不做红绿，因为那是作者的提交决定。
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "backend/agent_core", "backend/agent_runtime"],
            cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).stdout.split()
        tracked = subprocess.run(
            ["git", "ls-files", "backend/agent_core", "backend/agent_runtime"],
            cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).stdout.split()
        blind_spot = {"tracked_runtime_files": len(tracked), "untracked_runtime_files": len(untracked)}
        print(f"[3/6] 版本库覆盖：已跟踪 {len(tracked)} / 未跟踪 {len(untracked)}"
              f"{'  ⇒ 工作树里能装，干净 clone 装不出' if untracked and not tracked else ''}")
        claim("wheel 不含仓库根 config.yaml/VERSION（所以导入必须能找到别处的配置）",
              not any(n.endswith("config.yaml") or n.endswith("VERSION") for n in names),
              [n for n in names if n.endswith(("config.yaml", "VERSION"))] or "确实没有")
        dist_infos = [d.name for d in site.iterdir() if d.name.endswith(".dist-info")]
        claim("安装后有发行元数据（版本号的唯一来源）", len(dist_infos) == 1, dist_infos)

        print("[4/6] 在仓库外导入，并核对导入的到底是哪份代码")
        env = dict(os.environ)
        # 配置故意**不**放在运行目录里：否则「env 变量指得到」和「工作目录找得到」两条路
        # 就分不清了（两条都得单独证，见下面的 probe/probe_b）。
        conf_dir = work / "conf"
        conf_dir.mkdir()
        config = conf_dir / "config.yaml"
        config.write_text((REPO / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        env.update(
            {
                "PYTHONPATH": str(site),
                "STORYIDE_CONFIG_FILE": str(config),
                "NOTES_DIR": str(run_dir / "vault"),
                "PLUGINS_DIR": str(run_dir / "plugins"),
                "AUTHENTICATION_ENABLED": "false",
                "PYDANTIC_AI_NO_BANNER": "1",
                "STORYIDE_PROVIDER_CONFIG_FILE": str(run_dir / "providers.json"),
                "OPENCODE_AUTH_FILE": str(run_dir / "opencode-auth.json"),
            }
        )
        env.pop("PYTHONHOME", None)
        # #24 的正面证据：入口点不是「声明了就算」，要能在**仓库外**的中立目录 load 成可调用对象。
        # 头一版这里查的是 `run:main` —— 那条从 wheel 里根本不存在，load 出来是 ModuleNotFoundError
        # （三条独立路径都证过：entry_point.load / RECORD 里没有 run.py / find_spec('run') MISSING）。
        print("[4/6] console script 能否 load（#24）")
        eps_code = (
            "import json\n"
            "from importlib.metadata import entry_points\n"
            "eps = {e.name: e for e in entry_points(group='console_scripts')}\n"
            "out = {}\n"
            "for name in ('storyide', 'storyide-mcp'):\n"
            "    e = eps.get(name)\n"
            "    if e is None:\n"
            "        out[name] = ['<未声明>', 'MISSING']\n"
            "        continue\n"
            "    try:\n"
            "        fn = e.load()\n"
            "        out[name] = [e.value, callable(fn), getattr(fn, '__module__', '?')]\n"
            "    except Exception as exc:\n"
            "        out[name] = [e.value, f'LOAD FAILED: {type(exc).__name__}: {exc}']\n"
            "print(json.dumps(out))"
        )
        eps_probe = run([sys.executable, "-c", eps_code], cwd=run_dir, env=env)
        try:
            entry_points_loaded = json.loads(eps_probe.stdout.strip().splitlines()[-1])
        except Exception:
            entry_points_loaded = {}
        claim(
            "两条 console script 都从中立目录 load 成可调用对象",
            len(entry_points_loaded) == 2
            and all(isinstance(v, list) and len(v) == 3 and v[1] is True for v in entry_points_loaded.values()),
            entry_points_loaded,
        )
        claim(
            "`storyide` load 到的是发行物里的 backend.cli（不是仓库根那个装不出去的 run.py）",
            entry_points_loaded.get("storyide", [None, None, None])[2] == "backend.cli",
            entry_points_loaded.get("storyide"),
        )
        probe_code = (
            "import backend.main as m, backend.agent_core.agent_loop as loop, backend.agent_runtime.runner as runner\n"
            "import json\n"
            "print(json.dumps({'main': m.__file__, 'loop': loop.__file__, 'runner': runner.__file__,"
            " 'version': m.config['app']['version'], 'ui': m._ui_index() is not None,"
            " 'loaded_from': str(m.config_path)}))"
        )
        probe = run([sys.executable, "-c", probe_code], cwd=run_dir, env=env)
        if probe.returncode != 0:
            print(probe.stderr[-3000:], file=sys.stderr)
            claim("仓库外可导入 backend.main", False, probe.stderr[-400:])
            return 1
        imported = json.loads(probe.stdout.strip().splitlines()[-1])
        claim("STORYIDE_CONFIG_FILE 指到运行目录之外也读得到",
              imported["loaded_from"] == str(config), imported["loaded_from"])
        claim("导入的是安装的那份 main，不是源码树", imported["main"].startswith(str(site)), imported["main"])
        claim("agent_core.agent_loop 来自安装的那份", imported["loop"].startswith(str(site)), imported["loop"])
        claim("agent_runtime.runner 来自安装的那份", imported["runner"].startswith(str(site)), imported["runner"])
        claim("没有 VERSION 文件时版本号来自发行元数据",
              imported["version"] == wheel.name.split("-")[1], imported["version"])
        claim("前端产物不在安装包里，且被如实报告为未构建", imported["ui"] is False, imported["ui"])

        # 第二条路：不给 env 变量，只把配置放在运行目录 —— 这是装好之后最常见的跑法
        # （`cd /srv/storyide && uvicorn backend.main:app`）。
        shutil.copyfile(config, run_dir / "config.yaml")
        env_b = dict(env)
        env_b.pop("STORYIDE_CONFIG_FILE")
        probe_b = run([sys.executable, "-c", probe_code], cwd=run_dir, env=env_b)
        body_b = probe_b.stdout.strip().splitlines()[-1] if probe_b.returncode == 0 else ""
        claim("没有 env 变量时，工作目录里的 config.yaml 也算",
              probe_b.returncode == 0 and json.loads(body_b or "{}").get("loaded_from")
              == str(run_dir / "config.yaml"),
              probe_b.stderr[-200:] if probe_b.returncode else json.loads(body_b)["loaded_from"])

        print("[5/6] 启动 uvicorn 并打真请求")
        before = vault_stamp()
        port = free_port()
        server_log = open(work / "uvicorn.log", "wb")
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=run_dir,
            env=env,
            stdout=server_log,
            stderr=server_log,
        )
        deadline = time.time() + START_TIMEOUT_S
        health = (0, "")
        while time.time() < deadline:
            if server.poll() is not None:
                break
            health = request_json("GET", f"http://127.0.0.1:{port}/health")
            if health[0] == 200:
                break
            time.sleep(0.25)
        claim("/health 答 200", health[0] == 200, health[0])
        claim("服务进程活着", server.poll() is None, f"returncode={server.poll()}")
        created = request_json("POST", f"http://127.0.0.1:{port}/api/agent/sessions", {})
        session_id = created[1].get("id") if isinstance(created[1], dict) else None
        claim("POST /api/agent/sessions 建成一个会话（写进临时 vault）",
              created[0] in (200, 201) and isinstance(session_id, str) and session_id.startswith("agent_session_"),
              f"{created[0]} {str(session_id)[:40]}")
        listed = request_json("GET", f"http://127.0.0.1:{port}/api/agent/sessions")
        claim("GET /api/agent/sessions 读得回刚建的那一条",
              listed[0] == 200 and isinstance(listed[1], dict)
              and any(row.get("id") == session_id for row in listed[1].get("sessions", [])),
              f"{listed[0]} 共 {len(listed[1].get('sessions', [])) if isinstance(listed[1], dict) else '?'} 条")
        claim("写入落在仓库外的临时 vault，没有碰真实库",
              (run_dir / "vault").exists() and vault_stamp() == before,
              {"临时 vault 已建": (run_dir / "vault").exists(), "真实库哨兵未变": vault_stamp() == before})

        print("[6/6] 收尾")
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()
        if server_log is not None:
            server_log.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)

    failed = [row["claim"] for row in CLAIMS if not row["ok"]]
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version.split()[0],
        "platform": f"{sys.platform}",
        "wheel": wheel.name if wheel else None,
        "conditions": {
            "install": "pip wheel . --no-deps 然后 pip install --no-deps --target，运行目录在仓库外（tempfile.mkdtemp）",
            "config": "仓库根 config.yaml 的副本，经 STORYIDE_CONFIG_FILE 指过去；版本号无 VERSION 文件可读，来自 dist-info",
            "vault": "NOTES_DIR/PLUGINS_DIR 指向运行目录，真实 data/.storyide 只做 mtime+size 哨兵比对",
            "why_not_fresh_venv": "依赖齐全那一格由 perf/packaging 文档 §4 的 requirements-only 环境证明负责",
        },
        "claims": CLAIMS,
        "git_worktree_blind_spot": blind_spot,
        "ok": not failed,
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n[install-proof] {'全部成立' if not failed else '不成立：' + '；'.join(failed)}")
    print(f"[install-proof] 报告：{REPORT_PATH.relative_to(REPO)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
