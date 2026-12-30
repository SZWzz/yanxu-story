"""0.6.0 P02 第 1 步：core 的边界守卫，先红后建。

计划 §78 要求 `backend/agent_core/` 不导入 FastAPI、SQLite、StoryStateStore、AgentStore、
PydanticAI、小说模块、具体 Provider 或环境秘密；§6 的 P02 退出标准里「core 导入不触及
应用/数据库/厂商」是唯一一条能在写第一行业务代码之前就被机械证明的性质。

另外两条守卫不是计划原文，而是 P01 实测出的缺陷（见
`docs/implementation/v0.6.0-p01-perf-packaging-baseline.md`）：

* **§2.6 的版本口径**：本轮定下 core 不使用 3.11+ 独占 API，因为包声明仍是 `>=3.10`。
  没有守卫，这个约定会在某个方便的并发写法里静默失守。
* **§2.2 的打包陷阱**：`pyproject.toml` 用显式 `packages` 清单，`backend/agent_core` 建目录
  当天就会被静默丢出 wheel（变异证明：0 → 2 条目，两次构建都 exit 0）。这条守卫把「声明
  覆盖不到实际目录」变成一次断言失败，而不是安装之后才炸。
"""

import ast
import json
import re
import subprocess

import pytest
import sys
import yanxu_harness
from pathlib import Path
from child_process import run_python_child

REPO_ROOT = Path(__file__).resolve().parents[1]
# 旧路径现在只是兼容别名（`backend/agent_core/__init__.py` 把同名模块对象注册回旧路径）；
# 权威实现已经是独立发行物（随仓库提供的 wheel，版本与 digest 见
# `scripts/harness_artifact_pins.py`），所以守卫必须扫**真正上线的那棵树** —— 解释器实际导入的
# `yanxu_harness/core/`，不能对着别名自证，也不能对着项目内的冻结副本自证。
CORE_DIR = REPO_ROOT / "backend" / "agent_core"
FROZEN_HARNESS_SOURCE = (REPO_ROOT / "packages" / "agent-harness" / "src").resolve()
HARNESS_CORE_DIR = Path(yanxu_harness.__file__).resolve().parent / "core"
assert HARNESS_CORE_DIR.is_dir(), f"已安装的发行物没有 core/：{HARNESS_CORE_DIR}"
assert FROZEN_HARNESS_SOURCE not in HARNESS_CORE_DIR.parents, (
    f"运行时解析到了项目内冻结副本：{HARNESS_CORE_DIR}"
)
RUNTIME_DIR = REPO_ROOT / "backend" / "agent_runtime"


def _rel(path: Path) -> str:
    """仓库内文件给相对路径；已安装发行物给绝对路径（扫的可能是 site-packages）。"""
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()

# core 不允许触及：应用框架、存储、旧引擎、厂商 HTTP 客户端、宿主配置。
FORBIDDEN_TOP_LEVEL = {
    "fastapi",
    "sqlite3",
    "pydantic_ai",
    "httpx",
    "httpx2",
    "uvicorn",
    "starlette",
    "yaml",
}
FORBIDDEN_STORYIDE_MODULES = {
    "backend.main",
    "backend.config",
    "backend.ai",
    "backend.provider_credentials",
    "backend.agent_service",
    "backend.agent_store",
    "backend.agent_tools",
    "backend.agent_harness",
    "backend.agent_memory",
    "backend.agent_skills",
    "backend.agent_authorization",
    "backend.story_state",
    "backend.story_documents",
    "backend.story_knowledge",
    "backend.document_service",
}
# 3.11+ 独占属性访问（`asyncio.TaskGroup` 等）。
FORBIDDEN_311_ATTRS = {
    ("asyncio", "TaskGroup"),
    ("asyncio", "timeout"),
    ("asyncio", "timeout_at"),
    ("typing", "Self"),
    ("typing", "LiteralString"),
    ("datetime", "UTC"),
}
FORBIDDEN_311_NAMES = {"ExceptionGroup", "BaseExceptionGroup"}


def py_files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.rglob("*.py") if "__pycache__" not in p.parts)


def _package_of(path: Path) -> str:
    """文件所在包的点分名 —— 把 `from ..x import y` 还原成绝对名要用它。"""
    stem = path.with_suffix("")
    try:
        rel = stem.relative_to(REPO_ROOT)
    except ValueError:
        # 已安装的发行物在 site-packages 下：包名从 `yanxu_harness` 那一段开始。
        parts = list(stem.parts)
        if "yanxu_harness" not in parts:
            raise AssertionError(f"无法从安装路径推导包名：{path}")
        rel = Path(*parts[parts.index("yanxu_harness"):])
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    elif parts:
        parts.pop()  # 去掉模块自身，只留它所在的包
    return ".".join(parts)


def _resolve_relative(package: str, level: int, module: str) -> str:
    """`from .x import y` 在包 `a.b` 里就是 `a.b.x`；`level=2` 再往上退一层。"""
    parts = package.split(".") if package else []
    climb = level - 1
    if climb:
        if climb >= len(parts):
            return module
        parts = parts[:-climb]
    return ".".join([*parts, module] if module else parts)


