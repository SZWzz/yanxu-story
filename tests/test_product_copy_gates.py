"""仍然有效的产品文案门禁 —— 从旧 UI 测试里挑出来的那半边，按实测形状重写。

`tests/test_story_ui.py` 整体断言的是被删掉的 Alpine 模板（`frontend/index.html` 里的
id、`app.js` 里的函数名），已随旧前端归档；但与实现无关的规则留在这里：章节状态标签
必须在**真正有文案的两套语言包**里、中文要覆盖本版交付的故事面、其余语言包的"空"必须
是**明说的空**而不是半吊子。差集的精确形状是实测出来的，不是猜的：
zh-CN 757 键 / en-US 751 键 / 其余 10 套**没有 `story` 段**。

其余处置见 `docs/archive/legacy-frontend-2026-09/README.md`。
"""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LOCALE_PATHS = sorted((ROOT / "locales").glob("*.json"))
LOCALIZED = ("zh-CN.json", "en-US.json")
CHAPTER_STATUS_KEYS = {
    "chapter_status",
    "chapter_status_planned",
    "chapter_status_drafting",
    "chapter_status_review",
    "chapter_status_completed",
    "chapter_status_archived",
}
# 实测：en-US 相对 zh-CN 唯一缺的就是这 6 个章节域键（本版只交付中文，见 coverage §2.3）
KNOWN_CHAPTER_ONLY_KEYS = {
    "chapter_bound",
    "chapter_path_required",
    "chapter_revision_conflict",
    "chapters_count",
    "error_bind_chapter",
    "error_sync_chapter",
}


def _story(locale_name: str) -> dict[str, str]:
    return json.loads((ROOT / "locales" / locale_name).read_text(encoding="utf-8"))["story"]


def test_chapter_status_labels_exist_in_both_real_dictionaries():
    """章节状态是产品词汇，换前端不能把某一语言包的标签弄丢。"""

    assert [path.name for path in LOCALE_PATHS] and len(LOCALE_PATHS) == 12, "内置语言包应是 12 套"

    for name in LOCALIZED:
        story = _story(name)
        missing = sorted(key for key in CHAPTER_STATUS_KEYS if not str(story.get(key, "")).strip())
        assert not missing, f"{name} 缺章节状态标签：{missing}"


def test_public_story_copy_describes_actions_in_author_terms():
    for name in LOCALIZED:
        locale = json.loads((ROOT / "locales" / name).read_text(encoding="utf-8"))
        for section in ("settings", "story"):
            for key, value in locale[section].items():
                for term in ("Story Commit", "ContextBuilder", "Agentic RAG", "allowlist", "正典", "幂等键"):
                    assert term not in value, f"{name} {section}.{key}: {term}"


def test_simplified_chinese_covers_the_story_surfaces_this_build_ships():
    """旧用例还断言 `app.js` 里的 fallbackTranslations 与模板插值，那半边随实现归档。

    被删掉的两个键（`task_dock`、`loading_graph`）**不在这里补**：它们属于作者裁定
    「本版未承接」的任务坞与图谱面（coverage §2.3/§6.2）—— 留着断言会把"没做"伪装成
    "做过"。
    """

    story = _story("zh-CN.json")
    required = {
        "title",
        "settings_count",
        "relationships_count",
        "author_control_desc",
        "run_story_checks",
        "keep_candidate",
    }

    missing = sorted(key for key in required if not str(story.get(key, "")).strip())
    assert not missing, f"zh-CN 缺故事面文案：{missing}"


def test_the_english_gap_is_exactly_the_six_chapter_keys():
    """旧实测说"en-US 缺 6 键"，这里把差集钉成具体名单，多一个就响。"""

    zh, en = _story("zh-CN.json"), _story("en-US.json")

    assert set(en) - set(zh) == set(), "en-US 出现了 zh-CN 没有的键：新面必须先有中文"
    assert set(zh) - set(en) == KNOWN_CHAPTER_ONLY_KEYS, (
        f"中英差集变了：现在多出 {sorted((set(zh) - set(en)) - KNOWN_CHAPTER_ONLY_KEYS)}，"
        f"已补齐 {sorted(KNOWN_CHAPTER_ONLY_KEYS - (set(zh) - set(en)))}"
    )


def test_the_other_ten_dictionaries_are_declared_placeholders():
    """其余 10 套不带 `story` 段（实测）；半翻译比不翻更糟。"""

    partially_translated: dict[str, int] = {}
    for path in LOCALE_PATHS:
        if path.name in LOCALIZED:
            continue
        story = json.loads(path.read_text(encoding="utf-8")).get("story", {})
        if story:  # 缺段=未承接，填了一半=需要重新裁定口径

            partially_translated[path.name] = len(story)

    assert not partially_translated, (
        "有语言包被填了一部分故事面文案，i18n 口径（本版只交付中文）需要重新裁定："
        f"{partially_translated}"
    )
