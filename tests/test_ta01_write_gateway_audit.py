from scripts.ta01_write_gateway_audit import collect


def test_durable_chapter_draft_stagers_are_accounted_for_without_a_gateway_journal():
    report = collect()
    rows = {row["name"]: row for row in report["rows"]}

    expected = {
        "stage_chapter_draft_segment": "chapter draft segments are session/project-scoped, non-canonical, and idempotent",
        "finalize_chapter_draft": "chapter draft finalization freezes session/project-scoped content without writing canon",
    }
    for name, reason in expected.items():
        assert rows[name]["verdict"] == "exempt"
        assert rows[name]["exemption"] == reason
        assert rows[name]["journaled"] is False
    assert report["uncovered"] == []
