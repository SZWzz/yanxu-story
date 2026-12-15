"""登录页：一套壳、两套字段、无构建产物也能登录。

设计稿：`docs/design/proposals/2026-12-01-login-and-account-entry.md`。
这一轮把登录页从两个硬编码深色的 HTML 片段收成一个服务端渲染器，判据有三类：

1. 两种模式（本地密码 / 账号服务）都渲染出正确字段与链接；
2. 颜色只来自 `frontend/src/design/globals.css` 的 token（漂移即红）；
3. 不依赖 `frontend/dist`，也没有必须靠 JS 才能切换的模式标签。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _snapshot(
    root: Path,
    *,
    auth: str | None = None,
    identity_url: str = "",
    identity_store: Path | None = None,
):
    from backend.bootstrap.config import load_config_snapshot

    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    auth_block = auth or (
        "  enabled: true\n"
        "  password: 'correct-horse-battery'\n"
        "  api_key: ''\n"
        "  secret_key: 'login-page-test-secret'\n"
    )
    config_path.write_text(
        "app:\n  name: Login Page Test\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {root / 'vault'}\n  plugins_dir: {root / 'plugins'}\n"
        f"authentication:\n{auth_block}"
        "identity:\n"
        f"  url: {identity_url}\n"
        "  device_name: Login Page Test\n"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("9.0.0-test\n", encoding="utf-8")
    environ = {"STORYIDE_CONFIG_FILE": str(config_path)}
    if identity_store is not None:
        environ["STORYIDE_IDENTITY_STORE"] = str(identity_store)
    return load_config_snapshot(source_root=root, cwd=root, environ=environ)


def _client(snapshot, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    app = main.create_app(snapshot)
    app.state.static_root = tmp_path / "missing-dist"
    return TestClient(app)


def _style(html: str) -> str:
    match = re.search(r"<style>(.*?)</style>", html, re.S)
    assert match is not None
    return match.group(1)


def test_password_login_renders_without_a_built_bundle(tmp_path):
    snapshot = _snapshot(tmp_path / "cfg")
    with _client(snapshot, tmp_path) as client:
        response = client.get("/login")

    assert response.status_code == 200, response.text[:300]
    assert 'name="password"' in response.text
    assert "访问密码" in response.text
    assert 'action="/login"' in response.text
    assert "邀请码" not in response.text
    assert "/static/theme-boot.js" in response.text


def test_identity_login_exposes_register_as_a_plain_link(tmp_path):
    snapshot = _snapshot(
        tmp_path / "cfg",
        identity_url="http://nas.test:18080",
        identity_store=tmp_path / "identity" / "tokens.json",
    )
    with _client(snapshot, tmp_path) as client:
        response = client.get("/login")

    assert response.status_code == 200
    assert 'name="email"' in response.text
    assert 'name="password"' in response.text
    assert 'href="/login?mode=register"' in response.text
    assert 'name="invite_code"' not in response.text


def test_register_mode_shows_the_invite_form(tmp_path):
    snapshot = _snapshot(
        tmp_path / "cfg",
        identity_url="http://nas.test:18080",
        identity_store=tmp_path / "identity" / "tokens.json",
    )
    with _client(snapshot, tmp_path) as client:
        response = client.get("/login?mode=register")

    assert response.status_code == 200
    assert 'name="invite_code"' in response.text
    assert 'name="display_name"' in response.text
    assert 'action="/register"' in response.text
    assert "注册并登录" in response.text
    assert 'href="/login"' in response.text


def test_error_copy_is_mapped_to_readable_chinese(tmp_path):
    snapshot = _snapshot(tmp_path / "cfg")
    with _client(snapshot, tmp_path) as client:
        wrong = client.get("/login?error=incorrect_password")
        invalid_invite = client.get("/login?error=invalid_invite")
        offline = client.get("/login?error=identity_offline")

    assert "密码不正确" in wrong.text
    assert "邀请码无效" in invalid_invite.text
    assert "账号服务暂时不可达" in offline.text
    assert 'role="alert"' in wrong.text


def test_lockout_uses_the_same_shell_and_says_when_to_retry():
    from backend.http.login_page import render_login_page

    html = render_login_page(
        app_name="Yanxu Story",
        mode="password",
        error="locked",
        locked=True,
        retry_after=42,
    )

    assert "42" in html
    assert "disabled" in html
    assert 'action="/login"' in html


def test_login_style_has_no_hardcoded_colours():
    from backend.http.login_page import render_login_page

    for mode in ("password", "login", "register"):
        html = render_login_page(app_name="Yanxu Story", mode=mode)
        style = _style(html)
        hexes = re.findall(r"#[0-9a-fA-F]{3,8}\b", style)
        assert hexes == [], f"{mode} 的样式里出现硬编码颜色: {hexes}"


def test_light_and_dark_are_real_class_switches():
    from backend.http.login_page import render_login_page

    light = render_login_page(app_name="Yanxu Story", mode="login", theme="light")
    dark = render_login_page(app_name="Yanxu Story", mode="login", theme="dark")

    assert '<html lang="zh-CN" data-theme="storyide-light">' in light
    assert '<html lang="zh-CN" class="dark" data-theme="storyide-dark">' in dark
    assert "--canvas:" in light and "--canvas:" in dark


def _read_css_tokens() -> dict[str, dict[str, str]]:
    """Parse the two blocks of globals.css and resolve one level of var()."""

    css = (REPO_ROOT / "frontend/src/design/globals.css").read_text(encoding="utf-8")
    blocks: dict[str, dict[str, str]] = {}
    for name, selector in (("light", ":root"), ("dark", ".dark")):
        start = css.index(selector + " {")
        end = css.index("\n}", start)
        body = css[start:end]
        values = dict(re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", body))
        blocks[name] = values

    def resolve(block: dict[str, str], key: str) -> str:
        value = block[key].strip()
        match = re.fullmatch(r"var\((--[a-z0-9-]+)\)", value)
        return block[match.group(1)].strip() if match else value

    return {
        theme: {key: resolve(values, key) for key in values if key in values}
        for theme, values in blocks.items()
    }


def test_login_tokens_match_the_design_palette():
    from backend.http import login_page

    blocks = _read_css_tokens()
    for theme, expected in (("light", login_page.LOGIN_TOKENS_LIGHT), ("dark", login_page.LOGIN_TOKENS_DARK)):
        for name, value in expected.items():
            assert blocks[theme][name] == value, f"{theme} {name} 与 globals.css 不一致"


def test_app_name_is_escaped():
    from backend.http.login_page import render_login_page

    html = render_login_page(app_name='<script>alert(1)</script>', mode="password")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_brand_panel_states_the_task_and_drops_the_local_first_claims():
    """扉页只说作者要做的事，不再替产品做存储/隐私承诺。

    2026-12-04 作者反馈：左栏底部「本地优先 / 作品保存在这台设备」与卡片外
    「本地优先 · 不替你上传稿件」既不是定位语也不是必要信息，读起来像免责声明。
    这三句都不该再出现；扉页只留一句 slogan 和版本号。
    """

    from backend.http.login_page import LOGIN_SLOGAN, render_login_page

    html = render_login_page(app_name="Yanxu Story", mode="login", version="9.0.0-test")

    assert LOGIN_SLOGAN in html
    for claim in ("本地优先", "作品保存在这台设备", "不替你上传稿件"):
        assert claim not in html, f"登录页不该再出现「{claim}」"


def test_slogan_is_set_as_a_display_line_not_a_caption():
    """slogan 是扉页的标题行，不是 logo 下面的一行灰色说明。

    17px 是下限：13px 的 `ink-2` 正是上一版被作者否掉的「说明文字」形态。
    颜色允许 `ink` 或 `ink-2`，但不允许 `ink-3`（那是版本号/帮助文字的档位）。
    """

    from backend.http.login_page import render_login_page

    html = render_login_page(app_name="Yanxu Story", mode="login")
    style = _style(html)
    rule = re.search(r"\.brand \.slogan \{(.*?)\}", style, re.S)
    assert rule is not None, "slogan 没有自己的样式规则"
    body = rule.group(1)

    size = re.search(r"font-size:\s*(\d+)px", body)
    assert size is not None and int(size.group(1)) >= 17, "slogan 不能排成 13px 的说明文字"
    assert "var(--ink)" in body or "var(--ink-2)" in body, "slogan 用正文墨色，不用三级灰"
    assert "var(--ink-3)" not in body, "slogan 不能降到版本号那一档灰"


def test_brand_panel_is_a_centred_title_page():
    """logo 与 slogan 必须共用一条中轴。

    2026-12-04 作者反馈：slogan 左对齐、logo 居中，两者错开 90px（logo 可见墨迹
    只有 96px 宽、居中在 322，slogan 从 232 起排），看起来是坏的。扉页按书名页排：
    logo 与 slogan 居中，版本号贴底。
    """

    from backend.http.login_page import render_login_page

    html = render_login_page(app_name="Yanxu Story", mode="login")
    style = _style(html)

    brand = re.search(r"\.brand \{(.*?)\}", style, re.S)
    assert brand is not None
    assert "align-items: center" in brand.group(1), "扉页内容要水平居中"
    assert "text-align: center" in brand.group(1), "slogan 要居中，不能左对齐"

    lockup = re.search(r"\.brand \.lockup \{(.*?)\}", style, re.S)
    assert lockup is not None, "logo 与 slogan 应包在一个 lockup 里"
    assert "margin: auto 0" in lockup.group(1), "lockup 要在扉页里垂直居中"


def test_slogan_fits_one_line_in_the_brand_panel():
    """slogan 在 340px 扉页里必须单行，折行会把它变成两行说明文字。"""

    from backend.http.login_page import LOGIN_SLOGAN

    # 340px 面板 - 32px 内衬 × 2 = 276px 可用宽；20px 中文字约 20px/字。
    assert len(LOGIN_SLOGAN) <= 12, f"slogan 太长（{len(LOGIN_SLOGAN)} 字），会在扉页里折行"
    assert LOGIN_SLOGAN.endswith("。"), "slogan 以句号收尾，和产品其他文案一致"


def test_colophon_keeps_only_the_version():
    """版本号是扉页的版权页信息，保留；没有版本号时不留空壳。"""

    from backend.http.login_page import render_login_page

    html = render_login_page(app_name="Yanxu Story", mode="login", version="9.0.0-test")
    assert '<p class="colophon">v9.0.0-test</p>' in html

    blank = render_login_page(app_name="Yanxu Story", mode="login", version="")
    assert 'class="colophon"' not in blank


def test_the_page_has_no_outside_footnote():
    """卡片外那行小字连同它的样式一起删掉，不留死代码。"""

    from backend.http.login_page import render_login_page

    html = render_login_page(app_name="Yanxu Story", mode="login")
    assert "footnote" not in html
