"""The one login page: password mode, account mode and invite registration.

Why this module exists: the product used to ship two login pages (`frontend/public/login.html`
for a local password, an inline HTML string for account mode) with different hard-coded dark
palettes that ignored the author's theme. This renderer owns the whole page so both modes share
one shell, one palette and one set of accessibility rules.

Constraints that shaped it:

* no `frontend/dist` dependency — the page must work when the UI bundle is missing;
* no JavaScript for mode switching — the tabs are ordinary links (`/login?mode=register`);
* colours only from the semantic tokens in `frontend/src/design/globals.css`;
* the browser's stored theme wins (theme-boot.js), the server default is only the initial class.
"""

from __future__ import annotations

from html import escape
from typing import Final

#: Semantic palette, copied from `frontend/src/design/globals.css`.
#: `tests/test_login_page.py` fails if these drift from that file.
LOGIN_TOKENS_LIGHT: Final[dict[str, str]] = {
    "--canvas": "oklch(0.958 0.006 282)",
    "--page": "oklch(0.978 0.004 282)",
    "--surface": "oklch(1 0 0)",
    "--inset": "oklch(0.962 0.006 282)",
    "--field": "oklch(0.962 0.006 282)",
    "--ink": "oklch(0.215 0.018 282)",
    "--ink-2": "oklch(0.42 0.02 282)",
    "--ink-3": "oklch(0.47 0.022 282)",
    "--line": "oklch(0.916 0.008 282)",
    "--line-soft": "oklch(0.946 0.006 282)",
    "--accent": "oklch(0.515 0.165 279)",
    "--accent-ink": "oklch(0.425 0.155 279)",
    "--accent-tint": "oklch(0.935 0.028 282)",
    "--red": "oklch(0.495 0.175 22)",
    "--red-tint": "oklch(0.956 0.017 17.462)",
}

LOGIN_TOKENS_DARK: Final[dict[str, str]] = {
    "--canvas": "oklch(0.195 0.012 282)",
    "--page": "oklch(0.222 0.014 282)",
    "--surface": "oklch(0.262 0.015 282)",
    "--inset": "oklch(0.238 0.014 282)",
    "--field": "oklch(0.278 0.016 282)",
    "--ink": "oklch(0.955 0.008 282)",
    "--ink-2": "oklch(0.785 0.016 282)",
    "--ink-3": "oklch(0.725 0.018 282)",
    "--line": "oklch(0.325 0.016 282)",
    "--line-soft": "oklch(0.285 0.014 282)",
    "--accent": "oklch(0.705 0.142 280)",
    "--accent-ink": "oklch(0.845 0.082 280)",
    "--accent-tint": "oklch(0.305 0.052 282)",
    "--red": "oklch(0.666 0.18 21.433)",
    "--red-tint": "oklch(0.666 0.18 21.433 / 0.14)",
}

_ERRORS: Final[dict[str, str]] = {
    "incorrect_password": "密码不正确，请再试一次。",
    "invalid_credentials": "邮箱或密码不正确。",
    "invalid_invite": "邀请码无效、已使用或已过期。",
    "email_taken": "这个邮箱已经有账号了，请直接登录。",
    "weak_password": "密码至少 8 位，最多 72 字节。",
    "identity_offline": "账号服务暂时不可达。作品仍保存在本机，恢复后再试。",
    "identity_tls": "账号服务的证书未通过校验：请确认 identity.url 是 HTTPS 地址，并在 identity.ca_bundle 指定它签发用的证书。",
    "vault_owned_by_another_account": "这个工作区属于另一个账号，当前账号不能打开。请用原账号登录；工作区确实换了主人时，由管理员在本机执行解绑。",
    "identity_error": "操作失败，请稍后再试。",
}

_MODES: Final[frozenset[str]] = frozenset({"password", "login", "register"})

#: The one line the front page says about the work. It names the task (long-form,
#: written slowly) instead of making a storage or privacy promise: the previous
#: "本地优先 / 作品保存在这台设备 / 不替你上传稿件" trio read as a disclaimer and
#: repeated the same claim three times (author feedback, 2026-12-04).
LOGIN_SLOGAN: Final[str] = "长篇，慢慢写。"