def imported_names(tree: ast.AST, package: str = "") -> list[tuple[str, str]]:
    """(模块, 符号)；`import a.b` 的符号为空串，`from a import b` 两者都有。

    三种形状都算「导入」，因为守卫要守的是**依赖方向**而不是关键字：
    1. 绝对 `import` / `from … import`；
    2. **相对导入** —— `from ..story_state import …` 与绝对写法做的是同一件越界，
       只看 `level == 0` 会放行它（实测 10 条守卫全绿）；
    3. **字面量的动态导入** —— `importlib.import_module("…")` / `__import__("…")`。
       非字面量（名字在运行时拼出来）静态不可判，这一格由冷进程那条守卫兜，
       并且这里明说：静态守卫不覆盖它。
    """
    out: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend((alias.name, "") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = _resolve_relative(package, node.level, module)
            out.extend((module, alias.name) for alias in node.names)
        elif isinstance(node, ast.Call):
            called = node.func
            name = getattr(called, "attr", None) or (called.id if isinstance(called, ast.Name) else None)
            if name in {"import_module", "__import__"} and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    out.append((first.value, ""))
    return out


def test_agent_core_package_exists_and_imports() -> None:
    assert CORE_DIR.is_dir(), "backend/agent_core/ 尚未创建"
    assert (CORE_DIR / "__init__.py").is_file(), "backend/agent_core/ 缺 __init__.py"
    import importlib

    importlib.import_module("backend.agent_core")


def test_core_imports_no_application_storage_or_engine_symbols() -> None:
    """AST 层证明依赖方向；这条比「导入后看 sys.modules」能多抓住函数体内的延迟导入。

    两棵树都扫：`backend/agent_core` 是旧路径别名（只剩 `__init__.py`，不允许出现第二份实现），
    以及解释器实际导入的 `yanxu_harness/core/`（真正上线的那棵树；项目内
    `packages/agent-harness` 只是冻结历史，扫它等于对着旧副本自证）。对后者而言，任何 `backend*`
    导入都是反向依赖。
    """
    if not CORE_DIR.is_dir():
        import pytest

        pytest.fail("backend/agent_core/ 尚未创建")
    if not HARNESS_CORE_DIR.is_dir():
        import pytest

        pytest.fail(f"已安装的发行物没有 core/：{HARNESS_CORE_DIR}")
    offenders: list[str] = []
    for directory, is_harness in ((CORE_DIR, False), (HARNESS_CORE_DIR, True)):
        for path in py_files(directory):
            rel = _rel(path)
            for module, symbol in imported_names(
                    ast.parse(path.read_text(encoding="utf-8"), filename=str(path)), _package_of(path)):
                if not module:
                    continue
                top = module.split(".", 1)[0]
                outside_core = module.startswith("backend.") and module != "backend.agent_core" \
                    and not module.startswith("backend.agent_core.")
                if is_harness:
                    outside_core = top == "backend"
                if top in FORBIDDEN_TOP_LEVEL:
                    offenders.append(f"{rel}: {module} ({symbol or 'module'})")
                elif module in FORBIDDEN_STORYIDE_MODULES or outside_core:
                    offenders.append(f"{rel}: 越界引用 {module} ({symbol or 'module'})")
    assert offenders == [], "core 的依赖方向被破坏：\n" + "\n".join(offenders)


def test_the_old_core_path_is_an_alias_not_a_second_implementation() -> None:
    """旧路径必须指向同一批对象，而且不能残留第二份实现文件。

    「再导出一遍」的 shim 会让 `monkeypatch.setattr(backend.agent_core.<mod>, …)` 静默失效，
    也会让以后有人在旧路径里改实现、造出第二套循环。这里两条都钉住：
    模块对象身份相同，且旧目录里除了 `__init__.py` 没有别的 `.py`。
    """
    import importlib

    core_modules = [
        "agent",
        "agent_loop",
        "cancellation",
        "events",
        "messages",
        "outcome",
        "queues",
        "stream",
        "tool_execution",
        "types",
    ]
    leftover = sorted(p.name for p in py_files(CORE_DIR) if p.name != "__init__.py")
    assert leftover == [], (
        f"backend/agent_core/ 里还留着实现文件 {leftover}；核心只有一份，旧路径只能是别名"
    )
    for name in core_modules:
        legacy = importlib.import_module(f"backend.agent_core.{name}")
        authoritative = importlib.import_module(f"yanxu_harness.core.{name}")
        assert legacy is authoritative, f"backend.agent_core.{name} 不是同一个模块对象（shim 分裂）"
    legacy_pkg = importlib.import_module("backend.agent_core")
    authoritative_pkg = importlib.import_module("yanxu_harness.core")
    assert legacy_pkg.AgentContext is authoritative_pkg.AgentContext
    assert legacy_pkg.normalize_context is authoritative_pkg.normalize_context
    # 循环的入口（含私有实现）也要是同一个对象。0.2.0a1 把私有 `_run_loop` 换成了
    # 公开的 `run_agent_loop` / `run_agent_loop_result`（HA00 差异 D2），所以这里点名的是
    # 现在真的在跑的那两个入口，不再钉一个已经不在的私有名。
    for entry in ("run_agent_loop", "run_agent_loop_continue"):
        assert getattr(legacy_pkg.agent_loop, entry) is getattr(authoritative_pkg.agent_loop, entry), (
            f"backend.agent_core.agent_loop.{entry} 不是同一个对象（shim 分裂）"
        )


# 旧路径 -> 独立包权威模块。新增迁移时必须同时在这张表里登记。
ALIASED_MODULES = {
    "backend.agent_tool_outcomes": "yanxu_harness.tools.outcomes",
}


def test_the_old_module_aliases_are_not_second_implementations() -> None:
    """单模块迁移的旧路径必须是同一个模块对象，而且旧文件不能残留实现。

    `backend/agent_tool_outcomes.py` 现在只做 `sys.modules[__name__] = 实现`；如果哪天有人把它改回
    「再导出一遍」，`monkeypatch.setattr(backend.agent_tool_outcomes, …)` 就会静默失效，而这条守卫
    会先红。
    """
    import importlib

    offenders: list[str] = []
    for legacy_name, authoritative_name in ALIASED_MODULES.items():
        legacy = importlib.import_module(legacy_name)
        authoritative = importlib.import_module(authoritative_name)
        if legacy is not authoritative:
            offenders.append(f"{legacy_name} 不是同一个模块对象（{legacy!r}）")
        assert authoritative.__all__, f"{authoritative_name} 没有声明 __all__"
    assert offenders == [], "旧路径退回了「再导出一遍」：\n" + "\n".join(offenders)

    legacy_file = REPO_ROOT / "backend" / "agent_tool_outcomes.py"
    body = legacy_file.read_text(encoding="utf-8")
    assert "sys.modules[__name__]" in body, (
        "backend/agent_tool_outcomes.py 必须把自己换成实现模块，而不是再导出一遍"
    )
    # 实现类不得在旧文件里被重新定义。
    for forbidden in ("^class Tool", "^def describe_outcome", "^def outcome_of"):
        assert not re.search(forbidden, body, re.MULTILINE), (
            f"{legacy_file.name} 里重新定义了实现（{forbidden}）——旧路径只能做别名"
        )


def test_core_is_importable_in_a_process_with_no_application_layer() -> None:
    """冷子进程只 import core：反向拖进 FastAPI/SQLite 会在这里露出来。"""
    script = (
        "import sys, json, importlib;"
        "importlib.import_module('backend.agent_core');"
        f"forbidden={sorted(FORBIDDEN_TOP_LEVEL)};"
        "bad=sorted({m.split('.')[0] for m in sys.modules if m.split('.')[0] in forbidden});"
        "print(json.dumps(bad))"
    )
    result = run_python_child(["-c", script], cwd=REPO_ROOT)
    assert result.returncode == 0, f"core 单独导入失败：{result.stderr[-800:]}"
    assert json.loads(result.stdout.strip().splitlines()[-1]) == []


def test_core_and_runtime_stay_on_declared_python_floor() -> None:
    """包声明 >=3.10，所以 3.11+ 独占 API 属于无声破坏发布矩阵（计划 §80）。"""
    offenders: list[str] = []
    for directory in (CORE_DIR, HARNESS_CORE_DIR, RUNTIME_DIR):
        if not directory.is_dir():
            continue
        for path in py_files(directory):
            rel = _rel(path)
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                    if (node.value.id, node.attr) in FORBIDDEN_311_ATTRS:
                        offenders.append(f"{rel}: {node.value.id}.{node.attr}")
                elif isinstance(node, ast.Name) and node.id in FORBIDDEN_311_NAMES:
                    offenders.append(f"{rel}: {node.id}")
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    for module, symbol in imported_names(ast.Module(body=[node], type_ignores=[])):
                        if (module, symbol) in FORBIDDEN_311_ATTRS:
                            offenders.append(f"{rel}: from {module} import {symbol}")
    assert offenders == [], "在 >=3.10 的支持范围内使用了 3.11+ 独占 API：\n" + "\n".join(offenders)


def test_pyproject_declares_every_backend_package() -> None:
    """显式清单漏项时 setuptools 不报错，只是 wheel 里没有这个子包。"""
    actual = {"backend"} | {
        # as_posix 再换点：`str(relative_to)` 在 Windows 上给的是反斜杠，那份键与
        # pyproject 里声明的 `backend.agent_core` 永远对不上 —— 清单看着"漏了两个包"。
        p.parent.relative_to(REPO_ROOT).as_posix().replace("/", ".")
        for p in REPO_ROOT.glob("backend/**/__init__.py")
        if "__pycache__" not in p.parts
    }
    line = next(
        (
            raw
            for raw in (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines()
            if raw.strip().startswith("packages = [")
        ),
        "",
    )
    declared = {p.strip().strip("\"'") for p in line.partition("[")[2].partition("]")[0].split(",") if p.strip()}
    missing = sorted(actual - declared)
    assert missing == [], (
        f"pyproject 的 packages 清单少了 {missing}；"
        "见 P01 打包基线 §2.2 的变异证明（0 → 2 条目，两次构建均 exit 0）"
    )


def _requirement_name(spec: str) -> str:
    """一条依赖写法 → 规范化的分布名（去 extras、去版本与markers、去大小写与下划线差异）。"""
    head = spec.split("[")[0]
    for separator in (">=", "<=", "==", "~=", "!=", ">", "<", ";", "@"):
        head = head.split(separator)[0]
    return head.strip().lower().replace("_", "-")


def _declared_requirements(path: Path, *, block_start: str | None) -> set[str]:
    """读生产依赖声明。`block_start` 给了就只取那个数组块（pyproject），否则逐行（requirements.txt）。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    if block_start is None:
        return {
            _requirement_name(line.split("#")[0])
            for line in lines
            if line.strip() and not line.strip().startswith("#")
        }
    names: set[str] = set()
    inside = False
    for raw in lines:
        line = raw.strip()
        if not inside:
            inside = line.startswith(block_start)
            continue
        if line.startswith("]"):
            break
        entry = line.strip().strip('"\',')
        if entry:
            names.add(_requirement_name(entry))
    return names


def _backend_third_party_imports() -> dict[str, list[str]]:
    """module -> 引入它的文件。局部包与标准库不算「别人的包」。"""
    local = {path.name for path in REPO_ROOT.iterdir() if (path / "__init__.py").exists()}
    found: dict[str, list[str]] = {}
    for path in sorted((REPO_ROOT / "backend").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for module, _symbol in imported_names(tree, _package_of(path)):
            root = module.split(".")[0]
            if not root or root in sys.stdlib_module_names or root in local:
                continue
            found.setdefault(root, []).append(str(path.relative_to(REPO_ROOT)))
    return found


def _module_providers() -> dict[str, set[str]]:
    """top-level 模块名 → 提供它的 distribution 名。

    不用 `importlib.metadata.packages_distributions()`：3.10 那一版只认 `*.data/top_level.txt`
    那一条来源，对 `fastapi` / `pydantic` / `starlette` / `uvicorn` / `aiofiles` / `slowapi`
    全部返回空 —— 于是「未声明依赖」那条守卫在 3.11/3.12 绿、在 3.10 报出六个**不存在**的缺陷
    （实测：3.10 的映射 24 项，3.11 与 3.12 都是 45 项；CI 的 python-floor 与本机 .venv310 各撞一次）。
    这里按 3.11+ 的做法自己走一遍：`top_level.txt` 与 `RECORD` 里的第一段目录名都算，
    dist 自己的名字再兜底 —— 映射是自己算的，就不随标准库那一版的实现细节漂。
    """
    from importlib.metadata import distributions

    out: dict[str, set[str]] = {}
    for dist in distributions():
        name = (dist.metadata.get("Name") or "").strip()
        if not name:
            continue
        tops = {name.lower().replace("-", "_")}
        tops.update((dist.read_text("top_level.txt") or "").split())
        for line in (dist.read_text("RECORD") or "").splitlines():
            first = line.split(",")[0].strip().split("/")[0]
            if not first or first.endswith((".dist-info", ".data", ".egg-info")):
                continue
            tops.add(first[:-3] if first.endswith(".py") else first)
        for top in tops:
            out.setdefault(top, set()).add(name)
    return out


def test_the_module_provider_map_is_not_the_3_10_one():
    """这条钉的是上一条的**尺子**：六个真在用的第三方模块必须映射得到提供者。

    没有它，下一次有人会在 3.10 上把「未声明依赖」那条守卫当成产品缺陷去改代码 ——
    而缺的只是 `packages_distributions()` 那一版的实现。3.12 与 3.10 都跑这一条，
    两边必须给同样的答案（差一个版本就红，正是我们要的响法）。
    """
    providers = _module_providers()
    missing = sorted(m for m in ("fastapi", "pydantic", "starlette", "uvicorn", "aiofiles", "slowapi")
                     if not providers.get(m))
    assert missing == [], f"映射算不出这些模块由谁提供，上一条守卫会在某些版本上报假缺陷：{missing}"


def test_every_third_party_module_the_backend_imports_is_declared() -> None:
    """直接 import 别人的包，就得自己声明它：传递依赖会在别人升级那天消失。

    P01 打包基线 §2.5 实测出来的那一条：`backend/agent_harness.py` 直接 `import httpx2`，
    而 `httpx2` 在 `pyproject.toml` 与 `requirements.txt` 里都没有，只作为厂商 SDK 的传递
    依赖存在 —— 干净环境里它存在与否取决于别人怎么装。P10 移除 PydanticAI 那天，它会失去
    唯一提供者并在**导入期**崩，与 `1696b16` 删 frontend 后挂载点崩溃同类。守卫必须在移除
    之前落，之后谁再加一个没声明的 import 就会被这条挡住。
    """
    provided = {module: sorted(names) for module, names in _module_providers().items()}
    declared = {
        "pyproject.toml": _declared_requirements(REPO_ROOT / "pyproject.toml", block_start="dependencies = ["),
        "requirements.txt": _declared_requirements(REPO_ROOT / "requirements.txt", block_start=None),
    }
    offenders: list[str] = []
    for module, files in sorted(_backend_third_party_imports().items()):
        distributions = sorted(provided.get(module) or [])
        if not distributions:
            offenders.append(f"{module}（当前环境里都没装）被 {files[0]} 直接 import")
            continue
        for label, names in declared.items():
            if not any(distribution.lower().replace("_", "-") in names for distribution in distributions):
                offenders.append(
                    f"{module}（由 {'/'.join(distributions)} 提供，见 {files[0]}）没有出现在 {label} 的生产依赖里"
                )
    assert offenders == [], "backend 用了未声明的依赖：\n" + "\n".join(offenders)


def test_no_production_module_imports_the_removed_model_engine() -> None:
    """0.6.0 P10：PydanticAI 模型循环移除之后，生产代码里不许再有任何一处 import。

    守卫写成「扫 AST」而不是「盯住三个文件名」：旧引擎的耦合是一点一点漏回来的 ——
    某处顺手 `from pydantic_ai.messages import ModelResponse` 读一下历史列，
    迁移器、判据、网关就各自认识了第二种类型，而 §5.1 的中立契约靠的就是没人这么做。
    """
    importers: list[str] = []
    for path in sorted((REPO_ROOT / "backend").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for module, _symbol in imported_names(tree, _package_of(path)):
            if module.split(".")[0] == "pydantic_ai":
                importers.append(f"{path.relative_to(REPO_ROOT)} -> {module}")
    assert importers == [], "生产代码仍在 import 已移除的模型引擎：\n" + "\n".join(importers)


def test_removed_model_engine_is_not_a_declared_dependency() -> None:
    """按真实使用声明：代码不再 import 它，依赖清单里也不许留着它和它的 HTTP 客户端。

    两条一起看才有意义。`httpx2` 在 P09 是被**显式补上**的（`agent_harness.py` 直接
    import 它，而它只是厂商 SDK 的传递依赖，见 perf §2.5）；P10 删掉那段代码之后，
    「import 已消失」与「声明还在」同时成立就等于凭空拖着一个模型框架发布。
    """
    declared = {
        "pyproject.toml": _declared_requirements(REPO_ROOT / "pyproject.toml", block_start="dependencies = ["),
        "requirements.txt": _declared_requirements(REPO_ROOT / "requirements.txt", block_start=None),
    }
    stale = {
        "pydantic-ai-slim",
        "pydantic-ai",
        "httpx2",
    }
    leftover = {label: sorted(names & stale) for label, names in declared.items() if names & stale}
    assert leftover == {}, f"依赖清单里还留着已移除的模型引擎：{leftover}"


MATRIX = REPO_ROOT / "docs/implementation/v0.6.0-p01-port-matrix.md"
# 计划 §1.1 末尾那句授权了四个标记；「延后」是**终态**而不是待办 —— 它复述的是 §1.1
# 自己对本层的口径（例如「分支摘要、完整分支导航延后」），不是「还没想好」。
_PORT_MARKS = ("移植", "宿主适配", "延后", "不适用", "不纳入")
# 一行一个上游条目的清单表（§1 符号表、§2 用例映射与落地表、§4 双向缺口表）。
# 按首列名认表，汇总表（§4.1 按定义文件计数、§4.2 按判定计数、§5 复核口径）不在其列：
# 它们的「判定」格是对上一张表的复述，逐条状态由被复述的那张表负责。
_ITEM_FIRST_CELLS = {
    "导出符号", "符号", "上游用例名（源码原文）", "测试文件", "上游行",
    "计划 §4.1 子句", "计划 §4.2 子句", "计划 §4.3 子句", "计划 §4.4 子句",
}
_DISPOSITION_COLUMNS = ("0.6.0 判定", "判定", "状态", "收口")
# P01 采集期实测：扫描到的逐条行数是 916。留 16 行余量，但不是「数量掉了就放过」——
# 一张表整体掉出扫描范围（改表头、加空行、换首列名）都会跌破这里。
_MATRIX_ROWS_FLOOR = 900


def _matrix_cells(line: str) -> list[str]:
    r"""按 GFM 表格拆格：`\|` 是格内的字面竖线，不是分隔符。"""
    parts = re.split(r"(?<!\\)\|", line.strip())
    return [cell.strip() for cell in parts[1:-1]]


def _matrix_tables(lines: list[str]) -> list[dict]:
    """交出矩阵里所有「一行一个上游条目」的表：表头行号、判定列下标、数据行、本节引言。"""
    found: list[dict] = []
    in_fence: list[bool] = []
    open_fence = False
    for line in lines:
        if line.startswith("```"):
            in_fence.append(True)
            open_fence = not open_fence
            continue
        in_fence.append(open_fence)
    index = 0
    while index < len(lines):
        if not lines[index].startswith("|"):
            index += 1
            continue
        start = index
        while index < len(lines) and lines[index].startswith("|"):
            index += 1
        header = _matrix_cells(lines[start])
        if not header or header[0] not in _ITEM_FIRST_CELLS:
            continue
        rows = []
        for offset, line in enumerate(lines[start + 1:index], start=2):
            if set(line.replace("|", "").strip()) <= {"-", ":", " "}:
                continue
            cells = _matrix_cells(line)
            if any("合计" in cell for cell in cells):
                continue
            rows.append((start + offset, cells))
        heading = max((k for k in range(start) if lines[k].startswith("#") and not in_fence[k]), default=0)
        # 引言只取本节标题到表格之间的散文：表格行不能替别的表解释自己的延后归属。
        prose = "\n".join(line for line in lines[heading:start] if not line.startswith("|"))
        found.append({
            "line": start + 1,
            "header": header,
            "first": header[0],
            "dispositions": [k for k, name in enumerate(header) if name in _DISPOSITION_COLUMNS],
            "basis": header.index("判定依据") if "判定依据" in header else None,
            "rows": rows,
            "prose": prose,
        })
    return found


def test_port_matrix_gives_every_row_a_final_disposition() -> None:
    """§8 第 1 条要的是「逐条有状态」，那守卫就得真的**看见**每一行。

    P10 完成审计时这条是假绿的：旧写法按「第一格是反引号 + 整行至少 6 个竖线」认行，
    于是四列的符号表（§1.3/§1.4/§1.8/§1.9 共 454 行）、落地表（§2.1.1/§2.2.1）与双向
    缺口表（§4.1–§4.4）整批落在扫描之外 —— 它声称覆盖 916 行里的 342 行，剩下 574 行
    把判定格删空也不会红。现在改成按表头定位判定列，并钉四件事：

    1. 判定格非空，且取值落在计划 §1.1 授权的四个标记里（落地表是收口阶段，缺口表是 ✅/❌/🟡）；
    2. 判定列不许再叫「临时判定」：列名自己声明未定，就等于这张表没有状态；
    3. 每格都对得上表头列数 —— 代码段里的裸 `|`（例如 grep 的 alternation）会把一行
       打断成错位的两格，判定值于是落到别的列上，肉眼看是好的、按列读是空的；
    4. 「所有偏差可解释」：有判定依据列时逐行给依据且「同上」不许悬空（它得真指到上方
       某一格实质依据）；没有该列的符号表里，判为延后的符号必须由本节引言逐个点名。
    """
    text = MATRIX.read_text(encoding="utf-8")
    lines = text.splitlines()
    tables = _matrix_tables(lines)
    seen = sum(len(table["rows"]) for table in tables)
    assert seen >= _MATRIX_ROWS_FLOOR, (
        f"扫描只看到 {seen} 行逐条判定（下限 {_MATRIX_ROWS_FLOOR}）："
        "有表被改名、断行或整张掉出扫描范围"
    )

    provisional_cells = [line.strip() for line in lines if line.startswith("|")
                         and ("本表临时判定" in line or "由作者裁定" in line)]
    assert provisional_cells == [], f"移植清单里还有临时判定：{provisional_cells[:3]}"

    named_temporarily = [f"L{table['line']} {table['first']}" for table in tables
                         if "临时判定" in table["header"]]
    assert named_temporarily == [], f"这些表的判定列仍名为「临时判定」：{named_temporarily}"

    misaligned: list[str] = []
    undecided: list[str] = []
    for table in tables:
        width = len(table["header"])
        for line_no, cells in table["rows"]:
            if len(cells) != width:
                misaligned.append(
                    f"{MATRIX.name}:{line_no} 实得 {len(cells)} 格 / 表头 {width} 格：{cells[0][:40]!r}"
                )
                continue
            for column in table["dispositions"]:
                cell = cells[column]
                name = table["header"][column]
                if not cell:
                    undecided.append(f"{MATRIX.name}:{line_no} [{name}] 判定为空：{cells[0][:40]}")
                elif name == "收口":
                    if not re.fullmatch(r"P\d{2}(?:/P\d{2})*", cell):
                        undecided.append(f"{MATRIX.name}:{line_no} 收口列不是阶段号：{cell[:40]}")
                elif name == "状态":
                    if not re.match(r"^(?:\*\*)?[✅❌🟡]", cell):
                        undecided.append(f"{MATRIX.name}:{line_no} 状态列不是 ✅/❌/🟡：{cell[:40]}")
                elif not any(mark in cell for mark in _PORT_MARKS):
                    undecided.append(f"{MATRIX.name}:{line_no} [{name}] 不是四个授权标记之一：{cell[:40]}")
    assert misaligned == [], "这些行的格数与表头不符，判定值不在判定列上：\n" + "\n".join(misaligned)
    assert undecided == [], "这些行没有状态：\n" + "\n".join(undecided)

    unexplained: list[str] = []
    for table in tables:
        if table["first"] not in {"导出符号", "符号"}:
            continue
        column = next((c for c in table["dispositions"]), None)
        if column is None:
            unexplained.append(f"{MATRIX.name}:{table['line']} 符号表没有判定列")
            continue
        if table["basis"] is not None:
            substantive_seen = False
            for line_no, cells in table["rows"]:
                basis = cells[table["basis"]]
                if basis.strip("* ") in {"", "同上"}:
                    if not substantive_seen:
                        unexplained.append(
                            f"{MATRIX.name}:{line_no} {cells[0]} 的依据是「{basis or '空'}」，"
                            "但它上方没有任何一行给出实质依据（同上悬空）"
                        )
                else:
                    substantive_seen = True
            continue
        for line_no, cells in table["rows"]:
            if "延后" in cells[column]:
                symbol = cells[0].strip("`")
                if f"`{symbol}`" not in table["prose"]:
                    unexplained.append(
                        f"{MATRIX.name}:{line_no} {cells[0]} 判延后，但本节引言没有点名它属于哪条 §1.1 口径"
                    )
    assert unexplained == [], "这些偏差不可解释：\n" + "\n".join(unexplained)

    # 每节自己声明的「共 N 个符号；判定分布：X n · Y m」必须等于表里实测的数。
    # 改判定就是改这些数，而它们此前只是给人看的散文 —— §4.1 的汇总数同理，那张表由
    # `scripts/p01_port_matrix_stats.py` 口径重跑（本次实测见 §4.1 的重测说明段）。
    stale_totals: list[str] = []
    for table in tables:
        if table["first"] not in {"导出符号", "符号"} or not table["dispositions"]:
            continue
        column = table["dispositions"][0]
        measured: dict[str, int] = {}
        for _line_no, cells in table["rows"]:
            value = cells[column]
            mark = next((word for word in _PORT_MARKS if word in value), None)
            if mark:
                measured[mark] = measured.get(mark, 0) + 1
        claim = None
        for line in table["prose"].splitlines():
            found = re.search(r"共 \*\*(\d+)\*\* 个符号.*判定分布：(.*)$", line)
            if found:
                claim = found
        if claim is None:
            continue
        declared = dict(re.findall(r"(移植|宿主适配|延后|不适用|不纳入)\s+(\d+)", claim.group(2)))
        declared = {key: int(value) for key, value in declared.items()}
        if int(claim.group(1)) != sum(measured.values()) or declared != measured:
            stale_totals.append(
                f"{MATRIX.name}:{table['line']} 声明 {claim.group(1)} {declared} / "
                f"实测 {sum(measured.values())} {measured}"
            )
    assert stale_totals == [], "这些节的汇总数与自家表格不符：\n" + "\n".join(stale_totals)

    # §4.1 的「全表面合计」那一行是整个 0.6.0 被引用最多的两个数，此前只是手写的。
    def _mark_of(cell: str) -> str | None:
        return next((word for word in _PORT_MARKS if word in cell), None)

    def _section_line(prefix: str) -> int:
        return next(k for k, line in enumerate(lines, start=1) if line.startswith(prefix))

    start_of_1910 = _section_line("### 1.9")
    start_of_110 = _section_line("### 1.10")
    index_surface: dict[str, int] = {}
    subpath_seen: set[str] = set()
    subpath_surface: dict[str, int] = {}
    for table in tables:
        if table["first"] not in {"导出符号", "符号"} or not table["dispositions"]:
            continue
        column = table["dispositions"][0]
        for _line_no, cells in table["rows"]:
            mark = _mark_of(cells[column])
            if not mark:
                continue
            if start_of_1910 <= table["line"] < start_of_110:
                # 子路径新增按符号名去重（`NodeExecutionEnv` 在两个子路径各列一次）
                if cells[0] in subpath_seen:
                    continue
                subpath_seen.add(cells[0])
                subpath_surface[mark] = subpath_surface.get(mark, 0) + 1
            elif table["line"] < start_of_1910:
                index_surface[mark] = index_surface.get(mark, 0) + 1
    totals_row = re.search(
        r"\| \*\*全表面合计（按符号名去重）\*\* \| \*\*(\d+)\*\* \| \*\*\d+\*\* \| \*\*\d+\*\* "
        r"\| \*\*(\d+)\*\* \| \*\*(\d+)\*\* \| \*\*(\d+)\*\* \| \*\*(\d+)\*\* \|", text)
    assert totals_row is not None, "§4.1 的全表面合计行换了形状，守卫要一起改"
    declared_all = {
        "total": int(totals_row.group(1)),
        "移植": int(totals_row.group(2)), "宿主适配": int(totals_row.group(3)),
        "延后": int(totals_row.group(4)), "不适用": int(totals_row.group(5)),
    }
    measured_all = {
        "total": sum(index_surface.values()) + sum(subpath_surface.values()),
        **{mark: index_surface.get(mark, 0) + subpath_surface.get(mark, 0) for mark in _PORT_MARKS},
    }
    measured_all = {key: value for key, value in measured_all.items() if value or key == "total"}
    assert declared_all == measured_all, f"§4.1 的全表面合计与逐符号表实测不符：声明 {declared_all} / 实测 {measured_all}"

    # 同一个上游符号在清单里出现两次（§1.8/§1.7 的正式行 + §1.10 的「计划未覆盖」镜像行）时，
    # 两处判定必须一致。chord 那 11 行此前就是两处不同：镜像行留着 P01 的临时判定，
    # 而 P02 §2.1 早已裁成不适用 —— 同一份清单里有两个答案，等于哪个都没裁。
    verdicts_by_symbol: dict[str, list[tuple[int, str]]] = {}
    for table in tables:
        if table["first"] not in {"导出符号", "符号"} or not table["dispositions"]:
            continue
        column = table["dispositions"][0]
        for line_no, cells in table["rows"]:
            mark = _mark_of(cells[column])
            if mark:
                verdicts_by_symbol.setdefault(cells[0], []).append((line_no, mark))
    conflicting = [
        f"{symbol} 在 {[(MATRIX.name + ':' + str(ln), mark) for ln, mark in hits]} 给出不同判定"
        for symbol, hits in sorted(verdicts_by_symbol.items())
        if len({mark for _ln, mark in hits}) > 1
    ]
    assert conflicting == [], "\n".join(conflicting)



def test_port_matrix_maps_every_upstream_test_case() -> None:
    """§8 第 1 条的另一半：TS test 映射**全部**有状态，逐文件对账到上游的用例总数。

    上游 84 个 `.ts` 测试文件、展开后 750 例。矩阵用两种写法承载：4 个通用 core 文件
    逐例成表（§2.1–§2.4），其余 80 个文件按「文件块」登记（§2.5–§2.11：类别/映射/判定/依据
    + 围栏里逐条列出的用例名）。这一条把三方对上：§2.0 每行都要有归属、块声明的例数要等于
    围栏里的行数、合计要等于矩阵自己声明的 750。「某个文件块漏了三条用例」以前不会红，
    因为没有机器读围栏。
    """
    text = MATRIX.read_text(encoding="utf-8")
    lines = text.splitlines()
    tables = _matrix_tables(lines)
    four_core = {"test/agent.test.ts", "test/agent-loop.test.ts", "test/e2e.test.ts", "test/proxy.test.ts"}

    file_table = next((table for table in tables if table["first"] == "测试文件"), None)
    assert file_table is not None, "§2.0 的文件级映射表不见了"
    verdict_column = file_table["dispositions"][0]
    counts: dict[str, tuple[int, str, str]] = {}
    for line_no, cells in file_table["rows"]:
        name = cells[0].strip("`")
        assert len(cells) == len(file_table["header"]), f"{MATRIX.name}:{line_no} §2.0 行错位"
        assert name not in counts, f"{name} 在 §2.0 里出现两次"
        counts[name] = (line_no, cells[3], cells[verdict_column])
    assert len(counts) == 84, f"§2.0 登记了 {len(counts)} 个文件，矩阵口径是 84"

    blocks = [
        (match.group(1), int(match.group(2)), match.group(3), match.end())
        for match in re.finditer(r"^\*\*`([^`]+)`\*\* — (\d+) 例([^\n]*)$", text, re.M)
    ]
    declared_by_file: dict[str, int] = {}
    missing_fields: list[str] = []
    mismatched_fence: list[str] = []
    for name, declared, tail, line_end in blocks:
        if "判定：" not in tail or "依据：" not in tail:
            missing_fields.append(f"{name}：{tail[:60]!r}")
        # 文件块自己列出的用例名写在紧随其后的围栏里；0 例的工装文件没有围栏。
        fence = re.match(r"\n\n```\n(.*?)\n```", text[line_end:], re.S)
        listed = [line for line in (fence.group(1).splitlines() if fence else []) if line.strip()]
        if declared != len(listed):
            mismatched_fence.append(f"{name}：声明 {declared} 例，围栏里 {len(listed)} 行")
        # 工装文件（helpers/test-utils/types.compile）在 §2.10 与 §2.11 各登记一次，都是 0 例。
        if name in declared_by_file and declared_by_file[name] != declared:
            mismatched_fence.append(f"{name}：两个文件块声明了不同的例数 {declared_by_file[name]} vs {declared}")
        declared_by_file[name] = declared_by_file.get(name, 0) + declared

    # 4 个通用 core 文件用逐例表承载：小节标题点名文件与例数，表行数必须两头对上。
    case_tables: dict[str, dict] = {}
    headings = [
        (index + 1, match.group(1), int(match.group(2)))
        for index, line in enumerate(lines)
        if (match := re.match(r"^### 2\.\d+ `([^`]+\.ts)` — (\d+) 例", line))
    ]
    for heading_line, name, declared_in_heading in headings:
        table = next((t for t in tables if t["first"] == "上游用例名（源码原文）" and t["line"] > heading_line), None)
        if table is None or table["line"] - heading_line > 40:
            continue
        assert name not in case_tables, f"{name} 有两张逐例表"
        case_tables[name] = table
        assert declared_in_heading == len(table["rows"]), (
            f"{name}：小节标题写 {declared_in_heading} 例，表里 {len(table['rows'])} 行"
        )
        assert name in counts, f"{name} 有逐例表却没在 §2.0 登记"
        assert int(counts[name][1]) == len(table["rows"]), (
            f"{name}：§2.0 展开用例数 {counts[name][1]}，逐例表 {len(table['rows'])} 行"
        )

    assert set(case_tables) == four_core, f"逐例表覆盖的文件变了：{sorted(case_tables)}"
    uncovered = sorted(name for name in counts if name not in declared_by_file and name not in case_tables)
    assert uncovered == [], f"这些上游测试文件既没有文件块也没有逐例表：{uncovered}"
    assert missing_fields == [], f"这些文件块没写判定或依据：{missing_fields}"
    assert mismatched_fence == [], f"文件块的例数与逐条用例对不上：{mismatched_fence}"

    total = int(re.search(
        r"\| \*\*合计 \d+ 个 \.ts 文件（其中 \d+ 个含用例）\*\*[^\n]*\| \*\*(\d+)\*\*", text).group(1))
    reconciled = sum(declared_by_file.values()) + sum(len(t["rows"]) for t in case_tables.values())
    assert reconciled == total == 750, f"三方对账失败：文件块 + 逐例表 = {reconciled}，矩阵声明合计 {total}"

    # §2.12 的反向缺口块（上游有用例、计划没提）没有判定列，但每一行必须说清缺口是什么 ——
    # 「双向」的另一半以前只是给人读的表格，机器一格都不检查。
    rev_start = next((k for k, line in enumerate(lines) if line.startswith("#### 上游有、计划没提")), None)
    assert rev_start is not None, "§2.12 的反向缺口块不见了"
    tail = lines[rev_start + 1:]
    stop = next((k for k, line in enumerate(tail) if line.startswith("## ")), len(tail))
    block = [line for line in tail[:stop] if line.startswith("|")]
    header = _matrix_cells(block[0])
    assert header == ["上游证据", "行为", "计划缺口"], f"反向缺口块的列变了：{header}"
    gaps = [line for line in block[1:] if set(line.replace("|", "").strip()) - {"-", ":", " "}]
    # 14 是实测：P01 的转述写 13，第一次数这张块就抓到差一行。
    assert len(gaps) == 14, f"反向缺口的条数变了：{len(gaps)}（§2.12 反向块实测 14 行）"
    blank = [line[:50] for line in gaps if not _matrix_cells(line)[-1]]
    assert blank == [], f"这些上游证据没写计划缺口：{blank}"





def test_the_runtime_doc_names_the_loop_that_actually_ships() -> None:
    """RTK.md 的 Agent 不变量必须描述**现在真的在跑**的那个模型循环。

    计划要求「以 P09/P10 的切换证据更新运行时说明」，而切换做完那天这句话没跟上：RTK 还写着
    「PydanticAI harness 是生产模型循环 … P10 目标为 Python core 唯一活动循环」。文档说一个
    已经不存在的引擎，下一个人就会照它去读代码 —— 所以两头都断：过去年式的措辞不得回来，
    且必须点名真正在跑的那个文件，而那个文件真的存在。
    """
    doc = (REPO_ROOT / "RTK.md").read_text(encoding="utf-8")
    assert "## 5. Agent 不变量" in doc, "RTK.md 的这一节被改名了，守卫要一起改"
    section = doc.split("## 5. Agent 不变量", 1)[1].split("\n## ", 1)[0]

    for stale in ("harness 是生产模型循环", "P10 目标为", "描述切换前的现行运行时"):
        assert stale not in section, f"运行时说明又回到了切换前的写法：{stale!r}"
    # 点名的必须是**运行时装的那一份**：发行物随仓库提供（vendor/harness），digest 在
    # `scripts/harness_artifact_pins.py`；项目内的 packages/agent-harness 只是冻结历史。
    assert "yanxu_harness/core/agent_loop.py" in section, "没有点名唯一活动模型循环是哪个文件"
    assert "vendor/harness" in section, "没说清运行时循环来自随仓库提供的发行物"
    assert "harness_artifact_pins.py" in section, "没说清发行物的 digest 钉在哪里"
    assert "packages/agent-harness" not in section, (
        "把项目内冻结副本写成了权威源；它只是迁移期的历史与对照"
    )
    loop_file = HARNESS_CORE_DIR / "agent_loop.py"
    assert loop_file.is_file(), f"RTK.md 点名的循环在运行时里不存在：{loop_file}"
    assert "backend/agent_core/" in section, "没说清旧路径现在只是兼容别名"
    assert "backend/agent_runtime/selection.py" in section, "没说清引擎由服务端判据决定"
    assert (REPO_ROOT / "backend" / "agent_runtime" / "selection.py").is_file()


def test_only_the_persistence_layer_opens_a_database_connection() -> None:
    """§8-6「Service/Store 仍是单一持久权威」里上面那条黑名单**管不到**的那一半。

    审计（第五十三次）指出：core 的导入黑名单只遍历 `py_files(CORE_DIR)`，而 `backend/agent_runtime/`
    作为宿主适配层本来就要用 `agent_store` 与 `backend.ai` —— 所以「单一权威」不能靠那张表说完。
    能机械判的命题是这两个：整个 `backend/` 里只有持久层文件开数据库连接；core 与 runtime 都不 import sqlite3。
    白名单要是不小心写宽了，下面那圈「这些文件真存在」的断言会一起失效，所以两边都有牙。
    """
    allowed = {
        "backend/agent_database.py",
        # agent.sqlite3 离线压缩与维护属于持久层（备份快照与 CLI 共用）。
        "backend/agent_store_compaction.py",
        # A0-4/A0-5：会话、审计与登录冷却住在 <vault>/.storyide/auth.sqlite3，
        # 与故事库分开；它是持久层，不是业务层。
        "backend/auth/store.py",
        # 实验性多 Agent 推演与自定义智能体元数据住在 <vault>/.storyide/simulations.sqlite3，
        # 与故事库分开；它是持久层，不是业务层。
        "backend/agent_simulations.py",
        "backend/story_state.py",
        "backend/story_backup.py",
        # 项目备份的恢复/导入服务直接读取归档内的 SQLite 元数据与行；它是备份持久层。
        "backend/project_backup_service.py",
        "backend/knowledge_store.py",
        "backend/sqlite_support.py",
        "backend/upgrade.py",
        # Vault 只读存储体检（?mode=ro）直接检查各 SQLite 库的大小与行数；属于维护持久层。
        "backend/vault_maintenance.py",
    }
    for name in sorted(allowed):
        assert (REPO_ROOT / name).is_file(), f"白名单里的持久层文件不在了：{name}（这条守卫就变成空转）"
    connect_sites: list[str] = []
    sqlite_importers: list[str] = []
    for path in sorted((REPO_ROOT / "backend").rglob("*.py")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            if "sqlite3.connect(" in line:
                connect_sites.append(f"{rel}:{lineno}")
            if rel.startswith(("backend/agent_core/", "backend/agent_runtime/")) \
                    and re.search(r"^(?:import|from)\s+sqlite3\b", line):
                sqlite_importers.append(f"{rel}:{lineno}")
    assert [s for s in connect_sites if s.split(":")[0] not in allowed] == [], \
        f"开数据库连接的地方必须只有持久层：{connect_sites}"
    assert sqlite_importers == [], f"core 与 runtime 都不该 import sqlite3（持久化只有 Service/Store 一条路）：{sqlite_importers}"


def test_declared_console_scripts_are_all_installable() -> None:
    """pyproject 里每条 `[project.scripts]` 的模块都必须真会被装出去（静态，不造 venv）。

    来历：作者按 #24 裁定「修可安装入口，不删声明」，所以第五十五次摘掉 `xfail(strict=True)`，
    这条从「记着缺陷」变成「拦住回归」。摘掉之前它今天**必红**（`storyide -> run:main`，
    而 `run` 不在 `packages` 也没有 `py-modules`）—— 那一步是本轮的 RED 证据。
    判据只看会被装出去的东西：显式 `packages` + `py-modules`。
    第二半：入口点指的属性必须真的在那个模块里 —— 只查模块会把 `backend.cli:nonsense`
    这种装得上、跑不了的写法放过去。
    """
    import ast

    scripts, packages, py_modules = _pyproject_declared()
    assert scripts, "pyproject 里没有 console script 了 —— 这条守卫就该红着问一句是不是忘了摘标记"
    installed = packages | set(py_modules)

    def _distributable(module: str) -> bool:
        """入口模块会被装出去吗：列出的包本身、那个包的**子模块**，或列出的 py-module。

        只按「等于某个 package」判会把 `backend.cli` 这种**包内子模块**误判成装不出去 ——
        我第一版就是这么错的，红的是刚修好的那条入口。
        """
        if module in installed:
            return True
        return any(module.startswith(f"{pkg}.") for pkg in packages)

    undistributed = sorted(
        f"{name} -> {value}" for name, value in scripts.items()
        if not _distributable(value.split(":", 1)[0])
    )
    assert not undistributed, f"这些 console script 指到装不出去的模块：{undistributed}（任务 #24）"

    missing_attrs = []
    for name, target in scripts.items():
        module, _, attr = target.partition(":")
        as_dir = REPO_ROOT / Path(*module.split("."))
        source = (as_dir / "__init__.py") if as_dir.is_dir() else as_dir.with_suffix(".py")
        if not source.is_file():
            missing_attrs.append(f"{name} -> {target}（找不到 {source.relative_to(REPO_ROOT)}）")
            continue
        tree = ast.parse(source.read_text(encoding="utf-8"))
        bound = {
            node.name for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }
        # 再导出也算：`storyide-mcp` 走的就是 `mcp_server/__init__.py` 里 import 进来的 main
        for node in tree.body:
            if isinstance(node, ast.Import):
                bound |= {(a.asname or a.name.split(".")[0]) for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                bound |= {(a.asname or a.name) for a in node.names}
        if attr.strip() and attr.strip() not in bound:
            missing_attrs.append(f"{name} -> {target}（{source.name} 里没有 {attr.strip()}）")
    assert not missing_attrs, f"console script 指到不存在的函数：{missing_attrs}"



# ── pyproject 的读法：3.10 上没有 tomllib 也要能做事（见本节末尾那三条守卫）──────────
_TABLE_RE = re.compile(r"^\[([^\]]+)\]\s*$")
_PAIR_RE = re.compile(r'^([A-Za-z0-9_-]+)\s*=\s*(.*)$')


def _toml_scalar(text: str) -> str:
    """只认这个文件里真出现过的形状：带引号的单值。"""
    body = text.strip().strip('"').strip("'")
    return body


def _toml_array(text: str) -> list[str]:
    inner = text.strip()
    if inner.startswith("["):
        inner = inner[1:]
    if inner.endswith("]"):
        inner = inner[:-1]
    return [part.strip().strip('"').strip("'") for part in inner.split(",") if part.strip()]


def _strip_trailing_comment(line: str) -> str:
    """`#` 只有在引号外才算注释 —— 值里带 `#` 的 TOML 字符串不能被吃掉。"""
    quote = ""
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#":
            return line[:index]
    return line


def _mini_toml(text: str) -> tuple[dict[str, str], set[str], set[str]]:
    """这个仓库的 pyproject 里**只被那两条判据用到的**三样东西的最小解析器。

    为什么不干脆 skip：`requires-python` 的下界是 3.10，而 `tomllib` 是 3.11 才进标准库的；
    在 3.10 且没装第三方 toml 的 job 里 skip，等于那道守卫在最需要它的版本上失明。
    为什么不怕手写跑偏：`test_the_minimal_parser_agrees_with_tomllib_field_by_field`
    会拿 `tomllib` 在同一份文件上逐字段对账，两边不一致就红。
    """
    scripts: dict[str, str] = {}
    packages: set[str] = set()
    py_modules: set[str] = set()
    table = ""
    pending: tuple[str, list[str]] | None = None
    for raw in text.splitlines():
        line = _strip_trailing_comment(raw).strip()
        if not line:
            continue
        if pending is not None:
            pending[1].append(line)
            if "]" in line:
                key, chunks = pending
                target = packages if key == "packages" else py_modules
                target.update(_toml_array(",".join(chunks)))
                pending = None
            continue
        header = _TABLE_RE.match(line)
        if header:
            table = header.group(1).strip().strip('"')
            continue
        pair = _PAIR_RE.match(line)
        if not pair:
            continue
        key, value = pair.group(1), pair.group(2).strip()
        if table == "project.scripts":
            scripts[key] = _toml_scalar(value)
        elif table == "tool.setuptools" and key in {"packages", "py-modules"}:
            if value.startswith("[") and not value.endswith("]"):
                pending = (key, [value])
            else:
                target = packages if key == "packages" else py_modules
                target.update(_toml_array(value))
    return scripts, packages, py_modules


def _pyproject_declared() -> tuple[dict[str, str], set[str], set[str]]:
    """读 `[project.scripts]` + `[tool.setuptools]` 的 packages / py-modules，带回退链。

    3.11+ 用标准库；3.10 上若有 `tomli`/setuptools 自带的就用它；都没有就用上面那份
    最小解析（它不是「差不多对」的兜底，是被对账用例钉住的第二条实现）。
    """
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    loader = None
    for name in ("tomllib", "tomli"):
        try:
            loader = __import__(name)
            break
        except ImportError:
            continue
    if loader is not None:
        cfg = loader.loads(text)
        setuptools = cfg["tool"]["setuptools"]
        return (dict(cfg["project"].get("scripts", {})),
                set(setuptools.get("packages", [])),
                set(setuptools.get("py-modules", [])))
    return _mini_toml(text)



# ── pyproject 的读法必须能在 3.10 上跑（评审 astra 2026-09-24 第 3 条）────────────
#
# `tomllib` 是 3.11 才进标准库的，而 `requires-python = ">=3.10"` 是发布矩阵：
# `python-floor` job 在 3.10 上跑全量套件时，上面那条守卫会直接 ImportError ——
# 红在**读文件**那一步，而不是红在它保护的东西上。这里钉两件事：那份最小解析与**真解析器逐字段相等**（防漂移），以及**没有 tomllib 时仍然
# 读得出来**（防「只在 3.12 绿」）。第五十八次写「本机没有 3.10」；现在 3.10 与 3.11 两套
# venv 在本机各跑一遍，CI 的 python-floor 也是判据 —— 那句过期话已随之改掉。

def _declared_without_toml_module(source: str) -> str:
    """在**一个把 tomllib / tomli 都挡掉的子进程**里读 pyproject，回印结果。

    子进程是必须的：本进程的 import 缓存与 meta_path 由跑起来的 pytest 先设好了，
    在同一个进程里 monkeypatch 会让「被测的那条路」其实由父进程替它走完（第 53 轮
    MX97 就栽在这个形状上）。
    """
    import subprocess
    import sys

    script = (
        "import sys\n"
        "class _Block:\n"
        "    def find_module(self, name, path=None):\n        return None\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name in ('tomllib', 'tomli') or name.startswith('tomli.'):\n"
        "            raise ImportError('blocked by test: pretending Python 3.10 with no tomli')\n"
        "        return None\n"
        "sys.meta_path.insert(0, _Block())\n"
        "for mod in list(sys.modules):\n"
        "    if mod in ('tomllib', 'tomli'):\n        del sys.modules[mod]\n"
        "sys.path.insert(0, %r)\n"
        # 本文件所在目录也要插上：pytest 的 prepend 导入模式平时就是这么让顶层那句
        # `from child_process import ...` 成立的，而这里是自己 exec_module，没有那层照顾。
        "sys.path.insert(0, %r)\n"
        "import importlib.util\n"
        "spec = importlib.util.spec_from_file_location('boundary', %r)\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "print(m._pyproject_declared())\n"
        % (str(REPO_ROOT), str(Path(__file__).resolve().parent), str(Path(__file__).resolve()))
    )
    done = run_python_child(["-c", script], cwd=REPO_ROOT)
    assert done.returncode == 0, done.stderr[-1200:]
    return done.stdout.strip()


def test_the_pyproject_reader_works_without_tomllib() -> None:
    """Python 3.10 上（且没装第三方 toml 时）这条守卫也要能做事，而不是先炸在读文件上。"""
    printed = _declared_without_toml_module("")
    assert "backend.cli:main" in printed or "storyide" in printed, printed
    assert "backend" in printed, printed


def test_the_minimal_parser_agrees_with_tomllib_field_by_field() -> None:
    """自己那份最小解析不许悄悄漂移：与**真正的** TOML 解析器在同一份 pyproject 上逐字段对账。

    这是「为了兼容而手写解析器」唯一负责任的写法 —— 不然它会变成一个「永远返回上次那份答案」
    的摆设，而标准库那条路才是真判据。

    oracle 按 `tomllib → tomli` 找：第五十八次那条 3.10 的修复只改了**被测方**的回退链，
    这条用例自己还写着裸的 `import tomllib`，于是它在 3.10 上 `ModuleNotFoundError` ——
    守卫比它守的东西先坏（CI python-floor 实测）。两个 oracle 都没有时**点名 skip**：
    那一格在 3.10 上确实没法对账，而为它加一个第三方依赖是作者的依赖决定，不由用例自己做。
    """
    oracle = None
    for name in ("tomllib", "tomli"):
        try:
            oracle = __import__(name)
            break
        except ImportError:
            continue
    if oracle is None:
        pytest.skip("这台机器既没有 tomllib（3.10 以下）也没有装 tomli —— "
                    "对账需要第三方 TOML 解析器当 oracle，环境阻塞记名，不拿最小那份自己对自己")

    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    cfg = oracle.loads(text)
    expected = (
        dict(cfg["project"].get("scripts", {})),
        set(cfg["tool"]["setuptools"].get("packages", [])),
        set(cfg["tool"]["setuptools"].get("py-modules", [])),
    )
    assert _mini_toml(text) == expected, f"手写那份与 tomllib 不一致：{_mini_toml(text)} ≠ {expected}"


def test_no_unguarded_tomllib_import_left_in_the_repo() -> None:
    """别处再写裸的 `import tomllib`，3.10 那一格会重新坏掉 —— 这条钉住「只有一处读 pyproject」。"""
    offenders = []
    for path in sorted((REPO_ROOT / "tests").rglob("*.py")) + sorted((REPO_ROOT / "scripts").rglob("*.py")):
        if "__pycache__" in str(path):
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if re.search(r"^\s*import tomllib\s*$", line):
                if "import tomllib" in text and "loader = __import__(name)" not in text:
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno}")
    assert offenders == [], f"这些地方的 `import tomllib` 没有 3.10 兜底：{offenders}"


def _wait_for_sites_missing_the_asyncio_timeout() -> tuple[list[str], int]:
    """返回 (缺陷清单, 归属到某个 try 的 `wait_for` 点数)。

    两处容易写错，都是这轮实测出来的：
    * **每个 `wait_for` 只归最内层那个 try**。整棵子树扫会让外层 try 替内层受过 ——
      `provider.py` 那个队列循环外层是 `except queue.Empty`、内层本来就接住了
      `asyncio.TimeoutError`，扫子树会把一条好代码报成缺陷。
    * **`try/finally`（没有 handler）不算缺陷**：它不吞异常，超时照样往上抛。
    覆盖的判定：handler 点名 `asyncio.TimeoutError`、或 `Exception`/裸 except、或点名同文件
    模块级那个把两个类都列进去的常量（`Assign` 与 `AnnAssign` 都要认 —— 生产写的是带注解的）。
    """
    offenders: list[str] = []
    sites = 0
    for path in sorted((REPO_ROOT / "backend").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        covered_names: set[str] = set()
        for node in tree.body:
            value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
            if isinstance(value, ast.Tuple) and any(_exception_name(e) == "asyncio.TimeoutError"
                                                   for e in value.elts):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                covered_names.update(t.id for t in targets if isinstance(t, ast.Name))
        trys = [n for n in ast.walk(tree) if isinstance(n, ast.Try)]
        for call in (c for c in ast.walk(tree)
                     if isinstance(c, ast.Call) and _exception_name(c.func).endswith("wait_for")):
            owners = [t for t in trys
                      if (t.lineno, t.col_offset) <= (call.lineno, call.col_offset)
                      and (call.lineno, call.col_offset) <= (t.end_lineno, t.end_col_offset)]
            if not owners:
                continue
            # 最内层 = 起点最靠后（同起点时取跨度最短）的那一个 try
            owner = max(owners, key=lambda t: (t.lineno, t.col_offset, -t.end_lineno))
            sites += 1
            if not owner.handlers:
                continue  # try/finally 不吞异常，超时照样往上抛
            handled = {_exception_name(h.type) for h in owner.handlers}
            if handled & {"BaseException", "Exception", "asyncio.TimeoutError"}:
                continue
            if any(h.type is None for h in owner.handlers):
                continue  # 裸 except 什么都接
            if handled & covered_names:
                continue
            offenders.append(f"{path.relative_to(REPO_ROOT)}:{owner.lineno} 只点名 {sorted(handled)}")
    return offenders, sites


def _exception_name(node: ast.expr | None) -> str:
    if node is None:
        return ""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return ""


def test_every_async_wait_for_catches_the_timeout_3_10_raises() -> None:
    """包着 `asyncio.wait_for` 的 try 必须接得住 **3.10 那一个**超时类。

    3.10 里 `asyncio.TimeoutError` 与内置 `TimeoutError` 是两个类，3.11 才合并 —— 所以
    `except TimeoutError` 在发布下界上等于没写。`backend/agent_tools.py` 那两处就是这么坏的：
    取消路径漏出 asyncio 异常（CI python-floor 3.10 报 `asyncio.exceptions.TimeoutError`），
    而轮询那处更糟 —— 每个 `run_bash` 调用第一次 0.1 秒未返回就抛出去，工具在 3.10 上根本不能用。
    只在 3.12 绿的守卫拦不住这一类，所以这条按**源码形状**判：任何解释器上跑都该给同样答案。
    """
    offenders, sites = _wait_for_sites_missing_the_asyncio_timeout()
    assert sites >= 3, (
        f"至少要看到三处 `wait_for`（agent_tools 两处 + provider/service），实得 {sites} —— "
        "解析瞎了的时候这条就是空断言")
    assert offenders == [], "这些 wait_for 的超时会漏出 3.10：\n" + "\n".join(offenders)
