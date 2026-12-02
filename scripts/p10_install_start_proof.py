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
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import urllib.parse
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
CLAIMS: list[dict[str, Any]] = []


def claim(name: str, ok: bool, detail: Any) -> None:
    CLAIMS.append({"claim": name, "ok": bool(ok), "detail": detail})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if not ok:
        print("        ^ 断言不成立", file=sys.stderr)


def _harness_pins() -> dict[str, str]:
    """读发行物 pin（版本/digest）。不 import 项目包，也不依赖安装环境。"""
    import importlib.util

    path = REPO / "scripts" / "harness_artifact_pins.py"
    spec = importlib.util.spec_from_file_location("harness_artifact_pins", path)
    assert spec and spec.loader, f"无法载入 {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return {
        "version": module.HARNESS_VERSION,
        "sha256": module.HARNESS_WHEEL_SHA256,
        "filename": module.HARNESS_WHEEL_FILENAME,
    }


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
        status = int(exc.code)
        text = exc.read().decode("utf-8", "replace")
    except OSError as exc:
        return 0, f"{type(exc).__name__}: {exc}"
    try:
        return status, json.loads(text)
    except json.JSONDecodeError:
        return status, text[:200]


def _expected_runtime_python_files(repo: Path = REPO) -> set[str]:
    """Return all .py files whose containing package is explicitly declared for the wheel."""
    pyproject = (repo / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r"(?m)^packages\s*=\s*\[([^\]]*)\]", pyproject)
    if match is None:
        raise ValueError("pyproject.toml has no explicit setuptools packages list")
    packages = {item.strip().strip("\"'") for item in match.group(1).split(",") if item.strip()}
    expected: set[str] = set()
    for package in packages:
        package_dir = repo.joinpath(*package.split("."))
        if not package_dir.is_dir():
            continue
        for path in package_dir.glob("*.py"):
            if path.is_file() and "__pycache__" not in path.parts:
                expected.add(path.relative_to(repo).as_posix())
    return expected


def _missing_runtime_python_files(wheel_names: set[str] | list[str], repo: Path = REPO) -> set[str]:
    """Catch a wheel that declares a package but silently omits one of its modules."""
    return _expected_runtime_python_files(repo) - set(wheel_names)


