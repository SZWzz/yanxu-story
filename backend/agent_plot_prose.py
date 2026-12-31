"""Recognize an explicit model delivery wrapper without reformatting the chapter."""

from __future__ import annotations

import re
from typing import Any, Mapping


_DIVIDER = re.compile(r"^ {0,3}---[ \t]*\r?$", re.MULTILINE)
_INTRO = re.compile(r"(?:以下是|下面是|这是).{0,96}正文(?:草稿|候选|候稿).*")
_CHAPTER_TITLE = re.compile(r"^ {0,3}#{1,6}[ \t]+第[零〇一二两三四五六七八九十百千万0-9]+章")
_RESTART = re.compile(r"(?:^|[（(，,。；;：:\s])(?:整章重起|整章重写|重写整章|整章重来)")

# A gateway can finish a valid stream with only a decoder diagnostic in the
# text channel. Match the whole reply, never a phrase quoted inside prose.
_DECODE_ERROR = r"error decoding response body: expected value at line [0-9]+ column [0-9]+"
_STREAM_ERROR_REPLY = re.compile(
    r"(?:[^\r\n:：]{0,64}\ufffd[^\r\n:：]{0,64}[:：]\s*)?"
    r"stream error: stream disconnected before completion:\s*"
    rf"{_DECODE_ERROR}(?:;\s*{_DECODE_ERROR})*",
    re.IGNORECASE,
)


def is_stream_error_reply(text: str) -> bool:
    return bool(_STREAM_ERROR_REPLY.fullmatch(text.strip()))


def extract_plot_prose(text: str) -> tuple[str, bool]:
    """Return prose and evidence of a full rewrite. Neither grants write permission."""
    dividers = list(_DIVIDER.finditer(text))
    if len(dividers) < 2:
        return text, False
    opening, closing = dividers[0], dividers[-1]
    intro = text[:opening.start()].strip()
    notes = text[closing.end():].lstrip()
    # Require both a one-paragraph delivery preface and a dedicated footer.
    # A scene break, a chapter heading or an in-story list alone is not evidence.
    if not _INTRO.fullmatch(intro) or not re.match(
        r"(?:#{1,6}[ \t]+)?(?:\*\*)?交付说明[：:]?(?:\*\*)?[ \t]*(?:\r?\n|$)", notes.replace(r"\*", "*")
    ):
        return text, False
    body = text[opening.end():closing.start()].strip("\r\n")
    return body, bool(_CHAPTER_TITLE.match(body) and _RESTART.search(intro))


def plot_artifact_prose(artifact: Mapping[str, Any]) -> tuple[str, bool]:
    """Old first versions may contain the entire reply. Never trim an author's edit."""
    text = artifact["content"]
    manifest = artifact.get("source_manifest") or {}
    if not manifest.get("plot_confirmation_id"):
        return text, False
    full = manifest.get("plot_full_chapter") is True
    raw_first_version = artifact["artifact_version"] == 1 and not manifest.get("plot_prose_extracted")
    if raw_first_version or manifest.get("plot_wrapped_sha256") == artifact["content_sha256"]:
        body, restart = extract_plot_prose(text)
        return body, full or restart
    return text, full
