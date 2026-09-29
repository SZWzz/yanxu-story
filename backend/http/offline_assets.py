"""Shared checks for the local browser libraries used by exports and share pages."""

from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException

VENDORED_EXPORT_ASSETS = (
    "vendor/marked/marked.min.js",
    "vendor/dompurify/purify.min.js",
    "vendor/highlight.js/highlight.min.js",
    "vendor/highlight.js/styles/github.min.css",
    "vendor/highlight.js/styles/github-dark.min.css",
    "vendor/mathjax/tex-mml-chtml.js",
    "vendor/mermaid/mermaid.esm.min.mjs",
)


def vendored_assets_ready(static_root: str | Path) -> bool:
    root = Path(static_root)
    return all((root / relative).is_file() for relative in VENDORED_EXPORT_ASSETS)


def vendor_assets_unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "vendor_assets_missing",
            "message": "离线渲染库没有安装，公开分享页与打印预览会渲染不出正文。",
            "fix": "python scripts/vendor_assets.py && npm --prefix frontend run build",
        },
    )
