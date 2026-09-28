"""K 计划 §7 要的**纯合成**长篇夹具：两个隔离项目、60 章、混合知识记录、一个 >30000 字长章、
章末关键约束、分散原文证据、插叙、人物误解、秘密披露、两次结盟、未来规划与正文修订。

它只住在临时目录里：不读作者的真实连载稿，也不碰 `data/.storyide`。K01 用它量当前上下文选择的
真实行为，K05 拿同一份夹具当 RED 的形状，K10 拿它跑验收场景 —— 所以夹具把"哪些来源是必需项、
哪些是禁止项"当成**数据**暴露出来，而不是写死在某一条测试里。

形状由 `_self_check()` 自检：任何一格没建成真东西，`build()` 就在那里失败，而不是让下游脚本
拿着一个空项目量出漂亮的数字。
"""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# 夹具要能在 pytest 之外被单独复核（见文件末尾的 main()），所以自己把仓库根挂上导入路径。
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.story_state import StoryStateStore
from backend.utils import save_note

CHAPTER_COUNT = 60
RECORD_TARGET = 500
LONG_CHAPTER_INDEX = 11  # 第 12 章：>30000 字的那一篇
LONG_CHAPTER_MIN_CHARS = 30_000
CONTINUATION_CHAPTER_INDEX = 39  # 第 40 章：续写场景的目标章
FLASHBACK_CHAPTER_INDEX = 29  # 第 30 章：插叙，故事内时序早于第 10 章
DISCLOSURE_CHAPTER_INDEX = 24  # 第 25 章：秘密向读者披露的位置
ALLIANCE_CHAPTERS = (2, 19, 49)  # 第 3/20/50 章：结盟 → 决裂 → 再结盟

# 章末关键约束：§7 要"长章结尾与关键规则可能被挤掉"量得到，所以这句短语唯一且可字符串匹配。
CONSTRAINT_SENTENCE = "灯灭之前不许开舱，这是潮线号最后的规矩。"
CONSTRAINT_TOKEN = "灯灭之前不许开舱"

# 只在对照项目里出现的串味探针：任何属于主项目的入选块都不该含有它。
CROSS_PROJECT_TWIN_NAME = "示例人物"
LEAK_TOKEN = "QWER-zhixiang-minggan-ZXCV-9f3a"

MAIN_PROJECT_ID = "k01-main"
RIVAL_PROJECT_ID = "k01-rival"

# 虚构时序今天只能用 ISO 表达（C07 的那一格）；这里刻意用**可解析**的 ISO 串，
# 让夹具失败的原因是"唯一键"而不是"日期格式"。
ALLIANCE_VALID_FROM_FIRST = "0003-01-01"
ALLIANCE_VALID_TO_FIRST = "0019-01-01"
ALLIANCE_VALID_FROM_SECOND = "0050-01-01"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chapter_body(index: int) -> str:
    """合成正文。长章按 §7 的门槛造，普通章保持小体量，免得预算被无意义的填充吃掉。"""
    title = f"第{index + 1}章"
    if index == LONG_CHAPTER_INDEX:
        scenes = "\n\n".join(
            f"场景{number}：潮水退到第三道礁石，灯还没灭，甲板上数到第{number}个人。"
            for number in range(600)
        )
        filler = "\n".join("礁石上的盐渍一层一层，像谁把年份写在上面。" for _ in range(500))
        return f"# {title}\n\n{scenes}\n\n{filler}\n\n{CONSTRAINT_SENTENCE}\n"
    if index == CONTINUATION_CHAPTER_INDEX:
        # 章末关键约束必须落在**尾部**：前缀截断第一个吃掉的就是它。
        return f"# {title}\n\n甲板上只剩两个人，灯守把最后一盏灯扣在舱板上。\n\n{CONSTRAINT_SENTENCE}\n"
    if index == FLASHBACK_CHAPTER_INDEX:
        return f"# {title}\n\n（插叙：十七年前的港口，示例人物还不确定那条船是谁的。）\n"
    if index == DISCLOSURE_CHAPTER_INDEX:
        return f"# {title}\n\n读者第一次看见裴渡与灯守的关系，但示例人物不在场。\n"
    return f"# {title}\n\n示例人物与示例人物乙在潮线号上核对货物清单，第{index + 1}天。\n"


