"""T19 第 3 步（其一）：发布路径 —— 页面指出去的东西必须真的存在，镜像里不许带死重。

本机没有 docker daemon（`docker build` 的确切报错记在 progress），所以这些用例把
"镜像里会发生什么"拆成不需要 daemon 也能证的形状：页面引用的静态资源是否可达、
vendor 脚本落点是否在服务根之下、锁文件里的库是否还有人生效、Dockerfile 复制的源
是否真在 git 里。
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = REPO_ROOT / "Dockerfile"
QUALITY = REPO_ROOT / ".github" / "workflows" / "quality.yml"
VENDOR_LOCK = REPO_ROOT / "scripts" / "vendor_lock.json"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def _make_share(client) -> str:
    from backend.share import create_share_token

    notes = Path(main.get_project_notes_dir(main._story_project_id, create=True))
    (notes / "对外.md").write_text("# 对外\n公开分享的正文\n", encoding="utf-8")
    (notes / "out.md").write_text("# Out\npublic body\n", encoding="utf-8")
    return create_share_token(str(notes), "对外.md", "light")


def test_a_served_share_page_refuses_to_ship_an_empty_frame(client):
    """正文是浏览器里由 marked.js 拼出来的，库不在就等于发一个空壳 —— 那要说清楚。"""

    token = _make_share(client)

    refused = client.get(f"/share/{token}", params={"project_id": main._story_project_id})

    assert refused.status_code == 503
    detail = refused.json()["detail"]
    assert detail["code"] == "vendor_assets_missing"
    assert "scripts/vendor_assets.py" in detail["fix"]


def test_a_served_share_page_loads_only_local_libraries(client, vendored_export_assets):
    token = _make_share(client)

    served = client.get(f"/share/{token}", params={"project_id": main._story_project_id})

    assert served.status_code == 200, served.text
    assert "公开分享的正文" in served.text
    assert "/static/vendor/marked/marked.min.js" in served.text
    assert "cdn.jsdelivr.net" not in served.text
    assert "cdnjs.cloudflare.com" not in served.text


def test_a_vendored_install_previews_from_local_libraries(client, vendored_export_assets):
    notes = Path(main.get_project_notes_dir(main._story_project_id, create=True))
    (notes / "预览.md").write_text("# 预览\n正文\n", encoding="utf-8")

    served = client.get(
        "/api/export/预览.md", params={"project_id": main._story_project_id, "download": "false"}
    )

    assert served.status_code == 200, served.text
    assert "/static/vendor/marked/marked.min.js" in served.text
    assert "cdn.jsdelivr.net" not in served.text


def test_the_print_preview_refuses_without_the_offline_libraries(client):
    notes = Path(main.get_project_notes_dir(main._story_project_id, create=True))
    (notes / "预览.md").write_text("# 预览\n正文\n", encoding="utf-8")

    refused = client.get(
        "/api/export/预览.md", params={"project_id": main._story_project_id, "download": "false"}
    )

    assert refused.status_code == 503
    assert refused.json()["detail"]["code"] == "vendor_assets_missing"


def test_a_downloaded_export_has_to_render_anywhere(client):
    """下载走的文件离开这台机器，所以它必须自带可寻址的库，而不是指向我方 /static。"""

    _make_share(client)

    download = client.get(
        "/api/export/out.md", params={"project_id": main._story_project_id, "download": "true"}
    )

    assert download.status_code == 200, download.text
    assert "/static/vendor/" not in download.text
    assert "cdn.jsdelivr.net" in download.text


def test_downloading_a_chapter_with_a_chinese_name_works(client):
    """中文文件名是这部产品的主用法；头部只能装 latin-1，所以过去直接 500。"""

    notes = Path(main.get_project_notes_dir(main._story_project_id, create=True))
    (notes / "第七章-雪夜.md").write_text("# 第七章\n雪夜正文\n", encoding="utf-8")

    download = client.get(
        "/api/export/第七章-雪夜.md",
        params={"project_id": main._story_project_id, "download": "true"},
    )

    assert download.status_code == 200, download.text
    disposition = download.headers["content-disposition"]
    assert "filename*=UTF-8''%E7%AC%AC%E4%B8%83%E7%AB%A0-%E9%9B%AA%E5%A4%9C.html" in disposition
    disposition.encode("latin-1")  # 头部本身必须可编码


def test_a_note_title_cannot_inject_a_response_header():
    """文件名里出现引号或换行时，头部值只能是清洗后的那一段。"""

    headers = main._attachment_headers('a"b\r\nX-Injected: yes.html')
    value = headers["Content-Disposition"]

    assert "\r" not in value and "\n" not in value
    assert value.count('"') == 2  # 只剩包裹 ASCII 回退名的一对，注入无从收尾
    assert value.startswith('attachment; filename="')
    assert value.encode("latin-1")  # 头部本身可编码才算能发出去


def test_the_ascii_fallback_name_stays_usable():

    headers = main._attachment_headers("第七章.html")
    value = headers["Content-Disposition"]

    assert 'filename="___.html"' in value, value
    assert "filename*=UTF-8''%E7%AC%AC%E4%B8%83%E7%AB%A0.html" in value, value


def test_the_vendor_script_lands_where_the_server_can_serve_it():
    """`python scripts/vendor_assets.py` 是那条 503 给出的修复指令，落点必须可服务。"""

    import importlib.util

    spec = importlib.util.spec_from_file_location("vendor_assets", REPO_ROOT / "scripts" / "vendor_assets.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    static_root = main.resolve_static_root(REPO_ROOT)
    destined = Path(module.DEFAULT_DEST).resolve()
    under_static = static_root in destined.parents
    copied_by_vite = (REPO_ROOT / "frontend" / "public").resolve() in destined.parents
    assert under_static or copied_by_vite, (
        f"vendor 落在 {destined}，既不在静态根 {static_root} 下，也不会被 Vite 复制进 dist"
    )


# ── 锁与运行时一致 ─────────────────────────────────────────────────────────


def test_the_startup_log_names_the_same_list_the_routes_check(monkeypatch, tmp_path, caplog):
    """启动告警与路由 503 必须看同一份清单，否则一个说清楚另一个说错。"""

    import logging

    monkeypatch.setattr(main, "static_path", tmp_path)
    with caplog.at_level(logging.WARNING, logger="backend.main"):
        main._check_vendored_assets()

    reported = " ".join(record.getMessage() for record in caplog.records)
    assert f"{len(main._VENDORED_EXPORT_ASSETS)} of {len(main._VENDORED_EXPORT_ASSETS)}" in reported
    assert "vendor_assets.py" in reported
    for relative in main._VENDORED_EXPORT_ASSETS[:5]:
        assert relative in reported


def test_cdn_fallback_versions_match_the_vendor_lock():
    """注释说"两边要一致"，那就得有东西真的看着它。"""

    lock = json.loads(VENDOR_LOCK.read_text(encoding="utf-8"))
    export_source = (REPO_ROOT / "backend/export.py").read_text(encoding="utf-8")
    pairs = re.findall(
        r"https://(?:cdnjs\.cdnflare|cdnjs\.cloudflare|cdn\.jsdelivr)\.net/[^\s'\"]*?/([a-z0-9.+-]+[\w.-]*)\.[js|css|mjs]",
        export_source,
    )
    versions = set(re.findall(r"(?:libs/|npm/)([a-z0-9.@/-]+?)@?([0-9]+\.[0-9]+\.[0-9]+)", export_source))
    library_by_prefix = {
        "highlight.js": "highlight.js",
        "marked": "marked",
        "dompurify": "dompurify",
        "mathjax": "mathjax",
        "mermaid": "mermaid",
    }
    for name, version in sorted(versions):
        key = next((lock_key for prefix, lock_key in library_by_prefix.items() if prefix in name), None)
        if key is None or key not in lock:
            continue
        assert lock[key]["version"] == version, f"{key}: export.py 用 {version}，vendor_lock 是 {lock[key]['version']}"
    assert pairs or versions, "export.py 里没有 CDN 版本可核对，这条守卫就没测到东西"


def test_every_vendored_library_is_still_referenced_by_the_runtime():
    """镜像不该继续下载没人用的库。"""

    lock = json.loads(VENDOR_LOCK.read_text(encoding="utf-8"))
    runtime = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [
            *sorted((REPO_ROOT / "backend").glob("*.py")),
            *sorted((REPO_ROOT / "frontend" / "src").rglob("*.ts*")),
            *sorted((REPO_ROOT / "frontend" / "public").glob("*.html")),
        ]
    )
    dead = sorted(key for key in lock if key.replace(".", "_") not in runtime and key.split("/")[0] not in runtime)
    assert dead == [], f"锁里还有运行时不再引用的库：{dead}"


# ── Dockerfile / CI 的源必须真在版本库里 ───────────────────────────────────


def _copy_sources() -> list[str]:
    sources: list[str] = []
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("COPY") or "--from=" in stripped:
            continue
        parts = stripped.split()[1:]
        sources.extend(part for part in parts[:-1] if not part.startswith("--"))
    return sources


def _git(*args: str) -> list[str]:
    done = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [line for line in done.stdout.splitlines() if line]


def _covered_by(source: str, path: str) -> bool:
    bare = source.rstrip("/")
    return path == bare or path.startswith(bare + "/")


def test_dockerfile_only_copies_files_a_clean_checkout_has():
    """Dockerfile 的每个 COPY 源都要真在版本库里 —— 而且得**逐文件**核，看目录不算核。

    旧写法有两道错，是第五十七次在「HEAD + 待提交集」拼出的干净导出目录里实测出来的：

    1. `in_index("frontend/")` **恒为假**：目录名带尾斜杠时它拼出 `frontend//` 前缀，
       于是对着一个**全部都已入库**的树这条守卫照样红。原来那份 xfail 理由
       （"0.4.0 的前端仍未入库"）因此是假的 —— 红的是匹配器，不是仓库。
    2. 反过来的瞎点：目录级 COPY（`COPY backend ./backend`）只要目录里**有任何一个**文件在库里
       就放行，0.6.0 那批未入库的 `backend/agent_core/*` 正好被这种"看一眼目录"蒙混过去。

    现在的判据是「工作树里存在、被某个 COPY 源覆盖、却没进索引」的文件清单 —— 两道都堵住。
    """
    untracked = set(_git("ls-files", "--others", "--exclude-standard"))
    offenders = sorted(f"{source} ← {path}" for source in _copy_sources()
                       for path in untracked if _covered_by(source, path))
    assert offenders == [], (
        f"Dockerfile 要复制 git 里没有的东西（{len(offenders)} 个，列前 20）：\n  "
        + "\n  ".join(offenders[:20]))


def test_ci_and_docker_steps_name_no_dead_legacy_file():
    """RUN/COPY/npm 步骤里不许再出现被删掉的旧构建入口（注释里提到历史不算）。"""

    dead_tokens = ("app.js", "build.mjs", "esbuild", "html-minifier", "gate:app", "fonts:setup", "story-entity-picker")
    haystack = []
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#"):
            continue
        haystack.append(line)
    for line in QUALITY.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#"):
            continue
        haystack.append(line)
    hits = [token for token in dead_tokens if any(token in line for line in haystack)]
    assert hits == [], f"Docker/CI 的步骤仍在调用旧构建文件：{hits}"


SOURCE_ROOTS = ("frontend/src", "backend", "tests", "scripts", "mcp_server", "docs/reference")
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".mjs", ".css", ".html", ".json", ".toml", ".yaml", ".yml"}


def _ignored_paths(paths: list[str]) -> set[str]:
    """`git check-ignore` 的输入是路径，输出是其中被 ignore 规则挡住的那些。

    不用 `check=True`：一个都没挡住时 git 的退出码是 1，那是本守卫想要的结果。
    """
    if not paths:
        return set()
    done = subprocess.run(["git", "check-ignore", "--stdin"], cwd=REPO_ROOT, input="\n".join(paths),
                          capture_output=True, text=True)
    return {line for line in done.stdout.splitlines() if line}


def test_no_source_file_is_hidden_by_an_ignore_rule():
    """源码根之下**在盘上**的源文件，一个都不许被 `.gitignore` 挡住。

    这条管的是 typecheck 管不到的一半：`frontend/src/lib/utils.ts` 被一条裸写的 `lib/`
    （Python 打包模板带来的）挡在索引外，九份组件引它 —— 在作者机器上一直全绿，因为文件
    在盘上；`git clone` 出去的第一趟 typecheck 才断（CI 2026-09-24）。删掉那份文件不算修：
    下一条同样的规则照样能再藏一份。
    """
    on_disk = [path.as_posix() for root in SOURCE_ROOTS for path in (REPO_ROOT / root).rglob("*")
               if path.is_file() and path.suffix.lower() in SOURCE_SUFFIXES]
    tracked = {line for line in _git("ls-files")}
    offenders = sorted(_ignored_paths([p for p in on_disk if p not in tracked]))
    assert offenders == [], f"这些源码在盘上却进不了版本库：{offenders}"


def test_the_browser_gate_names_one_python_command():
    """浏览器门里那个后端解释器，全前端只许有一处字面量。

    CI 上这_gate_ 整门死于 `.venv/bin/python` 不存在（webServer 一处、每规格自己起后端又三处，
    四处各写一遍），而 2026-09-24 我第一次只修了 webServer 那一处 —— 本地一跑才发现另外 10 条
    用例照旧 `ENOENT`。**改对一处不等于改对四处**，所以这条数的就是字面量出现在几个文件里。
    """
    hits = sorted(
        str(path.relative_to(REPO_ROOT)).replace("\\", "/")
        for path in (REPO_ROOT / "frontend").rglob("*.ts")
        if "node_modules" not in path.parts
        and "'.venv/bin/python'" in path.read_text(encoding="utf-8")
    )
    assert hits == ["frontend/browser-tests/pythonCommand.ts"], (
        f"解释器字面量散到了 {len(hits)} 份文件里，只该有一份 fallback：{hits}")


PERF_SPEC = REPO_ROOT / "frontend" / "browser-tests" / "perf-budget.spec.ts"


def _spec_const(text: str, name: str) -> int:
    match = re.search(rf"const {name} = ([\d_]+);", text)
    assert match, f"perf-budget.spec.ts 里找不到常量 {name} —— 它改了名，这条守卫就该红而不是失明"
    return int(match.group(1).replace("_", ""))


def test_the_perf_budget_verdict_cannot_widen_itself_into_slack():
    """「条件不符就不作判定」是作者 2026-09-25 的裁定，但一道会自己放宽的门等于没有门。

    这一条钉三件事，都是这条门**自己**能被悄悄改坏的方向：
    * 判定阈值要落在讲得通的区间（2 核的 CI 该扣、10 核的作者机该判）；
    * 扣掉判定时仍有一个**有界**的上界兜底，不是「多少都算过」；
    * 对照臂那一条必须留在 if/else 之外 —— 它是「量具有没有真在量」的证据，
      一旦跟着进分支，一个坏掉的 harness 就能藏在「不作判定」后面交白卷。
    """
    text = PERF_SPEC.read_text(encoding="utf-8")
    min_cores = _spec_const(text, "BUDGET_JUDGING_MIN_CORES")
    budget = _spec_const(text, "DOC_OPEN_BUDGET_MS")
    ceiling = _spec_const(text, "DOC_OPEN_CEILING_MS")
    control_budget = _spec_const(text, "CONTROL_FEEDBACK_BUDGET_MS")
    assert 3 <= min_cores <= 8, (
        f"判定阈值 {min_cores} 出了讲得通的区间 —— 设成 0 等于永远判（CI 又会红），"
        "设成大数等于永远不判（这条门就瞎了）")
    assert budget < ceiling <= budget * 10, (
        f"条件不符时的上界 {ceiling} 相对预算 {budget} 太宽 —— 「不作判定」不许退成「随便多少都算过」")
    assert control_budget <= ceiling, "对照臂比兜底上界还宽的话，它就不是对照了"
    # 对照臂必须落在 if/else **之外**（测试体那一层，缩进 4 空格；分支里的是 6 空格）。
    # 这一条钉的是位置而不只是存在 —— 它一旦被搬进分支，坏掉的 harness 就能藏在「不作判定」后面交白卷。
    assert text.count("\n    expect(controlP95,") == 1, (
        "对照臂的断言不在测试体那一层了（数到 "
        f"{text.count(chr(10) + '    expect(controlP95,')} 处 4 空格缩进的那一行）—— "
        "搬进条件分支就等于没有对照")
    assert "budgetVerdict:" in text, "读数里必须自带『这一趟属哪一档』，不然事后没人分得清"
