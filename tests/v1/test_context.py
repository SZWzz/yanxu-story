from pathlib import Path

import pytest

from storyos_v1.api.http import api_request
from storyos_v1.context.builder import ContextBudgetExceeded, ContextRequest, build_context
from storyos_v1.storage.db import open_project


def test_context_pov_visibility_and_budget(tmp_path: Path):
    session = open_project(tmp_path / "book")
    first = api_request(session, "POST", "/api/v1/chapters", {"title": "一", "pov": "林", "body": "林的秘密"}).json["chapter"]
    api_request(session, "POST", "/api/v1/chapters", {"title": "二", "pov": "林", "body": "后来的秘密"})
    api_request(session, "POST", "/api/v1/chapters", {"title": "三", "pov": "周", "body": "不应可见"})
    bundle = build_context(session, ContextRequest(first["id"], scope="pov", max_chars=1000))
    assert len(bundle.visible_sources) == 1 and "林的秘密" in bundle.model_input
    with pytest.raises(ContextBudgetExceeded):
        build_context(session, ContextRequest(first["id"], scope="author", max_chars=3))
