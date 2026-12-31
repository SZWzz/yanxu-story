"""Local evidence for possible repetition across a manuscript boundary."""

import re
from difflib import SequenceMatcher


_HEADING = re.compile(r"^(?:#|第[零〇一二两三四五六七八九十百千万\d]+[章节卷回](?:\s|$))")
_SENTENCE = re.compile(r'[^。！？!?….]+(?:[。！？!?….]+[”’」』）》】"]*)?')


def _sentences(window: str):
    for line in window.splitlines():
        if _HEADING.match(line.strip()):
            continue
        for match in _SENTENCE.finditer(line):
            quote = match.group().strip()
            text = "".join(c for c in quote if c.isalnum()).casefold()
            if len(text) < 12:
                continue
            chars = set(re.findall(r"[\u3400-\u9fff]", text))
            if not chars and len(text) >= 20 and len(set(re.findall(r"[^\W\d_]+", quote.casefold()))) >= 4:
                chars = {c for c in text if c.isalpha()}
            if len(chars) >= 8:
                yield quote, text, chars


def has_comparable_sentence(text: str) -> bool:
    """Whether the supplied window has any prose suitable for comparison."""
    return any(_sentences(text))


def repeated_boundary(before: str, after: str) -> tuple[str, str] | None:
    """Prefer the closest wording, then longer evidence and proximity to the break."""
    best = (0.0, 0)
    pair = None
    opening = list(_sentences(after[:600]))
    for left, a, chars in reversed(list(_sentences(before[-600:]))):
        for right, b, other in opening:
            # Repeated punctuation, names and stock fragments are weak evidence.
            if len(chars & other) < 8:
                continue
            score = SequenceMatcher(None, a, b, autojunk=False).ratio()
            rank = score, min(len(a), len(b))
            if score >= 0.86 and rank > best:
                best = rank
                pair = left[:180], right[:180]
    return pair