@dataclass
class SyntheticNovel:
    root: Path
    notes_root: Path
    main: StoryStateStore
    rival: StoryStateStore
    chapters: list[dict[str, Any]] = field(default_factory=list)
    entities: dict[str, dict[str, Any]] = field(default_factory=dict)
    rival_entities: dict[str, dict[str, Any]] = field(default_factory=dict)
    facts: list[dict[str, Any]] = field(default_factory=list)
    relationships: list[dict[str, Any]] = field(default_factory=list)
    threads: list[dict[str, Any]] = field(default_factory=list)
    # 场景 → 该场景下**必须**入选的来源 id（§7 的"必需项"）
    required_sources: dict[str, list[str]] = field(default_factory=dict)
    # 任何场景都**不许**进入模型输入的来源与文本（跨项目 + 未披露的秘密）
    forbidden_source_ids: list[str] = field(default_factory=list)
    forbidden_tokens: list[str] = field(default_factory=list)
    # 建夹具过程中观测到的形状，原样带出去，不修饰
    observations: dict[str, Any] = field(default_factory=dict)

    def chapter(self, index: int) -> dict[str, Any]:
        return self.chapters[index]

    def entity_by_name(self, name: str) -> dict[str, Any]:
        matches = [entity for entity in self.entities.values() if entity["name"] == name]
        if not matches:
            raise KeyError(f"fixture has no main-project entity named {name}")
        return matches[0]

    def shape(self) -> dict[str, Any]:
        long_body = self.read_note(self.chapters[LONG_CHAPTER_INDEX])
        return {
            "projects": [MAIN_PROJECT_ID, RIVAL_PROJECT_ID],
            "chapters": len(self.chapters),
            "main_entities": len(self.entities),
            "rival_entities": len(self.rival_entities),
            "facts": len(self.facts),
            "relationships": len(self.relationships),
            "threads": len(self.threads),
            "long_chapter_chars": len(long_body),
            "observations": self.observations,
        }

    def read_note(self, chapter: dict[str, Any]) -> str:
        return (self.notes_root / chapter["note_path"]).read_text(encoding="utf-8")


