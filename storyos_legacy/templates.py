"""轻量故事模板。

模板只描述引导重点和字段提示，不保存任何模型生成内容；这样模板可以帮助作者开始，
但不会把 StoryOS 变成一套强制的写作方法。
"""
from __future__ import annotations

from copy import deepcopy


_TEMPLATES = (
    {
        "id": "light-novel",
        "name": "轻量长篇",
        "label": "推荐",
        "description": "用最少设定搭出一条可写的主线，适合第一次验证完整写作闭环。",
        "focus": ("故事种子", "核心人物", "首章契约"),
    },
    {
        "id": "character-driven",
        "name": "人物驱动",
        "label": "人物",
        "description": "先确定人物欲望、缺口和关系张力，再让情节从人物选择中长出来。",
        "focus": ("人物动机", "关系张力", "人物弧"),
    },
    {
        "id": "mystery",
        "name": "悬疑 / 推理",
        "label": "线索",
        "description": "围绕秘密、线索、知情边界和首个疑问建立故事骨架。",
        "focus": ("秘密", "知情边界", "线索"),
    },
    {
        "id": "fantasy-world",
        "name": "世界观型幻想",
        "label": "世界",
        "description": "先固定世界规则、阵营和代价，再安排人物如何被规则推动。",
        "focus": ("世界规则", "阵营", "代价"),
    },
)


def list_templates() -> list[dict]:
    """返回前端可展示的模板定义，不暴露内部可变对象。"""
    return [deepcopy(dict(item)) for item in _TEMPLATES]


def has_template(template_id: str) -> bool:
    return any(item["id"] == template_id for item in _TEMPLATES)

