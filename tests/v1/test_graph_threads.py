from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_graph_is_bounded_and_threads_persist(tmp_path: Path):
    session = open_project(tmp_path / "book")
    first = api_request(session, "POST", "/api/v1/threads", {"payload": {"title": "主线"}})
    assert first.status == 201
    assert api_request(session, "GET", "/api/v1/threads").json["threads"][0]["payload"]["title"] == "主线"
    graph = api_request(session, "GET", "/api/v1/graph?hops=2&limit=1")
    assert graph.status == 200 and graph.json["nodes"] == []
