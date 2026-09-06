"""OpenAI 兼容接口适配器 (urllib, 零依赖)。

四种任务: plan / draft / audit / extract。
规则:
- 未配置 STORYOS_API_KEY 时为演示模式, 返回明确标记 demo 的模板结果。
- AI 返回 JSON 先经 schema 校验; 失败重试 1 次; 再失败返回 ok=False 和原始文本,
  由调用方降级展示, 绝不静默入库 (增强点 4)。
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

from . import settings

TASKS = ("plan", "draft", "audit", "extract", "summary")


def configure(root) -> None:
    """让当前本地服务使用指定项目的持久化设置。"""
    settings.configure(root)


def configured() -> bool:
    return bool(_config()["api_key"])


def _config() -> dict:
    return settings.load()


class LLMError(Exception):
    pass


def _chat(system: str, user: str, config: dict | None = None) -> str:
    cfg = config or _config()
    req = urllib.request.Request(
        cfg["base_url"] + "/chat/completions",
        data=json.dumps({
            "model": cfg["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.8,
        }).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise LLMError(f"模型调用失败: {e}")
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError):
        raise LLMError(f"模型返回格式异常: {str(data)[:200]}")


def test_connection(config: dict | None = None) -> dict:
    """用最小请求验证连接，不保存设置也不写入项目内容。"""
    cfg = config or _config()
    if not cfg.get("api_key"):
        raise LLMError("未配置 API Key")
    _chat("你是连接测试助手。只回复 OK。", "请回复 OK。", config=cfg)
    return {"ok": True, "message": "连接成功", "model": cfg["model"]}


def _extract_json(text: str):
    """从模型输出中截取第一段 JSON (对象或数组)。"""
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    if not m:
        raise ValueError("输出中没有 JSON")
    return json.loads(m.group(0))


def run_task(task: str, system: str, user: str, validate) -> dict:
    """调用模型并校验。validate(data) 抛 ValueError 表示不合法。

    返回 {"ok": bool, "data": ..., "raw": str, "demo": bool}
    """
    if task not in TASKS:
        raise LLMError(f"未知任务: {task}")
    if not configured():
        return {"ok": True, "data": _demo_result(task, user), "raw": "", "demo": True}

    raw = _chat(system, user)
    for attempt in range(2):
        try:
            data = _extract_json(raw)
            validate(data)
            return {"ok": True, "data": data, "raw": raw, "demo": False}
        except (ValueError, json.JSONDecodeError) as e:
            if attempt == 0:
                raw = _chat(system, user + "\n\n上次输出未通过校验, 请只返回合法 JSON。"
                            f"错误: {e}")
            else:
                return {"ok": False, "data": None, "raw": raw, "demo": False,
                        "error": str(e)}
    return {"ok": False, "data": None, "raw": raw, "demo": False}


# ---------- 演示模式模板 ----------

import random

_DEMO_AXES = [
    ("plot", "正面冲突", "{pov}不再绕弯, 直接就把「{obj}」摊开对质, 矛盾当场爆发。",
     ["节奏加快", "人物关系立刻改写"], ["后续张力下降", "需要新的悬念接棒"]),
    ("character", "暗中试探", "{pov}表面不动声色, 借一件小事旁敲侧击, 让对方自己露出破绽。",
     ["悬疑感提高", "信息差保留"], ["需要安排误会回收", "节奏变慢"]),
    ("pace", "延迟揭露", "本章只铺垫与「{obj}」相关的异常细节, 真相延后一章, 结尾留钩。",
     ["读者期待累积"], ["本章目标感变弱", "铺垫不能过量"]),
    ("setting", "场景施压", "把「{obj}」的推进放到一个有时间压力的场景里, 环境逼迫人物表态。",
     ["场景感增强", "对话更紧"], ["场景调度成本上升"]),
    ("reversal", "反转预期", "{pov}以为掌握了主动, 章末却发现对方早已看穿, 攻守互换。",
     ["惊喜感强", "为下一章蓄势"], ["反转需要前文伏笔支撑"]),
    ("emotion", "情感优先", "暂放「{obj}」的推理线, 先让人物情绪爆一次, 用私情带动剧情。",
     ["人物更立体", "共情点增加"], ["主线推进放缓"]),
]


def _demo_field(user: str, key: str, default: str) -> str:
    m = re.search(rf"^{key}[:：]\s*(.+)$", user or "", re.M)
    return m.group(1).strip() if m else default


def _demo_result(task: str, user: str = ""):
    if task == "plan":
        pov = _demo_field(user, "POV", "POV 角色")
        objective = _demo_field(user, "章节目标", "本章目标")
        obj_short = objective[:12] or "本章目标"
        picks = random.sample(_DEMO_AXES, 3)
        return [
            {"title": f"{label}", "variation_axis": axis,
             "plot": "【演示】" + tpl.format(pov=pov, obj=obj_short),
             "consequences": cons, "risks": risks}
            for axis, label, tpl, cons, risks in picks
        ]
    if task == "draft":
        return ("【演示模式草稿】此处为占位文本, 每次生成内容相同、不参考上下文。"
                "在设置页配置模型后, 将根据已选候选卡与正典快照生成真实场景草稿。")
    if task == "audit":
        return []
    if task == "extract":
        return {"facts": [], "relations": [], "threads": []}
    if task == "summary":
        return {"summary": "演示模式摘要：本章尚未配置模型。",
                "key_events": [], "open_threads": []}
    return None


# ---------- 校验器 ----------

def validate_cards(data):
    if not isinstance(data, list) or not data:
        raise ValueError("候选卡必须是非空数组")
    for c in data:
        if not isinstance(c.get("title"), str) or not isinstance(c.get("plot"), str):
            raise ValueError("候选卡缺少 title/plot")
        for k in ("consequences", "risks"):
            if k in c and not isinstance(c[k], list):
                raise ValueError(f"{k} 必须是数组")


def validate_audit(data):
    if not isinstance(data, list):
        raise ValueError("审查结果必须是数组")
    for f in data:
        for k in ("finding_type", "severity", "message"):
            if k not in f:
                raise ValueError(f"审查条目缺少 {k}")


def _validate_confidence(item: dict) -> None:
    confidence = item.get("confidence")
    if confidence is None:
        return
    if (isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 1):
        raise ValueError("confidence 必须是 0 到 1 之间的数字或 null")


def _require_strings(item: dict, keys: tuple[str, ...], label: str) -> None:
    for key in keys:
        if not isinstance(item.get(key), str) or not item[key].strip():
            raise ValueError(f"{label} 缺少有效的 {key}")


def validate_extract(data):
    """校验模型抽取的事实、关系和伏笔候选。"""
    if not isinstance(data, dict):
        raise ValueError("抽取结果必须是对象")
    for key in ("facts", "relations", "threads"):
        if not isinstance(data.get(key), list):
            raise ValueError(f"{key} 必须是数组")

    for fact in data["facts"]:
        if not isinstance(fact, dict):
            raise ValueError("事实候选必须是对象")
        _require_strings(fact, ("subject", "predicate", "object", "source_span"), "事实候选")
        _validate_confidence(fact)

    for relation in data["relations"]:
        if not isinstance(relation, dict):
            raise ValueError("关系候选必须是对象")
        _require_strings(relation, ("from", "to", "type", "source_span"), "关系候选")
        _validate_confidence(relation)

    for thread in data["threads"]:
        if not isinstance(thread, dict):
            raise ValueError("伏笔候选必须是对象")
        _require_strings(thread, ("name", "type", "source_span"), "伏笔候选")
        _validate_confidence(thread)


def validate_summary(data):
    """校验章节摘要结果。"""
    if not isinstance(data, dict):
        raise ValueError("摘要结果必须是对象")
    if not isinstance(data.get("summary"), str) or not data["summary"].strip():
        raise ValueError("摘要必须是非空文本")
    for key in ("key_events", "open_threads"):
        if not isinstance(data.get(key), list):
            raise ValueError(f"{key} 必须是数组")
        if not all(isinstance(item, str) and item.strip() for item in data[key]):
            raise ValueError(f"{key} 必须只包含非空文本")
