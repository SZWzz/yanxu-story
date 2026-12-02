"""同一个错误不许有四种形状（P1，2026-11-25 第二轮 P1 审计）。

审计发现：同一个「项目不存在」，四个端点给出四种回答：

```
400 {"detail": "project not found: probe-x"}                                    ← chapters / word-count
404 {"detail": {"code": "project_not_found", "message": "project not found: …"}} ← documents
404 {"detail": "Not found"}                                                     ← projects/{id}
```

界面要判断「这个项目没了」就得同时认四种形状 —— 于是它干脆不认，
把 400 当成「请求写错了」。这正是 P0-1 里字数统计静默消失的同一个机制。

这一文件守的是「错误契约」这一层：**同一个语义，同一个状态码 + 同一个 code**。
不要求所有错误都长一样（`chapter not found` 与 `project not found` 是两件事），
只要求**同一件事**在哪儿说都一样。
"""

from __future__ import annotations

import pytest


def _client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    return TestClient(main.app)


def _code_of(response) -> str:
    """从响应里取 `code`；裸字符串 detail 没有 code，返回空串。"""

    detail = response.json().get("detail")
    if isinstance(detail, dict):
        return str(detail.get("code") or "")
    return ""


def test_a_missing_project_answers_the_same_way_everywhere(tmp_path, monkeypatch):
    """四个端点对「项目不存在」必须给同一个状态码与同一个 code。"""

    client = _client(tmp_path, monkeypatch)
    ghost = "probe-ghost-project"
    probes = [
        f"/api/story/chapters?project_id={ghost}",
        f"/api/story/word-count?project_id={ghost}",
        f"/api/documents?project_id={ghost}",
        f"/api/story/projects/{ghost}/creation-guide",
    ]

    answers = {}
    for path in probes:
        response = client.get(path)
        answers[path] = (response.status_code, _code_of(response))

    statuses = {status for status, _ in answers.values()}
    codes = {code for _, code in answers.values()}

    # 2026-11-25 裁决：统一成 404 + `project_not_found`。
    # 依据是现状的多数派 —— 前端 88 处按 404 分支、只有 3 处按 400；
    # 后端已有 80 处 404+code、只有 2 处 400 裸字符串。改少数派才是收敛。
    assert len(statuses) == 1, f"同一个错误有多个状态码：{answers}"
    assert len(codes) == 1, f"同一个错误有多个 code：{answers}"
    assert statuses == {404}, f"「项目不存在」应该是 404：{answers}"
    assert codes == {"project_not_found"}, f"code 应该是 project_not_found：{answers}"


def test_a_missing_chapter_keeps_its_own_code(tmp_path, monkeypatch):
    """反方向看守：不是所有错误都该变成 `project_not_found`。"""

    client = _client(tmp_path, monkeypatch)
    created = client.post("/api/story/projects", json={"project_id": "alpha", "name": "错误契约"})
    assert created.status_code == 200, created.text

    missing = client.get("/api/story/chapters/chapter_does_not_exist?project_id=alpha")
    assert missing.status_code == 404, missing.text
    # 章节不存在有自己的 404；它不该被「项目不存在」的映射吞掉。
    assert _code_of(missing) != "project_not_found", missing.text


def test_a_real_project_still_answers_normally(tmp_path, monkeypatch):
    """修成「什么都 404」比不修更糟。"""

    client = _client(tmp_path, monkeypatch)
    created = client.post("/api/story/projects", json={"project_id": "alpha", "name": "错误契约"})
    assert created.status_code == 200, created.text

    for path in (
        "/api/story/chapters?project_id=alpha",
        "/api/story/word-count?project_id=alpha",
        "/api/documents?project_id=alpha",
        "/api/story/projects/alpha/creation-guide",
    ):
        assert client.get(path).status_code == 200, path