def _error_message(error: str, locked: bool, retry_after: int) -> str:
    if locked:
        seconds = max(1, int(retry_after))
        return f"尝试次数过多，请 {seconds} 秒后再试。"
    return _ERRORS.get(str(error or ""), "")


def _tokens_block() -> str:
    lines: list[str] = []
    for name, value in LOGIN_TOKENS_LIGHT.items():
        lines.append(f"    {name}: {value};")
    lines.append("    --shadow-card: 0 0 0 1px var(--line), 0 2px 6px oklch(0 0 0 / 0.06);")
    lines.append("    --font-sans: 'Noto Sans SC', 'Noto Sans CJK SC', 'Source Han Sans SC',"
                 " 'Microsoft YaHei', ui-sans-serif, system-ui, -apple-system, sans-serif;")
    dark: list[str] = []
    for name, value in LOGIN_TOKENS_DARK.items():
        dark.append(f"    {name}: {value};")
    dark.append("    --shadow-card: 0 0 0 1px var(--line), 0 2px 6px oklch(0 0 0 / 0.22);")
    return (
        "  :root {\n    color-scheme: light;\n" + "\n".join(lines) + "\n  }\n"
        "  .dark {\n    color-scheme: dark;\n" + "\n".join(dark) + "\n  }\n"
    )


def _fields(mode: str, locked: bool) -> str:
    disabled = " disabled" if locked else ""
    if mode == "password":
        return f"""
      <label for="password">访问密码</label>
      <input id="password" name="password" type="password" autocomplete="current-password"
             required autofocus{disabled} />
"""
    if mode == "login":
        return f"""
      <label for="email">邮箱</label>
      <input id="email" name="email" type="email" autocomplete="username"
             placeholder="you@example.com" required autofocus{disabled} />
      <label for="password">密码</label>
      <input id="password" name="password" type="password" autocomplete="current-password"
             placeholder="••••••••" required{disabled} />
"""
    return f"""
      <label for="email">邮箱</label>
      <input id="email" name="email" type="email" autocomplete="username"
             placeholder="you@example.com" required autofocus{disabled} />
      <label for="display_name">显示名（可选）</label>
      <input id="display_name" name="display_name" maxlength="120"
             placeholder="怎么称呼你"{disabled} />
      <label for="password">密码（至少 8 位）</label>
      <input id="password" name="password" type="password" autocomplete="new-password"
             minlength="8" required{disabled} />
      <label for="invite_code">邀请码</label>
      <input id="invite_code" name="invite_code" autocomplete="off"
             placeholder="yxinv_…" required{disabled} />
      <p class="help">邀请码由管理员在账号服务的「邀请码」页签发，只能用一次。</p>
"""


def _tabs(mode: str) -> str:
    if mode == "password":
        return ""
    login_current = ' aria-current="page"' if mode == "login" else ""
    register_current = ' aria-current="page"' if mode == "register" else ""
    return f"""
      <nav class="tabs" aria-label="登录方式">
        <a href="/login"{login_current}>登录</a>
        <a href="/login?mode=register"{register_current}>邀请码注册</a>
      </nav>
"""


