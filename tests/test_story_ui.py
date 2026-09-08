from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "frontend" / "index.html"
APP = ROOT / "frontend" / "app.js"
PICKER = ROOT / "frontend" / "story-entity-picker.js"
ZH = ROOT / "locales" / "zh-CN.json"


def test_story_task_dock_is_a_collapsible_status_surface():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    picker = PICKER.read_text(encoding="utf-8")

    assert 'id="story-task-dock"' in index
    assert ':aria-label="t(\'story.workspace_aria\')"' in index
    assert '@click="openStoryWorkspace()"' in index
    assert ':aria-label="t(\'story.open_project\')"' in index
    assert '@click="createStoryProject()"' in index
    assert '@click="diffStoryCommit(commit)"' in index
    assert "t('story.compare_checkpoint')" in index
    assert 'x-model="storyEntityQuery"' in index
    assert 'x-for="entity in filteredStoryEntities()"' in index
    assert '@click="openStoryEntity(entity)"' in index
    assert 'x-model="storyTaskDockOpen"' in index
    assert "toggleStoryTaskDock()" in index
    assert "storyProposals.length" in index
    assert "storyDiagnostics.length" in index
    assert "storyCommits.length" in index
    assert "storyTaskDockOpen" in app
    assert "loadStoryProjects" in app
    assert "openStoryProject" in app
    assert "storyProjectId" in app
    assert "projectApiUrl" in app
    assert "this.projectApiUrl('/api/notes')" in app
    assert "this.projectApiUrl(`/api/search" in app
    assert "diffStoryCommit" in app
    assert "filteredStoryEntities" in app
    assert "noteMetadata?.modified" in app
    assert "storyEvidenceLabel" in app
    assert "toggleStoryTaskDock" in app
    assert ":kind=\"storyRelationshipAllowedKinds('source')\"" in index
    assert 'x-model="storyRelationshipDraft.evidence_source"' in index
    assert 'x-model="storyRelationshipDraft.evidence_locator"' in index
    assert 'x-model="storyRelationshipDraft.evidence_revision_id"' in index
    assert "querySelectorAll('story-entity-picker')" in app
    assert "refreshOptions()" in picker
    assert "if (!projectId)" in picker
    assert "params.set('project_id', projectId)" in picker
    assert "evidence_source.trim()" in app
    assert "storyChapters" in app
    assert "storyRequest('chapters')" in app
    assert "openStoryChapter" in app
    assert "syncCurrentStoryChapter" in app
    assert 'id="story-chapters"' in index
    assert 'x-for="chapter in storyChapters"' in index


def test_simplified_chinese_covers_story_surfaces_and_runtime_fallback():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    picker = PICKER.read_text(encoding="utf-8")
    zh = json.loads(ZH.read_text(encoding="utf-8"))

    story = zh["story"]
    for key in (
        "title",
        "settings_count",
        "relationships_count",
        "review_boundary_desc",
        "run_story_checks",
        "mark_reviewed",
        "task_dock",
        "loading_graph",
    ):
        assert story[key]

    assert "fallbackTranslations" in app
    assert "document.documentElement.lang" in app
    assert "t('story.title')" in index
    assert "_translate('story.search_setting'" in picker