def _runtime_python_files_missing_from_index(repo: Path = REPO) -> set[str]:
    """Find wheel module sources that a clean clone of this index could not contain."""
    expected = _expected_runtime_python_files(repo)
    tracked = subprocess.run(
        ["git", "ls-files", "--", "backend", "mcp_server", "plugins"],
        cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if tracked.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {tracked.stderr[-400:]}")
    return expected - set(tracked.stdout.splitlines())


def _git_worktree_is_clean(repo: Path = REPO) -> bool:
    """Require the snapshot being proved to match its index and contain no untracked files."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return result.returncode == 0 and not result.stdout.strip()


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

        with zipfile.ZipFile(wheel) as archive:
            names = archive.namelist()
        print("[3/6] 发行物形状")
        missing_modules = sorted(_missing_runtime_python_files(names))
        claim("wheel 包含显式 setuptools 包中的所有 Python 模块", not missing_modules, missing_modules)
        claim("wheel 含 backend.agent_core 子包", any("backend/agent_core/" in n for n in names),
              f"{sum(1 for n in names if 'backend/agent_core/' in n)} 条")
        claim("wheel 含 backend.agent_runtime 子包", any("backend/agent_runtime/" in n for n in names),
              f"{sum(1 for n in names if 'backend/agent_runtime/' in n)} 条")
        expected_sources = _expected_runtime_python_files()
        missing_from_index = sorted(_runtime_python_files_missing_from_index())
        blind_spot = {
            "tracked_runtime_python_files": len(expected_sources) - len(missing_from_index),
            "runtime_python_files_missing_from_index": len(missing_from_index),
            "missing_index_paths": missing_from_index,
        }
        print(f"[3/6] 版本库覆盖：已跟踪 {blind_spot['tracked_runtime_python_files']} / "
              f"未入索引 {len(missing_from_index)}")
        claim("所有发行模块源码均已纳入 Git 索引", not missing_from_index, missing_from_index)
        worktree_clean = _git_worktree_is_clean()
        claim("安装证明从干净的 Git 工作树构建", worktree_clean,
              "clean" if worktree_clean else "工作树含暂存、未暂存或未跟踪改动")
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
            "eps = {e.name: e for e in entry_points(group='console_scripts') "
            "if e.dist and e.dist.metadata.get('Name', '').lower().replace('_', '-') == 'yanxu-story'}\n"
            "out = {}\n"
            "for name in ('yanxu-story', 'storyide', 'storyide-mcp'):\n"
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
            "三条 console script 都从中立目录 load 成可调用对象",
            len(entry_points_loaded) == 3
            and all(isinstance(v, list) and len(v) == 3 and v[1] is True for v in entry_points_loaded.values()),
            entry_points_loaded,
        )
        claim(
            "`storyide` load 到的是发行物里的 backend.cli（不是仓库根那个装不出去的 run.py）",
            (entry_points_loaded.get("storyide") or [None, None, None])[2] == "backend.cli",
            entry_points_loaded.get("storyide"),
        )
        claim(
            "`yanxu-story` load 到的是发行物里的 backend.cli",
            (entry_points_loaded.get("yanxu-story") or [None, None, None])[2] == "backend.cli",
            entry_points_loaded.get("yanxu-story"),
        )
        probe_code = (
            "import backend.main as m, backend.agent_core.agent_loop as loop, backend.agent_runtime.runner as runner\n"
            "import yanxu_harness\n"
            "import json\n"
            "print(json.dumps({'main': m.__file__, 'loop': loop.__file__, 'runner': runner.__file__,"
            " 'harness': yanxu_harness.__file__, 'harness_version': yanxu_harness.__version__,"
            " 'version': m.config['app']['version'], 'ui': m._ui_index() is not None,"
            " 'static_root': str(m.app.state.static_root), 'loaded_from': str(m.config_path)}))"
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
        # HA01 起唯一模型循环**不再**由宿主 wheel 提供：它来自随仓库提供的 harness 发行物
        # （vendor/harness 里那一份，版本与 digest 钉在 scripts/harness_artifact_pins.py）。
        # 这里改成验证「来自已安装发行物、且就是那棵树里的 agent_loop」，而不是「在宿主 site 里」。
        pins = _harness_pins()
        harness_root = Path(imported["harness"]).resolve().parent
        claim(
            "唯一模型循环来自已安装的 harness 发行物（不是项目内冻结副本）",
            imported["harness_version"] == pins["version"]
            and Path(imported["loop"]).resolve() == harness_root / "core" / "agent_loop.py"
            and "packages/agent-harness" not in imported["loop"],
            {"loop": imported["loop"], "harness": imported["harness"],
             "harness_version": imported["harness_version"], "pinned": pins["version"]},
        )
        claim("agent_runtime.runner 来自安装的那份", imported["runner"].startswith(str(site)), imported["runner"])
        claim("静态根定位到发行目录相邻的 frontend/dist",
              imported["static_root"] == str(site / "frontend" / "dist"), imported["static_root"])
        claim("没有 VERSION 文件时版本号来自发行元数据",
              imported["version"] == wheel.name.split("-")[1], imported["version"])
        claim("前端产物不在安装包里，且被如实报告为未构建", imported["ui"] is False, imported["ui"])

        mcp_code = (
            "import importlib, json, sys; importlib.import_module('mcp_server'); "
            "print(json.dumps({'module': importlib.import_module('mcp_server').__file__, "
            "'backend_main_loaded': 'backend.main' in sys.modules, "
            "'story_store_loaded': 'backend.story_state' in sys.modules}))"
        )
        mcp_probe = run([sys.executable, "-c", mcp_code], cwd=run_dir, env=env)
        try:
            mcp_identity = json.loads(mcp_probe.stdout.strip().splitlines()[-1])
        except Exception:
            mcp_identity = {}
        claim("已安装 MCP 入口从 wheel 加载且不创建第二个故事服务",
              mcp_probe.returncode == 0
              and str(mcp_identity.get("module", "")).startswith(str(site / "mcp_server"))
              and mcp_identity.get("backend_main_loaded") is False
              and mcp_identity.get("story_store_loaded") is False,
              mcp_identity or mcp_probe.stderr[-400:])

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
        base_url = f"http://127.0.0.1:{port}"
        while time.time() < deadline:
            if server.poll() is not None:
                break
            health = request_json("GET", f"{base_url}/health")
            if health[0] == 200:
                break
            time.sleep(0.25)
        claim("/health 答 200", health[0] == 200, health[0])
        claim("服务进程活着", server.poll() is None, f"returncode={server.poll()}")
        ui_response = request_json("GET", f"{base_url}/")
        claim("wheel 未携带前端时，根页面清楚返回未构建状态",
              ui_response[0] == 503 and isinstance(ui_response[1], dict)
              and ui_response[1].get("code") == "ui_not_built",
              f"{ui_response[0]} {ui_response[1]}")
        created_project = request_json(
            "POST", f"{base_url}/api/story/projects",
            {"project_id": "r08-wheel-proof", "name": "R08 wheel proof"},
        )
        project_id = created_project[1].get("id") if isinstance(created_project[1], dict) else None
        claim("POST /api/story/projects 在临时 vault 创建项目",
              created_project[0] in (200, 201) and project_id == "r08-wheel-proof",
              f"{created_project[0]} {project_id}")
        listed_projects = request_json("GET", f"{base_url}/api/story/projects")
        claim("GET /api/story/projects 读回刚创建的项目",
              listed_projects[0] == 200 and isinstance(listed_projects[1], dict)
              and any(row.get("id") == project_id for row in listed_projects[1].get("projects", [])),
              f"{listed_projects[0]} {len(listed_projects[1].get('projects', [])) if isinstance(listed_projects[1], dict) else '?'} 个")
        project_query = urllib.parse.urlencode({"project_id": project_id or ""})
        created = request_json("POST", f"{base_url}/api/agent/sessions?{project_query}", {})
        session_id = created[1].get("id") if isinstance(created[1], dict) else None
        claim("POST /api/agent/sessions 建成一个会话（写进临时 vault）",
              created[0] in (200, 201) and isinstance(session_id, str) and session_id.startswith("agent_session_"),
              f"{created[0]} {str(session_id)[:40]}")
        listed = request_json("GET", f"{base_url}/api/agent/sessions?{project_query}")
        claim("GET /api/agent/sessions 读得回刚建的那一条",
              listed[0] == 200 and isinstance(listed[1], dict)
              and any(row.get("id") == session_id for row in listed[1].get("sessions", [])),
              f"{listed[0]} 共 {len(listed[1].get('sessions', [])) if isinstance(listed[1], dict) else '?'} 条")
        temp_vault_db = run_dir / "vault" / ".storyide" / "story.sqlite3"
        claim("项目与会话数据库只在仓库外的配置 vault 中创建",
              temp_vault_db.is_file() and (run_dir / "vault").is_dir(),
              {"temporary_vault": str(run_dir / "vault"), "database_created": temp_vault_db.is_file()})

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
            "install": "pip wheel . --no-deps 然后 pip install --no-deps --target，运行目录在仓库外（tempfile.mkdtemp）；所有存储路径指向该临时运行目录",
            "config": "仓库根 config.yaml 的副本，经 STORYIDE_CONFIG_FILE 指过去；版本号无 VERSION 文件可读，来自 dist-info",
            "vault": "STORYIDE_CONFIG_FILE、NOTES_DIR 与 PLUGINS_DIR 均指向仓库外的临时运行目录",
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