def render_login_page(
    *,
    app_name: str,
    mode: str = "password",
    error: str = "",
    theme: str = "light",
    version: str = "",
    locked: bool = False,
    retry_after: int = 0,
) -> str:
    """Render the whole login document (no template engine, no JS requirement)."""

    mode = mode if mode in _MODES else "password"
    name = escape(str(app_name or "Yanxu Story"), quote=True)
    message = _error_message(error, locked, retry_after)
    dark = str(theme).strip() == "dark"
    html_class = ' class="dark"' if dark else ""
    data_theme = "storyide-dark" if dark else "storyide-light"
    disabled = " disabled" if locked else ""

    if mode == "password":
        heading, sub = "输入访问密码", "这个工作区设了访问密码。"
        action, submit = "/login", "进入工作区"
    elif mode == "login":
        heading, sub = "登录", "用你的账号继续。"
        action, submit = "/login", "登录"
    else:
        heading, sub = "邀请码注册", "用邀请码开通一个账号。"
        action, submit = "/register", "注册并登录"

    error_block = (
        f"""
      <div class="error" role="alert">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
             stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></svg>
        <span>{escape(message)}</span>
      </div>"""
        if message
        else ""
    )

    # The colophon is the version and nothing else: the panel used to carry two more
    # lines of storage claims, which read as a disclaimer rather than a front page.
    colophon = (
        f'\n    <p class="colophon">v{escape(str(version), quote=True)}</p>'
        if str(version or "").strip()
        else ""
    )

    return f"""<!doctype html>
<html lang="zh-CN"{html_class} data-theme="{data_theme}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<meta name="theme-color" content="#5757C3">
<meta name="application-name" content="{name}">
<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">
<link rel="icon" type="image/png" sizes="16x16" href="/static/favicon-16.png">
<link rel="icon" type="image/png" sizes="32x32" href="/static/favicon-32.png">
<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">
<title>登录 · {name}</title>
<script src="/static/theme-boot.js"></script>
<style>
{_tokens_block()}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px;
    background: var(--canvas); color: var(--ink);
    font: 15px/1.6 var(--font-sans); -webkit-font-smoothing: antialiased;
  }}
  .card {{
    display: grid; grid-template-columns: 340px minmax(0, 1fr);
    width: min(880px, 100%); min-height: min(560px, calc(100vh - 48px));
    border-radius: 14px; overflow: hidden; background: var(--surface);
    box-shadow: var(--shadow-card);
  }}
  .brand {{
    display: flex; flex-direction: column; align-items: center; text-align: center;
    gap: 16px; padding: 32px; background: var(--page);
  }}
  /* Title page, not a sidebar: the logo and the slogan share one centre axis.
     Left-aligning the slogan under a centred logo put them 90px apart (the logo's
     visible ink is only ~96px wide inside its 276px box), which read as broken.
     176px is the size where the mark reads as the page's subject rather than a
     stamp floating in the panel; the gap is 28px so the slogan is a second line of
     the same lockup, not a caption. */
  .brand .lockup {{ margin: auto 0; display: grid; justify-items: center; gap: 28px; }}
  .brand img {{ display: block; width: auto; height: 176px; object-fit: contain; }}
  .brand img.dark-logo {{ display: none; }}
  .dark .brand img.light-logo {{ display: none; }}
  .dark .brand img.dark-logo {{ display: block; }}
  .brand .slogan {{
    margin: 0; font-size: 20px; font-weight: 600; line-height: 1.5;
    color: var(--ink); text-wrap: balance;
  }}
  .brand .colophon {{
    margin: 0; padding-top: 16px; border-top: 1px solid var(--line-soft);
    align-self: stretch; font-size: 11px; color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }}
  .form-side {{ display: grid; align-content: center; padding: 40px; }}
  form {{ display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; width: 100%; max-width: 320px; }}
  form, input, .form-side {{ min-width: 0; }}
  .error, .help {{ overflow-wrap: anywhere; }}
  h1 {{ margin: 0 0 4px; font-size: 17px; font-weight: 600; line-height: 1.4; }}
  .sub {{ margin: 0 0 16px; font-size: 13px; color: var(--ink-2); }}
  .tabs {{ display: grid; grid-template-columns: 1fr 1fr; padding: 2px; margin-bottom: 12px;
           border-radius: 8px; background: var(--field); }}
  .tabs a {{ display: grid; place-items: center; height: 28px; border-radius: 6px;
             font-size: 13px; color: var(--ink-2); text-decoration: none; }}
  .tabs a:hover {{ color: var(--ink); }}
  .tabs a[aria-current="page"] {{ background: var(--surface); color: var(--ink);
                                  box-shadow: 0 0 0 1px var(--line); }}
  label {{ font-size: 13px; color: var(--ink-2); }}
  input {{ height: 32px; padding: 0 10px; border: 1px solid var(--line); border-radius: 8px;
           background: var(--field); color: var(--ink); font: 13px var(--font-sans); }}
  input::placeholder {{ color: var(--ink-3); }}
  input:focus-visible {{ outline: none; box-shadow: 0 0 0 2px var(--accent); }}
  input:disabled {{ opacity: .6; }}
  .help {{ margin: 0; font-size: 11px; color: var(--ink-3); }}
  .error {{ display: flex; gap: 8px; align-items: flex-start; margin-bottom: 12px;
            padding: 12px; border-radius: 10px; background: var(--red-tint);
            color: var(--red); font-size: 13px; }}
  .error svg {{ flex: none; margin-top: 1px; }}
  button.primary {{ height: 32px; margin-top: 8px; border: 0; border-radius: 8px;
                    background: var(--ink); color: var(--canvas);
                    font: 600 13px var(--font-sans); cursor: pointer; }}
  button.primary:hover {{ opacity: .92; }}
  button.primary:focus-visible {{ outline: none; box-shadow: 0 0 0 2px var(--accent); }}
  button.primary:disabled {{ opacity: .6; cursor: not-allowed; }}
  @media (max-width: 900px) {{
    .card {{ grid-template-columns: 1fr; min-height: 0; }}
    .brand {{ flex-direction: row; align-items: center; gap: 12px; padding: 16px 24px;
              text-align: left; }}
    /* The lockup becomes the brand row itself: logo and slogan side by side. */
    .brand .lockup {{ margin: 0; display: flex; align-items: center; gap: 12px; }}
    .brand img {{ height: 44px; }}
    /* The slogan stays in the brand row here: without it the band is a full-width
       strip holding one small logo. It drops out only on the 56px phone row. */
    .brand .slogan {{ margin: 0; font-size: 15px; font-weight: 500; color: var(--ink-2); }}
    .brand .colophon {{ display: none; }}
    /* Stacked layout: the form is the only thing left, so centre it instead of
       leaving a 320px column pinned to the left of a full-width white field. */
    .form-side {{ padding: 24px; justify-items: center; }}
  }}
  @media (max-width: 640px) {{
    body {{ padding: 0; }}
    /* Explicit rows: with only `min-height: 100vh` the two auto tracks split the
       leftover space, so the 56px brand row stretched to ~265px and left a white
       band under the logo. `auto 1fr` keeps the brand row at its content height. */
    .card {{ width: 100%; min-height: 100vh; border-radius: 0; grid-template-rows: auto 1fr; }}
    .brand {{ height: 56px; padding: 0 24px; }}
    .brand img {{ height: 40px; }}
    .brand .slogan {{ display: none; }}
    /* Phone: the form fills the width again; centring a 320px column here would
       leave uneven gutters on a 390px screen. */
    .form-side {{ align-content: start; padding: 24px; justify-items: stretch; }}
    .card {{ min-height: 100dvh; }}
    form {{ max-width: none; }}
  }}
  @media (max-width: 640px), (pointer: coarse) {{
    .tabs a, input, button.primary {{ height: 44px; }}
    .tabs a, button.primary {{ font-size: 14px; }}
    input {{ font-size: 16px; }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    * {{ transition: none !important; animation: none !important; }}
  }}
</style>
</head>
<body>
<main class="card">
  <section class="brand" aria-label="{name}">
    <div class="lockup">
      <img class="light-logo" src="/static/logo.svg" alt="{name}">
      <img class="dark-logo" src="/static/logo-dark.svg" alt="{name}">
      <p class="slogan">{escape(LOGIN_SLOGAN)}</p>
    </div>{colophon}
  </section>
  <section class="form-side">
    <form method="post" action="{action}">
      <h1>{heading}</h1>
      <p class="sub">{sub}</p>
      {_tabs(mode)}
      {error_block}
      {_fields(mode, locked)}
      <button class="primary" type="submit"{disabled}>{submit}</button>
    </form>
  </section>
</main>
</body>
</html>
"""


def login_theme_for(runtime) -> str:
    """The theme the server paints before theme-boot.js decides the author's choice."""

    try:
        theme = str(runtime.options.get("default_theme", "")).strip() or "light"
    except (AttributeError, TypeError):
        theme = "light"
    return "dark" if theme in {"dark", "storyide-dark"} else "light"
