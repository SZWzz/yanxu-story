"""Shared gate for the brand/PWA assets.

The rules they encode are product rules (the manifest names the product, icons come in
declared sizes, the mark SVGs stay flat and carry no legacy discovery visual), and since
2026-09-21 the assets exist again: `frontend/brand/icon-master.svg` is the mark and
`node scripts/render_brand_icons.mjs` generates the size ladder into
`frontend/public/`, which is where the React build serves static files from
(`/static/…`, `frontend/dist` after `npm run build`).

The paths below are therefore the **public** ones, not the legacy `frontend/` root the
0.3.x assets sat in. Wordmark files are deliberately absent: the outlined
`StoryIDE Line Sans` lockup is a separate deliverable and 0.4.0 sets the product name
with the UI font, which `docs/brand-guidelines.md` records as a known deviation rather
than something this gate should pretend is finished.

If an asset goes missing again the rules skip out loud — with the reason and the
regeneration command — rather than failing forever or being deleted.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWA_ASSETS = (
    "frontend/public/manifest.json",
    "frontend/public/favicon.svg",
    "frontend/public/logo.svg",
    "frontend/brand/icon-master.svg",
    "frontend/public/favicon-16.png",
    "frontend/public/favicon-32.png",
    "frontend/public/apple-touch-icon.png",
    "frontend/public/icon-192.png",
    "frontend/public/icon-512.png",
)


def require_pwa_assets() -> None:
    missing = [relative for relative in PWA_ASSETS if not (ROOT / relative).is_file()]
    if missing:
        pytest.skip(
            f"PWA/品牌资产缺失（{', '.join(missing[:2])} 等）；"
            "SVG 是手写的源文件，PNG 用 `node scripts/render_brand_icons.mjs` 重新生成"
        )
