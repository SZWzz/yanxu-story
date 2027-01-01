"""P1：第三方 notices 的只读出口（安装包合规的界面侧）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    licenses = tmp_path / "docs" / "licenses"
    licenses.mkdir(parents=True)
    (licenses / "beautiful-ui-MIT.txt").write_text("MIT notice", encoding="utf-8")
    (licenses / "harness-APACHE.md").write_text("Apache notice", encoding="utf-8")
    # 目录自身的索引页不是随包的第三方 notices，不能出现在列表里。
    (licenses / "README.md").write_text("# 索引", encoding="utf-8")
    (tmp_path / "docs" / "secret.txt").write_text("do not read me", encoding="utf-8")

    monkeypatch.setenv("STORYIDE_RESOURCE_ROOT", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def test_lists_only_license_files_sorted(client) -> None:
    body = client.get("/api/licenses").json()

    names = [row["name"] for row in body["licenses"]]
    assert names == ["beautiful-ui-MIT.txt", "harness-APACHE.md"]
    assert all(row["bytes"] > 0 for row in body["licenses"])


def test_reads_one_notice_as_plain_text(client) -> None:
    response = client.get("/api/licenses/beautiful-ui-MIT.txt")

    assert response.status_code == 200
    assert response.text == "MIT notice"
    assert "text/plain" in response.headers["content-type"]


def test_missing_name_and_traversal_are_404(client) -> None:
    # URL 里的路径分隔符：编码过的穿越交给路由参数，必须 404。
    for name in ("nope.txt", "..%2Fsecret.txt", "secret.txt", "%2e%2e%2fsecret.txt"):
        assert client.get(f"/api/licenses/{name}").status_code == 404, name


def test_the_resolver_rejects_dot_names_even_without_a_slash(client) -> None:
    """`/api/licenses/..` 会被 HTTP 客户端先规范掉，所以这一格直接量解析器。"""

    from fastapi import HTTPException

    from backend.http.routers.licenses import read_license

    for name in ("..", ".", "../secret.txt", "a/../../secret.txt", r"a\..\secret.txt"):
        with pytest.raises(HTTPException) as excinfo:
            read_license(name)
        assert excinfo.value.status_code == 404, name


def test_a_missing_directory_is_an_empty_list_not_an_error(monkeypatch, tmp_path, client) -> None:
    monkeypatch.setenv("STORYIDE_RESOURCE_ROOT", str(tmp_path / "empty"))
    body = client.get("/api/licenses").json()
    assert body["licenses"] == []
