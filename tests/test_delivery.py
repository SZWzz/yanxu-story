import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_current_base_has_rebuild_delivery_contract():
    """发布契约必须点名真实构建入口。

    逐条映射（旧断言 → 新等价物，见 coverage §3）：
      frontend/build.mjs                      → frontend/vite.config.ts
      frontend/playwright.config.mjs          → frontend/playwright.config.ts
      frontend/browser-tests/storyide-rebuild.spec.mjs → frontend/browser-tests/shell.spec.ts
      frontend/host-adapter.js（Tauri 桥）     → 本版明确后置，改为负向守卫：
                                                发布链里不得再引用它
    """
    version_text = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+(?:[ab]\d+|rc\d+)?", version_text), version_text
    package_path = ROOT / "frontend" / "package.json"
    assert package_path.is_file()
    package = json.loads(package_path.read_text(encoding="utf-8"))
    assert package["type"] == "module"
    assert {"build", "typecheck", "test"} <= set(package["scripts"])
    assert "test:browser" in package["scripts"]
    assert "@playwright/test" in package.get("devDependencies", {})
    assert (ROOT / "frontend" / "vite.config.ts").is_file()
    assert (ROOT / "frontend" / "playwright.config.ts").is_file()
    assert (ROOT / "frontend" / "browser-tests" / "shell.spec.ts").is_file()
    assert not (ROOT / "frontend" / "host-adapter.js").is_file()

    shipped = "\n".join(
        [
            (ROOT / "Dockerfile").read_text(encoding="utf-8"),
            (ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8"),
            package_path.read_text(encoding="utf-8"),
        ]
    )
    for retired in ("host-adapter", "build.mjs", "gate:app", "fonts:setup", "esbuild frontend/app.js"):
        assert retired not in shipped, f"发布链仍引用已退役入口：{retired}"

    assert (ROOT / "compose.yaml").is_file()
    assert (ROOT / ".github" / "workflows" / "quality.yml").is_file()
    assert (ROOT / "run.py").read_text(encoding="utf-8").find("backend.main:app") >= 0


def test_delivery_files_keep_the_single_current_runtime_and_semantic_adapter():
    """一个运行时、一条静态路径。

    旧断言 `"/static/app.js" in index` 与 `"story-language-runtime.js" in index` 保护的是
    “被服务的文档只接一套前端运行时”。新构建里文档由 Vite 重写，因此等价断言改为：
    构建 base 必须等于后端挂载点 /static/，源入口只有一个 module script，且旧 Alpine
    与实体高亮入口（本版后置）不得残留在源码里。
    """
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8")
    index = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    vite = (ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")

    assert "backend.main:app" in compose or "storyide" in compose
    assert "pytest" in workflow
    assert "test:browser" in workflow

    assert "base: '/static/'" in vite
    assert index.count('type="module"') == 1
    assert "/src/main.tsx" in index
    for retired in ("/static/app.js", "story-language-runtime.js", "alpine"):
        assert retired not in index, f"新入口仍带着旧运行时：{retired}"


def test_the_declared_python_floor_is_actually_executed_by_ci():
    """`requires-python` 的下界必须由一个 CI job 真的跑过，否则它只是文案。

    P01 打包基线 §2.6 量到的正是这件事：声明 `>=3.10`，而 CI 只有 3.12、Docker 只有 3.11，
    于是「支持 3.10」从来没被执行过。守卫把两边钉在一起：下界改了而矩阵没跟着改，这里就叫。
    """
    floor = re.search(r'requires-python = ">=([0-9]+\.[0-9]+)"',
                      (ROOT / "pyproject.toml").read_text(encoding="utf-8")).group(1)
    workflow = (ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8")
    matrix = re.search(r"python-version:\s*\[([^\]]*)\]", workflow)
    assert matrix is not None, "CI 里没有跑版本矩阵的 job"
    versions = re.findall(r"[\"']([0-9]+\.[0-9]+)[\"']", matrix.group(1))
    assert floor in versions, f"包声明的下界 {floor} 不在 CI 矩阵 {versions} 里 —— 那条声明不可证"
