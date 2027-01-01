"""前端打的每一条 `/api/...` 路由，后端必须真的注册过（P0-1，2026-11-24 第二轮审计）。

审计发现：交付面板每次打开都打 `/api/story/deliveries/word-count`，而后端注册的是
`/api/story/word-count` —— 真实应用上 400，界面静默地少一格。**没有任何测试覆盖这两个 URL**，
所以它从「创作者缺失功能 2」交付那天起就一直是坏的。

这一文件守的是「前端说的路由 == 后端注册的路由」这一层。它比逐条补 URL 断言更值：
同类错误（拼错前缀、把子资源挂错父路径）会一次性被挡住。

**模板字符串按前缀比对**：`/api/story/chapters/${id}` 归一成 `/api/story/chapters`，
只要后端有以它为前缀的路由就算命中。不做这一步会报出上百条假缺陷（实测 83 条，
绝大多数是模板字符串被截断），那条门第一天就红，等于没有门。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
#: 扫**整个** `frontend/src`，不只是 `services/`：`features/` 与 `domain/` 里也有
#: 直接拼 `/api/...` 的地方（实测 7 个文件），只扫 services 等于给它们免检。
FRONTEND_SRC = ROOT / "frontend" / "src"

#: 前端字面量里出现、但不是后端路由的东西（静态资源、外部链接、测试夹具）。
_NOT_ROUTES = {
    "/api/story",  # 只是拼前缀用的常量，不是一条路由
}

_LITERAL = re.compile(r"['\"`](/api/[a-zA-Z0-9\-/_.]*)")
_INTERPOLATION = re.compile(r"\$\{")


def _live_routes() -> set[str]:
    """后端真正注册的路由（从 app 的 OpenAPI 表读，不猜）。"""

    from backend.main import app

    return set(app.openapi()["paths"])


def _frontend_literals() -> list[tuple[str, str]]:
    """`(文件, 字面量)` —— 只扫生产代码，不扫测试。"""

    found: list[tuple[str, str]] = []
    for path in sorted(FRONTEND_SRC.rglob("*.ts*")):
        if ".test." in path.name:
            continue
        for match in _LITERAL.finditer(path.read_text(encoding="utf-8")):
            found.append((path.relative_to(FRONTEND_SRC).as_posix(), match.group(1)))
    return found


def _prefix(literal: str) -> str:
    """模板字符串截到第一个插值之前；其余原样（去掉尾斜杠）。"""

    return _INTERPOLATION.split(literal)[0].rstrip("/")


def _matches(prefix: str, routes: set[str]) -> bool:
    """`prefix` 是某条路由的前缀（按路径段边界，不是字符串前缀）。"""

    if prefix in routes:
        return True
    for route in routes:
        if route.startswith(prefix) and route[len(prefix):len(prefix) + 1] in {"/", ""}:
            return True
    return False


def test_every_frontend_api_literal_matches_a_registered_route():
    routes = _live_routes()
    assert len(routes) > 300, f"路由表太小，这条断言是空的：{len(routes)}"

    offenders = []
    for filename, literal in _frontend_literals():
        prefix = _prefix(literal)
        if not prefix or prefix in _NOT_ROUTES:
            continue
        if not _matches(prefix, routes):
            offenders.append(f"{filename}: {literal}")

    assert not offenders, "前端打了后端没注册的路由：\n  " + "\n  ".join(sorted(set(offenders)))


def test_the_word_count_route_is_where_the_frontend_thinks_it_is():
    """P0-1 的具体形状：字数统计挂在 `/api/story/word-count`，不在交付路由下。"""

    routes = _live_routes()
    assert "/api/story/word-count" in routes
    assert "/api/story/word-count/target" in routes
    assert "/api/story/deliveries/word-count" not in routes


def test_the_scan_actually_reads_the_services():
    """一条空扫描会让上面两条永远绿。"""

    literals = _frontend_literals()
    assert len(literals) > 80, f"只扫到 {len(literals)} 条字面量，扫描器坏了"
    assert any(name == "services/delivery.ts" for name, _ in literals)
    # 只扫 services 会漏掉 features/ 与 domain/ 里直接拼路径的地方。
    assert any(name.startswith("features/") for name, _ in literals), "features/ 没被扫到"


def test_every_frontend_call_uses_a_method_the_route_supports():
    """路径对了、方法错了，一样是 405（P0-1 的同类）。

    `send('POST', '/api/documents/scan')` 这种：路由在，但只接受 GET。
    以前没有任何判据看这一层 —— 路径判据只比路径。
    """

    import re

    from backend.main import app

    spec = app.openapi()
    routes = set(spec["paths"])
    # `send(` 的调用有两种写法：单行与多行。只匹配单行会漏掉一半（实测 154 vs 101），
    # 而漏掉的那些恰恰是最长的路径 —— 判据的覆盖漏洞比判据本身更危险。
    call = re.compile(r"send\(\s*'(GET|POST|PUT|PATCH|DELETE)'\s*,\s*[`'\"]([^`'\"]+)")

    offenders = []
    for path in sorted(FRONTEND_SRC.rglob("*.ts*")):
        if ".test." in path.name:
            continue
        for match in call.finditer(path.read_text(encoding="utf-8")):
            method, raw = match.group(1).lower(), match.group(2)
            # 截到 query 或模板插值之前：那之后不是路径。
            target = re.split(r"[?$]", raw)[0].rstrip("/")
            if not target.startswith("/api"):
                continue
            candidates = [
                route
                for route in routes
                if route == target or (route.startswith(target) and route[len(target):len(target) + 1] in {"/", ""})
            ]
            if not candidates:
                offenders.append(f"{path.name}: {method.upper()} {target}（没有这条路由）")
            elif not any(method in spec["paths"][route] for route in candidates):
                offenders.append(f"{path.name}: {method.upper()} {target}（路由不接受 {method.upper()}）")

    assert not offenders, "前端用了后端不支持的方法：\n  " + "\n  ".join(sorted(set(offenders)))


def test_the_method_scan_covers_multi_line_calls():
    """扫描器自己也要有看守：多行调用占多数（实测 108/154），漏掉它们等于免检。"""

    import re

    call = re.compile(r"send\(\s*'(GET|POST|PUT|PATCH|DELETE)'\s*,\s*[`'\"]([^`'\"]+)")
    found = multi_line = 0
    for path in sorted(FRONTEND_SRC.rglob("*.ts*")):
        if ".test." in path.name:
            continue
        for match in call.finditer(path.read_text(encoding="utf-8")):
            found += 1
            if "\n" in match.group(0):
                multi_line += 1
    assert found > 140, f"只扫到 {found} 条 send() 调用，扫描器退化了（应 > 140）"
    assert multi_line > 90, f"多行调用只扫到 {multi_line} 条（应 > 90）"
