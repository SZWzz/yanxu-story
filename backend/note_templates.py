"""Template discovery and placeholder expansion for new notes."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .vault_paths import validate_path_security

logger = logging.getLogger("uvicorn.error")


# Matches custom strftime placeholders like {{date:%Y%m%d}} or {{time:%H%M%S}}.
# The three prefixes mirror the bare {{date}}, {{time}}, {{datetime}} placeholders;
# disallowing '{' and '}' inside the format keeps parsing unambiguous and
# guarantees we never swallow an adjacent placeholder.
_STRFTIME_PLACEHOLDER_RE = re.compile(r'\{\{(date|time|datetime):([^{}]+)\}\}')
_STRFTIME_DIRECTIVES = frozenset("aAbBcCdDeFfGgHhIklmMnprRStTuUVwWxXyYzZ")


def _valid_strftime_format(fmt: str) -> bool:
    """Reject unknown directives before libc can silently drop their percent sign."""

    index = 0
    while index < len(fmt):
        if fmt[index] != "%":
            index += 1
            continue
        index += 1
        if index >= len(fmt):
            return False
        if fmt[index] == "%":
            index += 1
            continue
        while index < len(fmt) and fmt[index] in "-_0^#:":
            index += 1
        if index < len(fmt) and fmt[index] in "EO":
            index += 1
        if index >= len(fmt) or fmt[index] not in _STRFTIME_DIRECTIVES:
            return False
        index += 1
    return True


def get_templates(notes_dir: str) -> List[Dict]:
    """
    Get all templates from the _templates folder.

    Args:
        notes_dir: Base notes directory

    Returns:
        List of template metadata (name, path, modified)
    """
    templates = []
    templates_path = Path(notes_dir) / "_templates"

    if not templates_path.exists():
        return templates

    # Security check: ensure _templates folder is within notes directory
    if not validate_path_security(notes_dir, templates_path):
        logger.warning("Security: Templates directory is outside notes directory: %s", templates_path)
        return templates

    try:
        for template_file in templates_path.glob("*.md"):
            try:
                if not validate_path_security(notes_dir, template_file):
                    logger.warning("Security: Skipping template outside notes directory: %s", template_file)
                    continue

                stat = template_file.stat()
                templates.append({
                    "name": template_file.stem,
                    "path": str(template_file.relative_to(notes_dir).as_posix()),
                    "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
                })
            except Exception as e:
                logger.error("Error reading template %s: %s", template_file, e)
                continue
    except Exception as e:
        logger.error("Error accessing templates directory: %s", e)

    return sorted(templates, key=lambda x: x['name'])


def get_template_content(notes_dir: str, template_name: str) -> Optional[str]:
    """
    Get the content of a specific template.

    Args:
        notes_dir: Base notes directory
        template_name: Name of the template (without .md extension)

    Returns:
        Template content or None if not found
    """
    template_path = Path(notes_dir) / "_templates" / f"{template_name}.md"

    if not template_path.exists():
        return None

    # Security check: ensure template is within notes directory
    if not validate_path_security(notes_dir, template_path):
        logger.warning("Security: Template path is outside notes directory: %s", template_path)
        return None

    try:
        with open(template_path, 'r', encoding='utf-8') as f:
            return f.read()
    except Exception as e:
        logger.error("Error reading template %s: %s", template_name, e)
        return None


def apply_template_placeholders(content: str, note_path: str) -> str:
    """
    Replace template placeholders with actual values.

    Built-in named placeholders (fixed default formats):
        {{date}}       - Current date (YYYY-MM-DD)
        {{time}}       - Current time (HH:MM:SS)
        {{datetime}}   - Current datetime (YYYY-MM-DD HH:MM:SS)
        {{timestamp}}  - Unix timestamp (seconds)
        {{year}}       - Current year (YYYY)
        {{month}}      - Current month (MM)
        {{day}}        - Current day (DD)
        {{title}}      - Note name without extension
        {{folder}}     - Parent folder name

    Custom date/time formats (strftime escape hatch):
        {{date:FMT}}, {{time:FMT}}, {{datetime:FMT}}

        Any of the three date/time placeholders above also accepts an
        optional ":FMT" suffix where FMT is a Python strftime() format
        string. Pick the prefix whose default format covers the same
        components you want to format. Examples:

            {{datetime:%Y%m%d%H%M%S}}  -> 20260506154200  (filename-safe stamp)
            {{date:%d/%m/%Y}}          -> 06/05/2026      (European date)
            {{date:%A}}                -> Wednesday       (full weekday name)
            {{time:%H%M%S}}            -> 154200          (compact time)
            {{date:%V}}                -> 19              (ISO week number)

        Invalid format strings are left in the output unchanged so a typo
        is visible rather than silently swallowed.

    Args:
        content: Template content with placeholders
        note_path: Path of the note being created

    Returns:
        Content with placeholders replaced
    """
    now = datetime.now()
    note = Path(note_path)

    def _strftime_sub(match: 're.Match[str]') -> str:
        fmt = match.group(2)
        if not _valid_strftime_format(fmt):
            return match.group(0)
        try:
            return now.strftime(fmt)
        except (ValueError, TypeError):
            return match.group(0)

    content = _STRFTIME_PLACEHOLDER_RE.sub(_strftime_sub, content)

    replacements = {
        '{{date}}': now.strftime('%Y-%m-%d'),
        '{{time}}': now.strftime('%H:%M:%S'),
        '{{datetime}}': now.strftime('%Y-%m-%d %H:%M:%S'),
        '{{timestamp}}': str(int(now.timestamp())),
        '{{year}}': now.strftime('%Y'),
        '{{month}}': now.strftime('%m'),
        '{{day}}': now.strftime('%d'),
        '{{title}}': note.stem,
        '{{folder}}': note.parent.name if str(note.parent) != '.' else 'Root',
    }

    result = content
    for placeholder, value in replacements.items():
        result = result.replace(placeholder, value)

    return result
