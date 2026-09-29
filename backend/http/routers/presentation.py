"""Theme and locale HTTP routes."""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from ...themes import get_available_themes, get_theme_css
from ..dependencies import require_auth

api_router = APIRouter(dependencies=[Depends(require_auth)])
public_router = APIRouter(prefix="/api")


@api_router.get("/themes", tags=["Themes"])
async def list_themes(request: Request):
    """Get all available themes."""

    themes = get_available_themes(str(request.app.state.themes_dir))
    return {"themes": themes}


@public_router.get("/themes/{theme_id}", tags=["Themes"])
async def get_theme(theme_id: str, request: Request):
    """Get CSS for a specific theme."""

    css = get_theme_css(str(request.app.state.themes_dir), theme_id)
    if not css:
        raise HTTPException(status_code=404, detail="Theme not found")
    return {"css": css, "theme_id": theme_id}


def _locale_leaf_keys(value, prefix=""):
    if not isinstance(value, dict):
        return {prefix}
    keys = set()
    for key, child in value.items():
        child_prefix = f"{prefix}.{key}" if prefix else key
        if isinstance(child, dict):
            keys.update(_locale_leaf_keys(child, child_prefix))
        else:
            keys.add(child_prefix)
    return keys


def _storyide_locale_missing_keys(data, baseline):
    missing = set()
    for section in ("settings", "story"):
        required = _locale_leaf_keys(baseline.get(section, {}), section)
        available = _locale_leaf_keys(data.get(section, {}), section)
        missing.update(required - available)
    return missing


@public_router.get("/locales", tags=["Locales"])
async def get_available_locales(request: Request):
    """Get available locales and report StoryIDE fallback coverage."""

    locales_dir = request.app.state.locales_dir
    locales = []
    baseline = {}
    baseline_path = locales_dir / "en-US.json"
    try:
        with baseline_path.open("r", encoding="utf-8") as stream:
            baseline = json.load(stream)
    except (json.JSONDecodeError, OSError):
        baseline = {}

    if locales_dir.exists():
        for locale_file in sorted(locales_dir.glob("*.json")):
            try:
                with locale_file.open("r", encoding="utf-8") as stream:
                    data = json.load(stream)
                meta = data.get("_meta", {})
                missing = _storyide_locale_missing_keys(data, baseline)
                locales.append(
                    {
                        "code": meta.get("code", locale_file.stem),
                        "name": meta.get("name", locale_file.stem),
                        "flag": meta.get("flag", "🌐"),
                        "storyide_ready": not missing,
                        "storyide_fallback": bool(missing),
                    }
                )
            except (json.JSONDecodeError, OSError):
                continue

    return {"locales": locales}


@public_router.get("/locales/{locale_code}", tags=["Locales"])
async def get_locale(locale_code: str, request: Request):
    """Get translations for a locale after validating its path component."""

    if not re.match(r"^[a-zA-Z0-9_-]+$", locale_code):
        raise HTTPException(status_code=400, detail="Invalid locale code")

    locales_dir = request.app.state.locales_dir
    locale_file = locales_dir / f"{locale_code}.json"
    if not locale_file.resolve().is_relative_to(locales_dir.resolve()):
        raise HTTPException(status_code=400, detail="Invalid locale code")
    if not locale_file.exists():
        raise HTTPException(status_code=404, detail="Locale not found")

    try:
        with locale_file.open("r", encoding="utf-8") as stream:
            return json.load(stream)
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load locale: {exc}") from exc
