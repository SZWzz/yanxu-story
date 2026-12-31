from scripts.ta01_write_gateway_audit import collect


def test_durable_chapter_draft_stagers_are_accounted_for_without_a_gateway_journal():
    report = collect()
    rows = {row["name"]: row for row in report["rows"]}

    expected = {
        "stage_chapter_draft_segment": "chapter draft segments are session/project-scoped, non-canonical, and idempotent",
        "finalize_chapter_draft": "chapter draft finalization freezes session/project-scoped content without writing canon",
        "stage_plot_graph": "unconfirmed plot graphs use a per-turn creation key and idempotent batch operations",
    }
    for name, reason in expected.items():
        assert rows[name]["verdict"] == "exempt"
        assert rows[name]["exemption"] == reason
        assert rows[name]["journaled"] is False
    for name in ("request_plot_confirmation", "propose_plot_patch"):
        row = rows[name]
        assert row["verdict"] == "covered" and not row["exemption"]
        assert row["requires_approval"] and row["has_preview"] and row["journaled"]
        assert row["access"] == "propose" and row["side_effects"] == ["candidate_write"]
        assert not row["auto_commit_on_approval"]
    assert report["uncovered"] == []
