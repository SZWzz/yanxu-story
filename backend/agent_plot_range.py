"""Resolve explicit multi-chapter writing requests without scheduling any prose."""

from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath

from .agent_author_constraints import unquoted_author_text
from .agent_store import AgentConflict
from .document_store import trashed_document_paths
from .story_canonical import canonical_hash
from .story_plot import PlotError, PlotService
from .story_plot_batch import PlotBatchService
from .story_state import StoryStateStore

_NUMBER = r"(?:[0-9]{1,8}|[零〇一二两三四五六七八九十百千万]{1,12})"
_LABEL = re.compile(rf"第({_NUMBER})章")
_RANGE = re.compile(rf"第?({_NUMBER})章?(?:开始)?(?:连续写|连写|续写|写)?(?:到|至|[-~–—])第?({_NUMBER})章")
_ACTION = re.compile(r"(?:连写|连续写|续写|写|起草|创作|生成|撰写)(?:正文)?(?:从)?$")
_EXCLUDE = re.compile(
    r"怎么|如何|能否|是否|多少字|这句话|只(?:讨论|分析|检查|查看)|(?:之前|刚才|曾经)让你"
    r"|(?:不要|不用|不必|暂不|禁止|别|取消)(?:再|继续)?(?:连写|连续写|续写|写|从|起草|生成)"
    r"|章的?(?:蓝图|梗概|细纲|章纲|大纲|摘要|标题|开头|结尾|提纲|剧情图)"
)
_CHOOSE = "无法唯一确定连续的目标章节。请在连写队列中手动选择章节和顺序。"


def _number(value: str) -> int:
    # Match the manuscript tree's handling of Arabic, Chinese and zero-padded chapter numbers.
    return StoryStateStore._note_path_key(f"第{value}章")[1]


def _bounds(prompt: str) -> tuple[int, int] | None:
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", unquoted_author_text(prompt)))
    text = re.sub(r'“[^“”]*”|‘[^‘’]*’|「[^「」]*」|"[^"]*"|`[^`]*`', "", text)
    if _EXCLUDE.search(text):
        return None
    match = _RANGE.search(text)
    if match is None:
        if re.search(rf"(?:连写|连续写)(?:第?{_NUMBER}|几|多|后面几)章", text):
            raise AgentConflict(_CHOOSE)
        return None
    before = text[: match.start()]
    after = text[match.end() :]
    if re.search(r"(?:评价|分析|讨论|解释|转述|翻译|比较|看看)[^,。!?]{0,16}$", before):
        return None
    if not (_ACTION.search(before) or (before.endswith("从") and "写" in match[0])):
        return None
    low, high = map(_number, match.groups())
    if not 1 <= high - low <= 31 or _RANGE.search(after) or re.match(rf"[,、和与及再]+第?{_NUMBER}章", after):
        raise AgentConflict(_CHOOSE)
    return low, high


def _chapter_number(chapter: dict) -> int | None:
    stem = PurePosixPath(chapter["note_path"]).stem
    for text in (chapter["title"], stem):
        label = _LABEL.search(re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)))
        if label:
            return _number(label[1])
    # Some manuscripts have descriptive titles and numbered files, e.g. 0003.md.
    index = re.match(r"^([0-9]{1,8})(?:$|[ ._-])", stem)
    return int(index[1]) if index else None


def resolve_range(host, project_id, session_id, chapter_id, prompt, context) -> str | None:
    """Freeze real chapter IDs in manuscript order. A preview or rejected turn creates no batch."""
    if (
        context.get("workflow") not in (None, "", "continue_chapter")
        or context.get("plot_ref") is not None
        or context.get("_plot_phase") in ("draft", "rewrite", "edit")
        or (context.get("target_selection") or {}).get("kind") == "document"
    ):
        return None
    from .agent_plot_flow import workflow_offer
    if workflow_offer(prompt, context):
        return None
    bounds = _bounds(prompt)
    if bounds is None:
        return None
    if context.get("write_policy") in ("no_write", "no_candidate"):
        raise AgentConflict("当前任务不允许创建连写队列。")
    low, high = bounds
    store = host.store_provider(project_id)
    if store.project_id != project_id or not session_id:
        raise AgentConflict(_CHOOSE)
    trash = trashed_document_paths(store)
    sequence = [c for c in store.chapter_sequence() if c["status"] != "archived" and c["note_path"] not in trash]
    found = {}
    for position, chapter in enumerate(sequence):
        number = _chapter_number(chapter)
        if number is None or not low <= number <= high:
            continue
        if number in found:
            raise AgentConflict(_CHOOSE)
        found[number] = position
    if low not in found or any(found.get(n) != found[low] + n - low for n in range(low, high + 1)):
        raise AgentConflict(_CHOOSE)
    ids = [sequence[found[n]]["id"] for n in range(low, high + 1)]
    if chapter_id and chapter_id != ids[0]:
        raise AgentConflict("当前目标与连写起始章不一致。请在连写队列中明确选择起始章。")
    context["_plot_range"] = ids
    return ids[0]


def begin_range(host, project_id, session_id, turn_id, context):
    """Use the admitted turn, independent of attempt ID, as the one creation identity."""
    ids = context.get("_plot_range")
    if not ids:
        return None
    store = host.store_provider(project_id)
    if (
        store.project_id != project_id
        or not turn_id
        or context.get("_plot_phase") not in (None, "plan")
        or context.get("chapter_id") not in (None, "", ids[0])
    ):
        raise AgentConflict(_CHOOSE)
    batches = PlotBatchService(PlotService(store, host.notes_root_provider(project_id)))
    try:
        batch = batches.create(
            session_id=session_id,
            chapter_ids=ids,
            mode="step",
            operation_id="plot-range-" + canonical_hash([project_id, session_id, turn_id]),
        )
    except PlotError as exc:
        raise AgentConflict(f"请检查连写队列。{exc.message}") from exc
    if batch["status"] != "active" or batch["current_chapter_id"] != ids[0]:
        raise AgentConflict("原连写队列已暂停、结束或进入下一章，请查看当前进度。")
    return batch
