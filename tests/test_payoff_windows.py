import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.context_builder import build_context
from backend.story_review import ReviewService, content_fingerprint
from backend.story_state import StoryStateError, StoryStateStore
from backend.story_thread_repository import evaluate_thread_payoff_windows


def test_thread_payoff_window_persists_validates_and_isolates_projects(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")

    with pytest.raises(StoryStateError, match="payoff_min_chapter"):
        alpha.create_thread(
            title="前后倒置窗口",
            payoff_min_chapter=8,
            payoff_max_chapter=4,
        )

    thread = alpha.create_thread(
        title="青铜印信",
        summary="旧掌柜认出半枚印信却闭口不谈",
        payoff_min_chapter=4,
        payoff_max_chapter=6,
        payoff_priority="high",
        thread_kind="mystery",
    )
    assert thread["payoff_min_chapter"] == 4
    assert thread["payoff_max_chapter"] == 6
    assert thread["payoff_priority"] == "high"
    assert thread["thread_kind"] == "mystery"

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    loaded = reopened.get_thread(thread["id"])
    assert loaded is not None
    assert loaded["payoff_max_chapter"] == 6
    assert beta.list_threads() == []


def test_evaluate_thread_payoff_windows_tracks_approaching_overdue_and_settled(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapters = [
        store.create_chapter(note_path=f"chapters/ch{idx:02d}.md", title=f"第{idx}章", status="drafting")
        for idx in range(1, 9)
    ]

    overdue_thread = store.create_thread(
        title="半枚青铜印信",
        payoff_min_chapter=4,
        payoff_max_chapter=6,
        payoff_priority="high",
    )
    store.add_thread_node(
        overdue_thread["id"],
        stage="plant",
        occurrence="occurred",
        note="雨夜当铺埋设",
    )
    store.add_thread_node(
        overdue_thread["id"],
        stage="payoff",
        occurrence="planned",
        note="揭开印信身份",
    )

    approaching_thread = store.create_thread(
        title="渡口暗潮",
        payoff_min_chapter=8,
        payoff_max_chapter=10,
        payoff_priority="normal",
    )
    store.add_thread_node(approaching_thread["id"], stage="plant", occurrence="occurred", note="第3章埋设")

    settled_thread = store.create_thread(
        title="城门借令",
        payoff_min_chapter=3,
        payoff_max_chapter=5,
    )
    store.add_thread_node(settled_thread["id"], stage="payoff", occurrence="occurred", note="第5章已兑现")

    report = evaluate_thread_payoff_windows(store, chapter_id=chapters[7]["id"])
    assert report["current_chapter_order"] == 8
    assert report["overdue_count"] == 1
    assert report["approaching_count"] == 1
    assert report["settled_count"] == 1

    by_id = {item["thread_id"]: item for item in report["items"]}
    assert by_id[overdue_thread["id"]]["urgency_status"] == "overdue"
    assert by_id[overdue_thread["id"]]["overdue_by"] == 2
    assert by_id[approaching_thread["id"]]["urgency_status"] == "approaching"
    assert by_id[settled_thread["id"]]["urgency_status"] == "settled"


def test_payoff_window_surfaces_in_context_review_and_http_routes(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    notes_dir = tmp_path
    (notes_dir / "chapters").mkdir(parents=True, exist_ok=True)
    for idx in range(1, 5):
        path = notes_dir / "chapters" / f"ch{idx:02d}.md"
        path.write_text(f"# 第{idx}章\n\n沈青在渡口清点货箱。\n", encoding="utf-8")

    client = TestClient(main.app)
    store = main.get_story_store(None)
    ch_ids = []
    for idx in range(1, 5):
        body = (notes_dir / "chapters" / f"ch{idx:02d}.md").read_text(encoding="utf-8")
        ch = store.create_chapter(
            note_path=f"chapters/ch{idx:02d}.md",
            title=f"第{idx}章",
            status="drafting",
        )
        updated_ch = store.update_chapter(
            ch["id"],
            content_hash=content_fingerprint(body),
            content_length=len(body),
            content=body,
        )
        ch_ids.append(updated_ch["id"])

    created = client.post(
        "/api/story/threads",
        json={
            "title": "渡口旧账",
            "summary": "账册缺失的一页还没回收",
            "payoff_min_chapter": 2,
            "payoff_max_chapter": 3,
            "payoff_priority": "high",
            "thread_kind": "mystery",
        },
    )
    assert created.status_code == 200
    thread = created.json()
    assert thread["payoff_max_chapter"] == 3

    status_resp = client.get(f"/api/story/threads/payoff-status?chapter_id={ch_ids[3]}")
    assert status_resp.status_code == 200
    payload = status_resp.json()
    assert payload["current_chapter_order"] == 4
    assert payload["overdue_count"] == 1
    assert payload["items"][0]["urgency_status"] == "overdue"

    patched = client.patch(
        f"/api/story/threads/{thread['id']}",
        json={
            "confirm": True,
            "expected_revision_id": thread["revision_id"],
            "expected_updated_at": thread["updated_at"],
            "payoff_min_chapter": 2,
            "payoff_max_chapter": 2,
            "message": "收紧兑现窗口到第2章",
        },
    )
    assert patched.status_code == 200
    assert patched.json()["payoff_max_chapter"] == 2

    bundle = build_context(
        notes_dir,
        store,
        scene="chapter_generation",
        chapter_id=ch_ids[3],
        scope="author",
    )
    thread_sources = [s for s in bundle["manifest"] if s["source_id"] == f"thread:{thread['id']}"]
    assert thread_sources
    assert thread_sources[0]["priority"] == 12
    assert "超期" in thread_sources[0]["reason"] or "超期" in thread_sources[0].get("excerpt", "")

    ch4 = store.get_chapter(ch_ids[3])
    audit = ReviewService(store, notes_root=notes_dir).create_audit(
        chapter_id=ch_ids[3],
        chapter_revision_id=ch4["current_revision_id"],
        run_rules=True,
    )
    overdue_findings = [f for f in audit["findings"] if f["rule_id"] == "thread.payoff_overdue"]
    assert overdue_findings
    assert overdue_findings[0]["severity"] == "warning"
    assert "渡口旧账" in overdue_findings[0]["message"] and "回收" in overdue_findings[0]["message"]
