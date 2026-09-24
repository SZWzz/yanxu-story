"""`storyide` 命令的入口：启动逻辑放在**包内**，因为它必须能被装出去。

来历（作者裁定 #24）：`pyproject` 写的是 `storyide = "run:main"`，而仓库根的 `run.py` 不在
`[tool.setuptools].packages` 里、也没有 `py-modules` —— 装好的 wheel 里敲这条命令就是
ModuleNotFoundError（实测三条路：`entry_point.load()` / wheel `RECORD` 里没有 `run.py` /
`find_spec('run')` 是 MISSING）。作者选的是「指向包内专用启动函数」，不删声明、不 `py-modules`，
`run.py` 继续留作仓库里的开发入口（`python run.py` 与 `--reload` 行为不变）。

与 `run.py` 有三处**刻意**不同，都是「发行物里不该做的事」：

* 不在 import 失败时替用户 `pip install -r requirements.txt` —— 依赖归安装这一步管，缺就报缺；
* 不 `subprocess` 起 `uvicorn --reload` —— reload 要源码树，装出来的包没有；只在源码检出时才走；
* 不调 `scripts/vendor_assets.py` —— `scripts/` 不在 wheel 里，所以缺资源时**只给指引**，不联网补。

host / port 的解析沿用现有那条链，不另起一份：`backend.main` 在导入期已经把
`STORYIDE_HOST` 与 `config.yaml` 合进 `config['server']`（#22 修的就是它在 site-packages 下的读法），
`PORT` 环境变量是 `run.py` 原有行为里唯一没被 `backend.main` 覆盖的一条，所以在下面补上。
"""

from __future__ import annotations

import os
from pathlib import Path


def _is_installed_layout(module_file: str | os.PathLike[str]) -> bool:
    """这个模块是从 site-packages/dist-packages 里加载的吗。

    `reload` 只在源码检出里有意义（uvicorn 要盯着源码重编译），所以「装出去的发行物」必须
    无条件关掉它 —— 传 `reload=True` 又要 app 对象而不是导入字符串，uvicorn 会直接报错。
    """
    parts = Path(str(module_file)).parts
    return any(p in {"site-packages", "dist-packages"} for p in parts)


def resolve_bind() -> tuple[str, int]:
    """返回 (host, port)。优先级与 `run.py` 一致：环境变量 → config.yaml → 默认。"""
    from . import main as backend_main

    server = backend_main.config.get("server") or {}
    host = str(os.getenv("STORYIDE_HOST", "").strip() or server.get("host") or "127.0.0.1").strip()
    port_raw = os.getenv("PORT", "").strip() or server.get("port") or 8000
    return host, int(port_raw)


def _missing_asset_warnings() -> list[str]:
    """资源缺失只报，不修：两条都是「作者看得见界面吗」的前置。"""
    from . import main as backend_main

    warnings: list[str] = []
    if backend_main._ui_index() is None:
        warnings.append(
            "没有前端构建产物，界面不会加载。构建：npm --prefix frontend run build"
        )
    elif not backend_main._vendored_assets_ready():
        warnings.append(
            "离线前端库缺失，导出页与分享页会是空白框。补齐：python scripts/vendor_assets.py"
        )
    return warnings


def main() -> None:
    import uvicorn

    from . import main as backend_main

    host, port = resolve_bind()
    display_host = "localhost" if host in {"127.0.0.1", "::1"} else host
    print(f"📝 StoryIDE → http://{display_host}:{port}  (Ctrl+C to stop)", flush=True)
    for line in _missing_asset_warnings():
        print(f"WARNING: {line}", flush=True)

    reload_enabled = bool((backend_main.config.get("server") or {}).get("reload", False))
    if reload_enabled and not _is_installed_layout(backend_main.__file__):
        uvicorn.run("backend.main:app", host=host, port=port, reload=True)
        return
    uvicorn.run(backend_main.app, host=host, port=port)


if __name__ == "__main__":
    main()
