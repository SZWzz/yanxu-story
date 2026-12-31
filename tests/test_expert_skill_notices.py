"""The four upstream license texts and Apache NOTICE also ship with the methods."""
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# Byte-level reference from the pinned GitHub revisions in references/provenance.md.
UPSTREAM = {
    "fiction-craft": "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
    "fiction-craft-notice": "cedf6d4136ddeb2aa3c0182a63152abcd8e0e0e22311e3450026d8423155632d",
    "calliope": "403dae786976bd9e5b123340e1476b4c057cf1a698552122f939cb9cc285ff5f",
    "novel-cn": "67f44110ffbbb410b3126c5466fc74853e2562b24199e4e46ae2e473be0c546c",
    "renwei": "593ccb36ae78a1794107e2f7d42200ac28d9082a342ec102090cdf5944785bbe",
}
SOURCES = {
    "structure": ("calliope", "fiction-craft"), "character": ("novel-cn", "calliope"),
    "plot": ("fiction-craft",), "continuity": ("calliope",), "suspense": ("novel-cn",),
    "style": ("renwei",), "reader": ("calliope",), "world": ("fiction-craft",),
}


@pytest.mark.parametrize("role", ["deai", "style-consistency"])
def test_original_method_carries_first_party_license_and_provenance(role):
    path = ROOT / "skills" / f"expert-{role}"
    attribution = (path / "references/provenance.md").read_text(encoding="utf-8")
    assert "Yanxu Story" in attribution and "原创" in attribution and "(../LICENSE)" in attribution
    assert (path / "LICENSE").read_bytes() == (ROOT / "skills/story-plot/LICENSE").read_bytes()


@pytest.mark.parametrize("role", SOURCES)
def test_expert_skill_carries_unmodified_licenses_and_provenance(role):
    path = ROOT / "skills" / f"expert-{role}"
    attribution = (path / "references/provenance.md").read_text(encoding="utf-8")
    assert "Yanxu Story" in attribution and "改编" in attribution and "github.com/" in attribution
    bundled = (path / "LICENSE").read_bytes()
    notices = (ROOT / "docs/licenses/expert-skills-NOTICE.txt").read_bytes()
    sources = SOURCES[role]
    for source in sources:
        original = path / ("LICENSE" if len(sources) == 1 else f"references/{source}-LICENSE.txt")
        data = original.read_bytes()
        assert sha256(data).hexdigest() == UPSTREAM[source]
        assert data in bundled and data in notices
    if "fiction-craft" in sources:
        notice = (path / "NOTICE").read_bytes()
        assert sha256(notice).hexdigest() == UPSTREAM["fiction-craft-notice"]
        assert notice in notices

    tomllib = pytest.importorskip("tomllib")
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = config["tool"]["setuptools"]["package-data"]["skills"]
    for item in path.rglob("*"):
        if item.is_file():
            assert any(item.relative_to(path.parent).match(pattern) for pattern in patterns), item
