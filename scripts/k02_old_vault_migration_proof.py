"""K01 §6 / §11 剩的那格"真旧码产物"：0.3.0 那棵树亲自写的库，现树读得回来、续得上、也接得上新语义。

为什么再开一把量具而不是加一条单测：`tests/test_base_contract.py` 与 `tests/test_tool_scope_inventory.py`
里那两处"旧库"都是**我把现形状削出来的形状等价**（DROP 表 + DROP 列 + 删 marker），
它证明的是"缺表缺列的库能被带上来越不丢行"，不是"当年那份代码真写出来的库能被带上来"。
这一格要的是后者：旧树亲自 seed，现树亲自 open，比的是作者看得见的事实 —— 记录还在、提交还读得回来、
新的故事位置/认知/披露写得进去，而且**范围判定对旧库里的老记录逐条起作用、并且归因分得开**。

    # 旧树（0.3.0 那次重建的提交）当工作树挂在旁边：
    git worktree add --detach E:/tmp/storyide-030-tree 67269ee
    # 跑（默认就是这个路径；也可 --old-tree 指到别处）：
    .venv/Scripts/python.exe -X utf8 scripts/k02_old_vault_migration_proof.py

退出码：0 = 八条规则全过；1 = 有意料之外的差别；2 = 输入不可用
（旧树不存在、旧树与现树是同一棵、两棵树看的不是同一份库、seed 那一趟没跑起来）。
`data/.storyide/` 不在射程内：只读写它自己 mkdtemp 出来的工作目录（`--work` 可指定）。

`--out` 默认不落盘：这份报告重跑一次只要二十来秒，而 `docs/implementation/fixtures/` 那棵树有约定 ——
往那里丢一个文件，`tests/test_commit_fixture_integrity.py#test_the_transform_is_deterministic_from_the_originals`
就要它的清理版孪生（实测：丢了 k02 报告进去，那道守卫当场红）。要留仓外副本就把 `--out` 指到仓库外；
真要提交就先跑 `scripts/prepare_commit_fixtures.py` 再同步钉版表，别只丢原件。

R7/R8 的形状是反向抽查逼出来的：第一版 R7 只钉"一挡一放"，把披露那行删掉后**照样全绿** ——
挡住那条旧事实的其实是"没人被记成知道它"（旧树写不出认知行），不是披露。于是 R7 改成
A→E 每步只动一个变量，R8 单独量"旧库原样对视角读者的默认形状"，并钉住三种原因串互相分得开。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

# 中文输出在 GBK 语言区会当场崩（同 p10_legacy_vault_proof.py 的教训）：入口写死编码。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_OLD_TREE = Path(r"E:\tmp\storyide-030-tree")
SEED_CORPUS = {
    "entities": [("character", "沈砚"), ("character", "阿禾"), ("organization", "灯社")],
    "facts": [("holds", "沈砚握着旧账本"), ("fears", "阿禾怕灯座熄灭")],
    "relationships": [("informant_of",), ("rival",)],
    "threads": [("灯座之谜", "谁在提前动灯座"), ("账本线", "旧账本记着什么")],
    "chapters": [("章节/0001.md", "第1章 灯灭之夜"), ("章节/0002.md", "第2章 开舱")],
}

# 旧树里跑的那一趟：把语料写进库，并把"作者看得见的事实"抄成清单给现树比。
SEEDER = '''
"""0.3.0 那棵树亲自写库。只认旧 API；新形状（位置/认知/披露）一概不碰 —— 那是被量的对象。"""

import json
import sqlite3
import sys
from pathlib import Path

old_tree, vault = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(old_tree))

from backend.story_state import StoryStateStore  # noqa: E402
from backend.utils import save_note  # noqa: E402

CORPUS = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))

notes = vault / "notes"
notes.mkdir(parents=True, exist_ok=True)
store = StoryStateStore(vault, project_id="alpha")
manifest = {"project_id": "alpha", "db_path": str(store.db_path.resolve()),
            "entities": [], "facts": [], "relationships": [],
            "threads": [], "chapters": [], "commits": [], "meta": {}, "tables": []}

entity_ids = []
for kind, name in CORPUS["entities"]:
    row = store.create_entity(kind=kind, name=name)
    entity_ids.append(row["id"])
    manifest["entities"].append({"id": row["id"], "kind": row["kind"], "name": row["name"],
                                 "summary": row["summary"], "status": row["status"]})
for index, (predicate, value) in enumerate(CORPUS["facts"]):
    row = store.create_fact(subject_entity_id=entity_ids[index % len(entity_ids)],
                           predicate=predicate, object_value=value, status="active")
    manifest["facts"].append({"id": row["id"], "predicate": row["predicate"],
                              "object_value": row["object_value"], "status": row["status"]})
for index, (relation_type,) in enumerate(CORPUS["relationships"]):
    row = store.create_relationship(source_entity_id=entity_ids[0], target_entity_id=entity_ids[1],
                                   relation_type=relation_type, status="active")
    manifest["relationships"].append({"id": row["id"], "relation_type": row["relation_type"],
                                      "status": row["status"]})
for title, summary in CORPUS["threads"]:
    row = store.create_thread(title=title, summary=summary, status="open")
    manifest["threads"].append({"id": row["id"], "title": row["title"], "summary": row["summary"],
                                "status": row["status"]})
for index, (note_path, title) in enumerate(CORPUS["chapters"]):
    body = "# {title}\\n\\n旧树写下的正文第{number}段。\\n".format(title=title, number=index + 1)
    save_note(str(notes), note_path, body)
    row = store.create_chapter(note_path=note_path, title=title, status="drafting",
                              pov_entity_id=entity_ids[0])
    manifest["chapters"].append({"id": row["id"], "note_path": row["note_path"], "title": row["title"],
                                 "status": row["status"]})
commit = store.create_commit(message="旧树自己打的提交")
manifest["commits"].append({"id": commit["id"], "message": commit["message"]})

connection = sqlite3.connect(str(store.db_path))
try:
    manifest["tables"] = sorted(str(row[0]) for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"))
    manifest["meta"] = {str(row[0]): str(row[1]) for row in connection.execute("SELECT key, value FROM schema_meta")}
finally:
    connection.close()

Path(sys.argv[4]).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\\n",
                             encoding="utf-8", newline="")
print("seeded:", store.db_path, len(manifest["tables"]), "tables")
'''


def git_rev(tree: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(tree), "rev-parse", "HEAD"],
        capture_output=True, text=True, encoding="utf-8",
    )
    return (proc.stdout or "").strip()


def tables_of(db_path: Path) -> set[str]:
    connection = sqlite3.connect(db_path)
    try:
        return {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    finally:
        connection.close()


def meta_of(db_path: Path) -> dict[str, str]:
    connection = sqlite3.connect(db_path)
    try:
        return {str(row[0]): str(row[1]) for row in connection.execute("SELECT key, value FROM schema_meta")}
    finally:
        connection.close()


def check_old_then_new(work: Path, old_tree: Path,
                       rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """旧树 seed → 现树开库并逐条比；返回八条规则的实测结果。

    `rules` 可由调用方传入：量具在半路抛了时，已量到的那几格仍要落进报告（反向抽查里
    删掉一行 facts 就是这个情形 —— R2 明明红了，报告却一个字没写，等于没量到）。
    """

    vault = work / "vault"
    data_root = vault / "data"
    rules = {} if rules is None else rules
    manifest_path = work / "seed-manifest.json"
    corpus_path = work / "corpus.json"
    corpus_path.write_text(json.dumps(SEED_CORPUS, ensure_ascii=False), encoding="utf-8", newline="")
    seeder = work / "seed_old_tree.py"
    seeder.write_text(SEEDER, encoding="utf-8", newline="")

    seed = subprocess.run(
        [sys.executable, "-X", "utf-8", str(seeder), str(old_tree), str(data_root),
         str(corpus_path), str(manifest_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**dict(subprocess.os.environ), "PYTHONDONTWRITEBYTECODE": "1"},
    )
    if seed.returncode != 0 or not manifest_path.exists():
        print(
            "2 旧树那一趟没跑起来（这一格没量到，不是通过）：\n"
            + (seed.stdout or "") + (seed.stderr or "")
        )
        raise SystemExit(2)
    seeded = json.loads(manifest_path.read_text(encoding="utf-8"))
    db_path = data_root / ".storyide" / "story.sqlite3"
    # 现树开库**之前**先钉住"两棵树看的是同一份文件"：路径不一致时现树会静悄悄新建一个空库，
    # 于是"表没认出来""旧行丢了"全是空库的读数 —— 一把只在空集上跑的量具，比不量更坏。
    if not db_path.exists():
        print(f"2 旧树 seed 完，现树该开的那个库不存在：{db_path}（这一格没量到，不是通过）")
        raise SystemExit(2)
    if str(db_path.resolve()) != str(seeded.get("db_path") or ""):
        print(
            f"2 两棵树看的不是同一份库（旧树 {seeded.get('db_path')} ≠ 现树 {db_path}）—— 比较不成立"
        )
        raise SystemExit(2)

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from backend.story_state import StoryStateStore  # noqa: PLC0415

    store = StoryStateStore(data_root, project_id="alpha")
    now_tables = tables_of(db_path)
    now_meta = meta_of(db_path)

    missing = sorted(set(seeded["tables"]) - now_tables)
    rules["R1_旧表的形状被补齐"] = {
        "旧树几张表": len(seeded["tables"]),
        "现树几张表": len(now_tables),
        "旧表里没被认出来的": missing,
    }

    back = {
        "entities": [{"id": row["id"], "kind": row["kind"], "name": row["name"],
                      "summary": row["summary"], "status": row["status"]}
                     for row in store.list_entities()],
        "facts": [{"id": row["id"], "predicate": row["predicate"],
                   "object_value": row.get("object_value"), "status": row["status"]}
                  for row in store.list_facts()],
        "threads": [{"id": row["id"], "title": row["title"], "summary": row.get("summary"),
                     "status": row["status"]} for row in store.list_threads()],
        "chapters": [{"id": row["id"], "note_path": row["note_path"], "title": row["title"],
                      "status": row["status"]} for row in store.list_chapters()],
    }
    lost: dict[str, Any] = {}
    for key in ("entities", "facts", "threads", "chapters"):
        want = sorted(seeded[key], key=lambda item: item["id"])
        got = sorted((row for row in back[key] if row["id"] in {item["id"] for item in seeded[key]}),
                     key=lambda item: item["id"])
        diff = [item["id"] for item in want if item not in got]
        if diff or len(want) != len(got):
            lost[key] = {"少了或对不上": diff, "旧": len(want), "新": len(got)}
    rules["R2_旧行一条不丢且值不变"] = {"对不上的": lost or "无"}

    rel_ids = [row["id"] for row in store.list_relationships()]
    episodes = {
        str(row[1]): int(row[0])
        for row in sqlite3.connect(db_path).execute(
            "SELECT COUNT(*), relationship_id FROM relationship_episodes GROUP BY relationship_id"
        )
    }
    rules["R3_每条旧关系恰好一段无时点的阶段"] = {
        "旧关系": len(rel_ids),
        "各几段": sorted(episodes.get(item, 0) for item in rel_ids),
    }

    rules["R4_旧库升级到新 schema 代次"] = {
        "旧": seeded["meta"].get("schema_version"),
        "新": now_meta.get("schema_version"),
        "现树补上的标记行": sorted(set(now_meta) - set(seeded["meta"])),
    }

    commit_id = seeded["commits"][0]["id"]
    diff = store.diff_commit(commit_id)
    rules["R5_旧提交现在仍读得回来"] = {
        "提交在列表里": commit_id in {row["id"] for row in store.list_commits()},
        "差分集合数": len(diff),
        "有内容的那几族": sorted(key for key, block in diff.items()
                                if isinstance(block, dict) and any(block.get(kind) for kind in ("added", "removed", "changed"))),
    }

    # R8：旧库对视角读者的**默认形状**。必须排在 R6/R7 之前跑 —— 那两步会往库里挂认知与披露，
    # 挂完之后就没有"旧树原样"的记录可量了。旧树从来不写认知行，所以"缺认知即不可给"不是抽象规则，
    # 而是作者把 0.3.0 的库带上来后第一屏就会看到的事实。钉住它，将来真做回填时这条会红（那时该改判据并记一条新结果）。
    viewer = seeded["entities"][0]["id"]
    legacy_rows: list[tuple[str, str]] = [
        ("entity", row["id"]) for row in store.list_entities()
    ] + [
        ("fact", row["id"]) for row in store.list_facts()
    ] + [
        ("relationship", row["id"]) for row in store.list_relationships()
    ] + [
        ("thread", row["id"]) for row in store.list_threads()
    ] + [
        ("chapter", row["id"]) for row in store.list_chapters()
    ]
    type_of_record = {str(row[1]): row[0] for row in legacy_rows}
    untouched = store.filter_records_for_scope(legacy_rows, viewer_entity_id=viewer)
    rules["R8_旧库对视角读者的默认形状"] = {
        "送判条数": len(legacy_rows),
        "可给": len(untouched["allowed"]),
        "挡下": len(untouched["excluded"]),
        "挡下原因": sorted({str(row.get("reason") or "（空原因）") for row in untouched["excluded"]}),
        # 挡下之外还要"自己说这是覆盖缺口" —— 静默掏空与明说降级是两回事（作者 2026-09-25 的裁定）
        "挡下里报了覆盖缺口的": sum(1 for row in untouched["excluded"] if row.get("coverage_gap")),
        "各类型可给几条": {
            rtype: sum(1 for row in untouched["allowed"]
                       if type_of_record.get(str(row["record_id"])) == rtype)
            for rtype in sorted(type_of_record.values())
        },
        "各类型几条": {rtype: sum(1 for key, _ in legacy_rows if key == rtype)
                  for rtype in sorted(type_of_record.values())},
        "作者档可给": len(store.filter_records_for_scope(legacy_rows)["allowed"]),
    }

    early = store.create_position(label="第1幕（新代码补的）", ordinal=10)
    late = store.create_position(label="第9幕", ordinal=90)
    rules["R6_旧库续得上新形状"] = {
        "位置写读": [store.get_position(early["id"])["label"],
                  store.get_position(late["id"])["ordinal"]],
    }

    # R7 要的是"两条轴各自都能单独决定一次读数，而且原因串互相分得开"。
    # 上一版只钉了"一挡一放"，反向抽查（把披露那行删掉）照样全绿 —— 因为挡住那条的其实是"没人被记成知道它"。
    # 现在 A→E 每步只改一个变量，谁翻的哪一格写得很清楚。认知/披露两处写入也在这里发生，
    # 所以"新形状写得进旧库"这一格是由 B/C 两步亲自证的，不再单列一条只写位置的假规则。
    known_fact, disclosed_late = seeded["facts"][0]["id"], seeded["facts"][1]["id"]

    def judge(*ids: str, **kw: Any) -> dict[str, Any]:
        res = store.filter_records_for_scope(
            [("fact", item) for item in ids], viewer_entity_id=viewer, **kw)
        return {
            "可给": sorted(row["record_id"] for row in res["allowed"]),
            "原因": sorted({str(row.get("reason") or "（空原因）") for row in res["excluded"]}),
        }

    step_a = judge(known_fact, disclosed_late,
                   at_position_id=early["id"], reader_position_id=early["id"])
    for fact_id in (known_fact, disclosed_late):
        store.record_cognition(viewer, record_type="fact", record_id=fact_id,
                               stance="knows", content="只差披露这一条轴")
    step_b = judge(known_fact, disclosed_late,
                   at_position_id=early["id"], reader_position_id=early["id"])
    store.record_disclosure(record_type="fact", record_id=disclosed_late, position_id=late["id"])
    step_c = judge(known_fact, disclosed_late,
                   at_position_id=early["id"], reader_position_id=early["id"])
    step_d = judge(disclosed_late, at_position_id=late["id"], reader_position_id=late["id"])
    step_e = judge(disclosed_late)
    rules["R7_两条轴各自单独决定读数且原因分得开"] = {
        "A_两轴都空": step_a,
        "B_只挂认知就翻成可给": step_b,
        "C_再加一条晚披露又挡": step_c,
        "D_读到披露之后又放开": step_d,
        "E_不传阅读时点": step_e,
        "写进去的认知条数": len([row for row in store.list_cognitions(knower_entity_id=viewer)
                             if row["record_id"] in {known_fact, disclosed_late}]),
    }

    connection = sqlite3.connect(db_path)
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    return rules


def verdict(rules: dict[str, Any]) -> list[str]:
    """八条各自的通过条件（写在明处，免得"跑完了"被当成"过了"）。"""

    failed: list[str] = []
    r1 = rules["R1_旧表的形状被补齐"]
    if r1["旧表里没被认出来的"]:
        failed.append(f"R1 旧树建的表在现树里不见了：{r1['旧表里没被认出来的']}")
    if rules["R2_旧行一条不丢且值不变"]["对不上的"] != "无":
        failed.append(f"R2 旧行丢了或值变了：{rules['R2_旧行一条不丢且值不变']['对不上的']}")
    if rules["R3_每条旧关系恰好一段无时点的阶段"]["各几段"] != [1, 1]:
        failed.append(f"R3 episode 不是恰好一段：{rules['R3_每条旧关系恰好一段无时点的阶段']}")
    r4 = rules["R4_旧库升级到新 schema 代次"]
    if r4["旧"] != "1" or r4["新"] != "2":
        failed.append(f"R4 旧 schema v1 未升级为 v2：{r4}")
    if not rules["R5_旧提交现在仍读得回来"]["提交在列表里"]:
        failed.append("R5 旧提交读不回来")
    if rules["R6_旧库续得上新形状"]["位置写读"][0] == "":
        failed.append("R6 新形状的位置写不进去")
    r7 = rules["R7_两条轴各自单独决定读数且原因分得开"]
    if len(r7["A_两轴都空"]["可给"]) != 0:
        failed.append(f"R7-A 两条轴都空却放行了：{r7['A_两轴都空']}")
    if len(r7["B_只挂认知就翻成可给"]["可给"]) != 2:
        failed.append(f"R7-B 只挂认知没能把两条都放开（认知这条轴不单独起作用）：{r7['B_只挂认知就翻成可给']}")
    if len(r7["C_再加一条晚披露又挡"]["可给"]) != 1:
        failed.append(f"R7-C 加了晚披露之后没挡住那一条：{r7['C_再加一条晚披露又挡']}")
    reason_sets = [frozenset(r7[key]["原因"]) for key in
                   ("A_两轴都空", "C_再加一条晚披露又挡", "E_不传阅读时点")]
    if any(not item or "（空原因）" in item for item in reason_sets) or len(set(reason_sets)) != 3:
        failed.append(f"R7 三种原因串没互相分开（或压根没有原因），归因说不清：{dict(zip(('A', 'C', 'E'), reason_sets))}")
    if len(r7["D_读到披露之后又放开"]["可给"]) != 1:
        failed.append(f"R7-D 读到披露时点之后仍没放开：{r7['D_读到披露之后又放开']}")
    if r7["写进去的认知条数"] != 2:
        failed.append(f"R7 认知写进旧库没落住：{r7['写进去的认知条数']}")
    r8 = rules["R8_旧库对视角读者的默认形状"]
    if r8["挡下原因"] != ["no cognition recorded for this viewer"]:
        failed.append(f"R8 旧库默认挡下的原因不是唯一可归因的那一条：{r8}")
    if r8["作者档可给"] != r8["送判条数"]:
        failed.append(f"R8 作者档（无 viewer）没能读全旧库：{r8['作者档可给']}/{r8['送判条数']}")
    if r8["挡下里报了覆盖缺口的"] != r8["挡下"]:
        failed.append(f"R8 有被挡下的记录没自己报覆盖缺口（静默掏空）："
                      f"{r8['挡下里报了覆盖缺口的']}/{r8['挡下']}")
    empty = [rtype for rtype, count in r8["各类型几条"].items()
             if count and r8["各类型可给几条"].get(rtype, 0) == 0]
    full = [rtype for rtype, count in r8["各类型几条"].items()
            if count and r8["各类型可给几条"].get(rtype, 0) == count]
    failed.append(
        "" if {"fact", "relationship", "thread"} <= set(empty) and {"chapter", "entity"} <= set(full)
        else f"R8 旧库默认形状变了（缺认知默认挡这条语义被动过）：全挡的类型={empty} 全放的类型={full}"
    )
    return [line for line in failed if line]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-tree", type=Path, default=DEFAULT_OLD_TREE)
    parser.add_argument("--work", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    old_tree = args.old_tree.expanduser().resolve()
    current = Path(__file__).resolve().parents[1]
    if not (old_tree / "backend" / "story_state.py").exists():
        print(f"2 旧树不可用：{old_tree} 里没有 backend/story_state.py（先 `git worktree add --detach {old_tree} 67269ee`）")
        return 2
    old_rev, now_rev = git_rev(old_tree), git_rev(current)
    # 两侧都要取到提交号才算"两棵树"：现树那侧为空时旧版守卫照样放行，
    # 结果打印出"→ 现树 （空）"这种读数（反向抽查里抄一份到别处跑时暴露的）。
    if not old_rev or not now_rev or old_rev == now_rev:
        print(f"2 这量的是两棵树，可两侧提交号取不到或相同（旧 {old_rev or '取不到'} / 现 {now_rev or '取不到'}）—— 比较不成立")
        return 2

    work = args.work or Path(tempfile.mkdtemp(prefix="k02-oldvault-"))
    work.mkdir(parents=True, exist_ok=True)
    # 复用旧工作目录 = 往已经 seed 过的库里再 seed 一遍：实测第二趟在 `create_entity` 就抛
    # `entity already exists`，报出来像旧树的 API 有问题，其实是量具被喂了两遍。宁可拦住。
    stale = [str(path.relative_to(work)) for path in
             (work / "vault", work / "seed-manifest.json") if path.exists()]
    if stale:
        print(f"2 工作目录 {work} 里已经有上一趟的产物（{', '.join(stale)}）——"
              f"换一个 --work，或先把它清掉；这一趟不重跑 seed，比较不成立")
        return 2
    raw: dict[str, Any] = {}
    crashed: str | None = None
    try:
        check_old_then_new(work, old_tree, raw)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        # 量具抛了不等于"没量到"就完事：已量到的那几格要落进报告，退出码照样给 1。
        crashed = f"{type(exc).__name__}: {exc}"
    rules = {key: raw[key] for key in sorted(raw)}
    # 工作目录只记目录名：绝对机器路径一旦写进报告，报告被 `prepare_commit_fixtures.py` 清理时
    # 清不掉 Windows 的 `E:\tmp\…`（那套正则只认 HOME 与 POSIX 临时目录），机器路径就跟着进提交树了。
    rules["_conditions"] = {"旧树": old_rev, "现树": now_rev, "工作目录名": work.name}
    if crashed:
        rules["_conditions"]["量具抛了"] = crashed
    # R8 必须在 R6/R7 往库里挂认知与披露**之前**读，所以它是先写进字典、后排号的；
    # 报告里按 R1..R8 读，免得看的人以为 R8 是最后一条、把顺序当成执行顺序。
    failed = [] if crashed else verdict(rules)
    print(json.dumps(rules, ensure_ascii=False, indent=2))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rules, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8", newline="")
    if crashed:
        print(f"结果：不成立（量具在半路抛了，已量到的读数见上）：{crashed}")
        return 1
    if failed:
        print("结果：不成立")
        for line in failed:
            print("  -", line)
        return 1
    print(f"结果：八条规则全过（旧树 {old_rev[:7]} → 现树 {now_rev[:7]}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