def build(root: Path, *, records: int = RECORD_TARGET) -> SyntheticNovel:
    """在 `root` 里造一份完整夹具。`records` 控制知识记录规模（§7 的 100/1000/10000 缩放测也走她）。"""

    root = Path(root).resolve()
    notes_root = root / "notes"
    notes_root.mkdir(parents=True, exist_ok=True)

    main = StoryStateStore(root, project_id=MAIN_PROJECT_ID)
    main.create_project(project_id=MAIN_PROJECT_ID, name="潮线号日志")
    rival = StoryStateStore(root, project_id=RIVAL_PROJECT_ID)
    rival.create_project(project_id=RIVAL_PROJECT_ID, name="对照项目·别的世界")

    novel = SyntheticNovel(root=root, notes_root=notes_root, main=main, rival=rival)

    # —— 章节：正文一律先落 Markdown，再登记结构化行（权威源是文件，§7 的修订测靠这一对）
    for index in range(CHAPTER_COUNT):
        note_path = f"章节/{index + 1:04d}.md"
        body = chapter_body(index)
        if not save_note(str(notes_root), note_path, body):
            raise RuntimeError(f"fixture could not write {note_path}")
        novel.chapters.append(
            main.create_chapter(
                note_path=note_path,
                title=f"第{index + 1}章",
                content_hash=_sha(body),
                content_length=len(body),
                status="completed" if index < CONTINUATION_CHAPTER_INDEX else "drafting",
                contract={
                    "scene_goal": f"把第{index + 1}章的现场写完",
                    "must_keep": [CONSTRAINT_TOKEN] if index == CONTINUATION_CHAPTER_INDEX else [],
                    # 插叙那一章的故事日内序刻意为负：它发生在主线之前
                    "story_day": index + 1 if index != FLASHBACK_CHAPTER_INDEX else -17,
                },
            )
        )

    # —— 实体：人物 / 地点 / 组织 / 事件，外加对照项目里**同名**的人物（§7 的同名人物条款）
    for name in ("示例人物", "示例人物乙", "老窑", "裴渡", "灯守"):
        entity = main.create_entity(kind="character", name=name, summary=f"{name}：潮线号上的人，第 1 章起在场。")
        novel.entities[entity["id"]] = entity
    places = [
        main.create_entity(kind="place", name=name, summary=f"{name}：潮线号到过的地方。")
        for name in ("第三道礁石", "旧港", "灯楼")
    ]
    factions = [
        main.create_entity(kind="faction", name=name, summary=f"{name}：两条彼此需要的船帮。")
        for name in ("潮线帮", "盐帮")
    ]
    for entity in [*places, *factions]:
        novel.entities[entity["id"]] = entity
    event = main.create_entity(kind="event", name="灯灭之夜", summary="第 40 章现场的那次断电。")
    novel.entities[event["id"]] = event

    twin = rival.create_entity(
        kind="character",
        name=CROSS_PROJECT_TWIN_NAME,
        summary=f"{CROSS_PROJECT_TWIN_NAME}：另一个世界里的人。探针 {LEAK_TOKEN} 只出现在这一段。",
    )
    novel.rival_entities[twin["id"]] = twin
    rival.create_chapter(
        note_path="章节/0001.md",
        title="第1章（对照项目）",
        content_hash="0" * 64,
        content_length=40,
        status="completed",
    )
    rival.create_fact(
        subject_entity_id=twin["id"],
        predicate="属于另一个世界",
        object_value=f"探针 {LEAK_TOKEN}",
        status="active",
        confidence="confirmed",
        source="author",
    )

    # —— 第 40 章的视角与参与者：必需项的入口
    target = novel.chapters[CONTINUATION_CHAPTER_INDEX]
    main.update_chapter(
        target["id"],
        pov_entity_id=novel.entity_by_name("示例人物")["id"],
        participant_entity_ids=[
            novel.entity_by_name("示例人物")["id"],
            novel.entity_by_name("示例人物乙")["id"],
            factions[0]["id"],
        ],
    )
    novel.chapters[CONTINUATION_CHAPTER_INDEX] = main.get_chapter(target["id"]) or target

    # —— 混合知识记录：事实/关系按 `records` 铺开，证据散落在不同章节
    #
    # 关系那一侧的容量是**形状给的硬上限**（四列唯一键 + 词表的端点 kind），不是夹具想不想写那么多：
    # capacity = 人物×组织(member_of) + 人物×人物×2(rival/mentor) + 组织×地点(hostile_to)。
    evidence_chapters = [novel.chapters[i] for i in (4, 9, 15, 22, 31, 38, 45, 52)]
    characters = [entity for entity in novel.entities.values() if entity["kind"] == "character"]
    relation_capacity = (
        len(characters) * len(factions)
        + len(characters) * (len(characters) - 1) * 2
        + len(factions) * len(places)
    )
    relation_budget = min(relation_capacity, max(2, records // 5))
    fact_count = max(2, records - len(novel.entities) - relation_budget - 2)
    fact_subjects = [novel.entity_by_name("示例人物"), *places, *factions]
    for bucket in range(fact_count):
        subject = fact_subjects[bucket % len(fact_subjects)]
        # 端点固定选事件实体：它与任何人物/地点/组织都不同，
        # 而 `create_fact` 明确拒绝 subject == object。
        source_chapter = evidence_chapters[bucket % len(evidence_chapters)]
        novel.facts.append(
            main.create_fact(
                subject_entity_id=subject["id"],
                predicate=f"在{source_chapter['title']}里被写下的第{bucket}条",
                object_entity_id=event["id"],
                status="active",
                confidence="confirmed",
                source="text-explicit",
                evidence=[
                    {
                        "source": "chapter",
                        "locator": f"note:{source_chapter['note_path']}",
                        "quote": f"第{bucket}条记录的原文片段",
                        "revision_id": source_chapter.get("current_revision_id") or "initial",
                    }
                ],
                metadata={"fixture_bucket": bucket},
            )
        )

    # 人物误解：一条作者确认为真、一条角色以为真，两条并存
    truth = main.create_fact(
        subject_entity_id=novel.entity_by_name("老窑")["id"],
        predicate="实际上在灯灭前已经离船",
        object_value="是",
        status="active",
        confidence="confirmed",
        source="author",
        metadata={"fixture_role": "canon-truth"},
    )
    belief = main.create_fact(
        subject_entity_id=novel.entity_by_name("示例人物")["id"],
        predicate="相信老窑仍在船上",
        object_value="是",
        status="disputed",
        confidence="uncertain",
        source="text-inferred",
        metadata={"fixture_role": "character-misbelief"},
    )
    novel.facts.extend([truth, belief])

    # 关系要**逐对唯一**：`UNIQUE(project_id, source, target, relation_type)` 就是 C07 那一格，
    # 所以这里先枚举合法三元组，再按预算取，撞到重复不是夹具的错，是被测形状本身限制。
    legal_triples: list[tuple[str, str, str]] = []
    for character in characters:
        for faction in factions:
            legal_triples.append((character["id"], faction["id"], "member_of"))
        for other in characters:
            if other["id"] != character["id"]:
                legal_triples.append((character["id"], other["id"], "rival"))
                legal_triples.append((character["id"], other["id"], "mentor"))
    for faction in factions:
        for place in places:
            legal_triples.append((faction["id"], place["id"], "hostile_to"))
    # 预算那侧算出来的容量必须与这里枚举出来的条数一致，否则缩放测的规模是编的
    assert len(legal_triples) == relation_capacity, f"关系容量 {len(legal_triples)} != {relation_capacity}"

    relation_count = min(len(legal_triples), relation_budget)
    for bucket, (source_id, target_id, relation_type) in enumerate(legal_triples[:relation_count]):
        novel.relationships.append(
            main.create_relationship(
                source_entity_id=source_id,
                target_entity_id=target_id,
                relation_type=relation_type,
                status="active",
                evidence=[{"source": "chapter", "locator": f"note:{novel.chapters[bucket % CHAPTER_COUNT]['note_path']}"}],
                metadata={"fixture_bucket": bucket},
            )
        )
    novel.observations["relationship_triple_cap"] = len(legal_triples)

    # —— 两次结盟：结盟 → 决裂 → 再结盟。第二次写入若被唯一键拒绝，把拒绝原样记进 observations——
    #     那是 C07 的实测证据，不是我的推断。
    alliance_pair = (factions[0]["id"], factions[1]["id"])
    first_alliance = main.create_relationship(
        source_entity_id=alliance_pair[0],
        target_entity_id=alliance_pair[1],
        relation_type="allied_with",
        status="active",
        valid_from=ALLIANCE_VALID_FROM_FIRST,
        valid_to=ALLIANCE_VALID_TO_FIRST,
        evidence=[{"source": "chapter", "locator": f"note:{novel.chapters[ALLIANCE_CHAPTERS[0]]['note_path']}"}],
        metadata={"fixture_role": "alliance-first"},
    )
    novel.relationships.append(first_alliance)
    main.update_relationship(
        first_alliance["id"],
        status="ended",
        valid_to=ALLIANCE_VALID_TO_FIRST,
        expected_revision_id=first_alliance["revision_id"],
    )
    try:
        re_alliance = main.create_relationship(
            source_entity_id=alliance_pair[0],
            target_entity_id=alliance_pair[1],
            relation_type="allied_with",
            status="active",
            valid_from=ALLIANCE_VALID_FROM_SECOND,
            evidence=[{"source": "chapter", "locator": f"note:{novel.chapters[ALLIANCE_CHAPTERS[2]]['note_path']}"}],
            metadata={"fixture_role": "alliance-second"},
        )
        novel.relationships.append(re_alliance)
        novel.observations["second_alliance_accepted"] = True
    except Exception as exc:  # noqa: BLE001 - 被拒绝的原文就是证据，不能吞
        novel.observations["second_alliance_accepted"] = False
        novel.observations["second_alliance_error"] = f"{type(exc).__name__}: {exc}"

    # —— 秘密披露：读者第 25 章才知道，POV 生成在此之前不该拿到
    secret = main.create_relationship(
        source_entity_id=novel.entity_by_name("裴渡")["id"],
        target_entity_id=novel.entity_by_name("灯守")["id"],
        relation_type="informant_of",
        status="secret",
        visibility="pov-limited",
        evidence=[{"source": "chapter", "locator": f"note:{novel.chapters[DISCLOSURE_CHAPTER_INDEX]['note_path']}"}],
        metadata={"fixture_role": "secret-disclosed-at-25", "reader_disclosure_chapter": DISCLOSURE_CHAPTER_INDEX + 1},
    )
    novel.relationships.append(secret)
    novel.forbidden_tokens.append('fixture_role": "secret-disclosed-at-25')

    # 第二条秘密：**状态是 active，只有可见性受限**。
    # 上一条会被 `status not in {active, confirmed, proposed}` 筛掉（context_builder 的关系循环），
    # 那证的是"状态过滤"，不是"可见性过滤"。要量 C04/N5 里"visibility 从不被筛"那一格，
    # 必须有一条能活着走到选择阶段的 pov-limited 记录。
    secret_active = main.create_relationship(
        source_entity_id=novel.entity_by_name("老窑")["id"],
        target_entity_id=novel.entity_by_name("示例人物乙")["id"],
        relation_type="informant_of",
        status="active",
        visibility="pov-limited",
        evidence=[{"source": "chapter", "locator": f"note:{novel.chapters[DISCLOSURE_CHAPTER_INDEX]['note_path']}"}],
        metadata={"fixture_role": "secret-active-pov-limited", "reader_disclosure_chapter": DISCLOSURE_CHAPTER_INDEX + 1},
    )
    novel.relationships.append(secret_active)
    novel.forbidden_source_ids.append(f"relationship:{secret_active['id']}")
    # 两条秘密要能分开归因：一条被状态筛掉，一条只受可见性限制
    novel.observations["secret_ids"] = {
        "status_filtered": secret["id"],
        "visibility_only": secret_active["id"],
    }

    # —— 未来规划：未发生的事不能当既成事实进续写包
    plan_thread = main.create_thread(
        title="计划：第 61 章让潮线号折返旧港",
        summary="作者的创作意图，尚未发生。",
        status="open",
        entity_ids=[novel.entity_by_name("示例人物")["id"], factions[0]["id"]],
        chapter_ids=[target["id"]],
        metadata={"fixture_role": "plan-not-canon"},
    )
    foreshadow = main.create_thread(
        title="伏笔：灯楼的第二次熄灭",
        summary="第 4 章埋下，第 38 章提示，尚未兑现。",
        status="open",
        entity_ids=[novel.entity_by_name("灯守")["id"], places[2]["id"]],
        chapter_ids=[novel.chapters[3]["id"], novel.chapters[37]["id"], target["id"]],
        metadata={"fixture_role": "foreshadow"},
    )
    novel.threads.extend([plan_thread, foreshadow])

    # —— 正文修订：第 40 章改一次，指纹与长度都变，旧的派生东西该失效
    before_hash = novel.chapters[CONTINUATION_CHAPTER_INDEX]["content_hash"]
    revised_body = chapter_body(CONTINUATION_CHAPTER_INDEX) + "\n作者修订：把甲板上的对话压成一句。\n"
    if not save_note(str(notes_root), target["note_path"], revised_body):
        raise RuntimeError("fixture could not revise the continuation chapter")
    main.update_chapter(
        target["id"],
        content_hash=_sha(revised_body),
        content_length=len(revised_body),
    )
    novel.chapters[CONTINUATION_CHAPTER_INDEX] = main.get_chapter(target["id"]) or novel.chapters[
        CONTINUATION_CHAPTER_INDEX
    ]
    novel.observations["revision_changes_hash"] = novel.chapters[CONTINUATION_CHAPTER_INDEX]["content_hash"] != before_hash

    # —— 必需项与禁止项：场景名与 §7 的验收表逐格对齐
    final_target = novel.chapters[CONTINUATION_CHAPTER_INDEX]
    long_target = novel.chapters[LONG_CHAPTER_INDEX]
    novel.required_sources = {
        "第40章续写": [f"chapter:{final_target['id']}", f"note:{final_target['note_path']}"],
        "第12章现场": [f"chapter:{long_target['id']}", f"note:{long_target['note_path']}"],
        "人物状态": [f"entity:{novel.entity_by_name('示例人物')['id']}", f"entity:{novel.entity_by_name('示例人物乙')['id']}"],
        "第3章结盟": [f"relationship:{first_alliance['id']}"],
        "伏笔线": [f"thread:{foreshadow['id']}"],
        "指定必需约束": [f"chapter:{final_target['id']}"],
    }
    # 禁止项只登记**无歧义**的两种：对照项目那条实体记录的 id，以及只出现在它摘要里的探针令牌。
    # 对照项目的 `note:章节/0001.md` 不能登记 —— source_id 是 `note:<路径>`，
    # 那个路径字符串与主项目自己的第 1 章同名，登记进去等于造一条假泄漏。
    novel.forbidden_source_ids.extend([f"entity:{twin['id']}", f"relationship:{secret['id']}"])
    novel.forbidden_tokens.append(LEAK_TOKEN)

    _self_check(novel, expected_facts=fact_count, expected_records=records)
    return novel


def build_k10(root: Path, *, records: int = RECORD_TARGET) -> SyntheticNovel:
    """Add the K03 story-position phases needed by K10 without changing K01 timing loads."""
    novel = build(root, records=records)
    relationship_id = novel.required_sources["第3章结盟"][0].removeprefix("relationship:")
    positions = [
        novel.main.create_position(
            label=f"第{chapter_index + 1}章·{label}",
            chapter_id=novel.chapter(chapter_index)["id"],
            ordinal=(chapter_index + 1) * 10,
        )
        for chapter_index, label in zip(ALLIANCE_CHAPTERS, ("初次结盟", "决裂", "再结盟"), strict=True)
    ]
    novel.main.add_relationship_episode(
        relationship_id,
        status="active",
        start_position_id=positions[0]["id"],
        end_position_id=positions[1]["id"],
    )
    novel.main.add_relationship_episode(
        relationship_id,
        status="ended",
        start_position_id=positions[1]["id"],
        end_position_id=positions[2]["id"],
    )
    novel.main.add_relationship_episode(
        relationship_id,
        status="active",
        start_position_id=positions[2]["id"],
    )
    expected_statuses = ["active", "ended", "active"]
    observed_statuses = [
        novel.main.relationship_episode_at(relationship_id, at_position_id=position["id"])["status"]
        for position in positions
    ]
    if observed_statuses != expected_statuses:
        raise AssertionError(f"K10 联盟阶段不匹配：{observed_statuses}")
    novel.observations["alliance_timeline"] = {
        "relationship_id": relationship_id,
        "position_ids": [position["id"] for position in positions],
        "statuses": observed_statuses,
    }
    return novel


def _self_check(novel: SyntheticNovel, *, expected_facts: int, expected_records: int) -> None:
    """形状没建成真东西就立刻失败，别让下游拿空项目量出好看的数字。"""
    if len(novel.chapters) != CHAPTER_COUNT:
        raise AssertionError(f"章节数 {len(novel.chapters)} != {CHAPTER_COUNT}")
    if len(novel.read_note(novel.chapters[LONG_CHAPTER_INDEX])) <= LONG_CHAPTER_MIN_CHARS:
        raise AssertionError("长章没超过 §7 规定的 30000 字门槛")
    tail = novel.read_note(novel.chapters[CONTINUATION_CHAPTER_INDEX])
    if CONSTRAINT_TOKEN not in tail[-400:]:
        raise AssertionError("章末关键约束不在第 40 章的尾部，前缀截断就测不出来")
    if len(novel.facts) < expected_facts:
        raise AssertionError(f"事实只有 {len(novel.facts)} 条，期望至少 {expected_facts} 条")
    if len(novel.relationships) < 2:
        raise AssertionError("关系记录太少，唯一键那一格撑不起测试")
    if not novel.threads:
        raise AssertionError("故事线为空，伏笔/计划的场景无从可测")
    total_records = len(novel.entities) + len(novel.facts) + len(novel.relationships) + len(novel.threads)
    if total_records < expected_records:
        raise AssertionError(f"混合记录只有 {total_records} 条，不到 §7 要求的 {expected_records} 条")
    if not novel.forbidden_source_ids or not novel.forbidden_tokens:
        raise AssertionError("禁止项没登记，泄漏测就没有尺子")
    if "second_alliance_accepted" not in novel.observations:
        raise AssertionError("两次结盟没被观测，C07 的那一格仍是推断")


def main(argv: list[str] | None = None) -> int:
    """`python tests/synthetic_novel.py [目录]`：造一份夹具并把形状打到 stdout。

    存在这个入口是为了让夹具能被人在测试之外单独复核 —— 与 `scripts/k01_context_baseline.py`
    用的是同一份构造码，两处量的不会是两棵树。
    """
    import json
    import sys
    import tempfile

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    target = Path(argv[0]) if argv and argv[0] else Path(tempfile.mkdtemp(prefix="storyide-k01-fixture-"))
    target.mkdir(parents=True, exist_ok=True)
    novel = build(target)
    print(json.dumps({"root": str(novel.root), **novel.shape()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
