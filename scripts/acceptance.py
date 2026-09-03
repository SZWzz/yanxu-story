#!/usr/bin/env python3
"""手工验收场景 (计划 §10) 的自动化演练。

对运行中的服务执行完整写作闭环并逐项检查:
  图谱可见 / 点击来源 / 抽 3 卡 / 选卡写场景 / 审查发现两类错误 /
  标记作者有意 / 提交快照 / 修改后回滚 / 完整导出。

用法: python3 scripts/acceptance.py http://127.0.0.1:8766
"""
import json
import sys
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8766"
results = []


def call(method, path, body=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
        method=method)
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())


def check(name, ok, detail=""):
    results.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


# ---- 搭建 3 章测试项目 ----
call("POST", "/api/canon/entity", {"name": "林昭", "type": "character", "definition": "主角, 落魄画师"})
call("POST", "/api/canon/entity", {"name": "顾宁", "type": "character", "definition": "雨夜来客, 身份成谜"})
call("POST", "/api/canon/entity", {"name": "旧宅", "type": "location", "definition": "城南废弃宅院"})

ch1 = call("POST", "/api/chapter/new", {"title": "雨夜来客", "pov": "林昭"})
call("POST", "/api/chapter/save", {"id": ch1["id"], "title": "雨夜来客", "pov": "林昭",
     "status": "done", "body": "雨夜, 顾宁敲开了旧宅的门。她的左臂受了伤。"})
call("POST", "/api/canon/relation", {"from": "林昭", "to": "顾宁", "type": "收留",
     "valid_from": 1, "source_ref": "ch-001#p1"})
call("POST", "/api/canon/fact", {"subject": "顾宁", "predicate": "受伤部位", "object": "左臂",
     "valid_from": 1, "source_ref": "ch-001#p2", "status": "canon"})
call("POST", "/api/canon/fact", {"subject": "顾宁", "predicate": "真实身份", "object": "皇族",
     "valid_from": 1, "source_ref": "设定", "status": "canon",
     "known_by": ["顾宁"], "learned_at": 24})

ch2 = call("POST", "/api/chapter/new", {"title": "试探", "pov": "林昭"})
call("POST", "/api/chapter/save", {"id": ch2["id"], "title": "试探", "pov": "林昭",
     "status": "done", "body": "林昭借送药之名试探顾宁的来历。"})
call("POST", "/api/canon/relation", {"from": "林昭", "to": "顾宁", "type": "收留",
     "valid_from": 1, "valid_to": 1, "source_ref": "ch-001#p1"})
call("POST", "/api/canon/relation", {"from": "林昭", "to": "顾宁", "type": "怀疑",
     "valid_from": 2, "source_ref": "ch-002#p3"})
call("POST", "/api/canon/relation", {"from": "顾宁", "to": "旧宅", "type": "藏身",
     "valid_from": 2})

ch3 = call("POST", "/api/chapter/new", {"title": "月夜惊变", "pov": "林昭"})
# 故意写入: 伤势冲突 (右臂 vs 正典左臂) + 知识越界 (皇族)
call("POST", "/api/chapter/save", {"id": ch3["id"], "title": "月夜惊变", "pov": "林昭",
     "status": "draft", "body": "顾宁的右臂渗出鲜血。林昭心想, 她果然是皇族。"})

# ---- 验收项 ----
g = call("GET", "/api/graph?chapter=2")
check("图谱中能看到人物和关系",
      any(e["type"] == "怀疑" for e in g["edges"]) and len(g["nodes"]) >= 2)
check("图谱返回统计与关系变化",
      all(key in g for key in ("stats", "changes", "insights"))
      and any(e["type"] == "怀疑" for e in g["changes"]["added"]))
check("无来源关系进入图谱洞察",
      any(i["kind"] == "unreferenced_relation" for i in g["insights"]))

g1 = call("GET", "/api/graph?chapter=1")
check("失效关系按章节过滤 (第 1 章无「怀疑」)",
      not any(e["type"] == "怀疑" for e in g1["edges"]))

refs = [e["source_ref"] for e in g["edges"] if e["type"] == "怀疑"]
check("点击人物可查看引用章节 (source_ref)", refs == ["ch-002#p3"], str(refs))

hits = call("GET", "/api/search?q=%E6%97%A7%E5%AE%85")["hits"]
check("中文检索能找到正文与正典", len(hits) >= 1)

extraction = call("POST", "/api/graph/extract", {"chapter_id": ch3["id"]})
check("演示模式支持提取候选",
      extraction["ok"] and extraction["demo"]
      and set(extraction["proposals"]) == {"facts", "relations", "threads"})

cards = call("POST", "/api/cards", {"chapter_id": ch3["id"], "pov": "林昭",
             "objective": "发现顾宁隐瞒身份", "forbidden": ["林昭不能知道顾宁是皇族"], "count": 3})
check("能生成 3 张剧情卡", len(cards["cards"]) == 3,
      "演示模式" if cards["demo"] else "真实模型")

card = cards["cards"][1]
call("POST", "/api/cards/action", {"card_id": card["id"], "action": "accepted"})
draft = call("POST", "/api/draft", {"card_id": card["id"]})
check("选择一张卡后可以写场景 (草稿生成)", bool(draft["draft"]),
      "演示草稿" if draft["demo"] else "模型草稿")

canon_before = call("GET", "/api/facts")["facts"]
report = call("POST", "/api/audit", {"chapter_id": ch3["id"]})
types = {f["finding_type"] for f in report["findings"]}
check("审查发现知识越界", "knowledge_violation" in types)

call("POST", "/api/canon/fact", {"subject": "顾宁", "predicate": "受伤部位", "object": "右臂",
     "valid_from": 3, "source_ref": "ch-003#p1", "status": "canon"})
report2 = call("POST", "/api/audit", {"chapter_id": ch3["id"]})
types2 = {f["finding_type"] for f in report2["findings"]}
check("审查发现伤势冲突 (左臂 vs 右臂)", "fact_conflict" in types2)

leak = next(f for f in report2["findings"] if f["finding_type"] == "knowledge_violation")
call("POST", "/api/audit/dismiss", {"rule_key": leak["rule_key"], "scope": "intent",
     "chapter_id": ch3["id"]})
report3 = call("POST", "/api/audit", {"chapter_id": ch3["id"]})
check("标记作者有意后不再重复报警",
      not [f for f in report3["findings"] if f["finding_type"] == "knowledge_violation"])

check("选卡/审查不改变正典事实数", len(call("GET", "/api/facts")["facts"]) == 3)

m = call("POST", "/api/commit", {"chapter_id": ch3["id"]})
check("提交后生成快照 (含哈希与审查结果)",
      bool(m["file_hashes"]) and m["audit"]["findings"] is not None, m["id"])

call("POST", "/api/chapter/save", {"id": ch3["id"], "title": "月夜惊变", "pov": "林昭",
     "status": "draft", "body": "改坏了的版本。"})
call("POST", "/api/rollback", {"snapshot_id": m["id"]})
restored = call("GET", f"/api/chapter?id={ch3['id']}")
check("修改后可以回滚 (快照保留)",
      "皇族" in restored["body"] and len(call("GET", "/api/snapshots")["snapshots"]) == 1)

out = call("POST", "/api/export", {})
check("所有正文和设定可以导出", out["files"] >= 5, out["path"])

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} 项通过" +
      (f", 失败: {failed}" if failed else ", 验收通过 🎉"))
sys.exit(1 if failed else 0)
