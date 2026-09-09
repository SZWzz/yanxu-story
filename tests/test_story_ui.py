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
    assert '@click="openStoryProjectCreator()"' in index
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
    assert "this.projectApiUrl('/api/notes', projectId)" in app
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


def test_story_project_entry_and_workflow_tools_have_current_workspace_surfaces():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="story-project-gate"' in index
    assert 'openStoryProjectCreator()' in index
    assert 'storyProjectReady()' in index
    assert 'x-show="storyProjectReady()" @click="openStoryWorkspace()"' in index
    assert 'storyWorkspaceView' in index
    assert 'id="story-workspace-tools"' in index
    assert 'storyProjectReady() && storyWorkspaceView !== \'project-setup\'' in index
    assert 'id="story-new-story-actions"' in index
    assert '@click="openStoryChapterCreator()"' in index
    assert '@click="openStoryProjectCreator()"' in index
    assert '@click="createNewDrawing()"' in index
    assert "openStoryChapterCreator" in app
    assert "storyProjectId: { key: 'storyProjectId', type: 'string', default: '' }" in app
    assert 'dropdownHeight = 330' in app
    assert '/static/app.js?v=__APP_VERSION__&ui=5' in index
    for path in (
        "model-settings",
        "ai/test",
        "rag/search",
        "jobs",
        "audits",
        "findings/",
        "review/commit",
        "backups",
        "backups/restore",
        "facts",
        "threads",
        "graph",
        "search",
    ):
        assert path in app
    for method in (
        "loadStoryTools",
        "saveStoryModelSettings",
        "testStoryProvider",
        "searchStoryRag",
        "createStoryJob",
        "runStoryJob",
        "createStoryAudit",
        "waiveStoryFinding",
        "commitStoryReview",
        "createStoryBackup",
        "restoreStoryBackup",
    ):
        assert method in app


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


def test_031_project_session_and_settings_surface_are_explicit():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    settings_start = index.index("<!-- ==================== SETTINGS PANEL ==================== -->")
    settings_end = index.index("<!-- END SETTINGS PANEL -->", settings_start)
    settings = index[settings_start:settings_end]

    assert "refreshProjectWorkspace" in app
    assert "clearProjectDocumentState" in app
    assert "pendingProjectAction" in app
    assert "projectWorkspaceLoading" in app
    assert "if (!this.storyProjectReady() || !projectId)" in app[app.index("async loadNotes"):app.index("// Build lookup maps")]
    assert 'id="settings-workspace-card"' in settings
    assert 'id="settings-device-preferences"' in settings
    assert 'id="settings-creation-preferences"' in settings
    assert 'id="settings-backend-status"' in settings
    assert "retrySettingsBackend" in settings
    assert "localStorage.setItem(" not in settings
    assert "story.open_workspace" in settings or "openStoryWorkspace()" in settings
    assert 'id="settings-ai-api"' in settings
    assert 'id="settings-rag"' in settings
    assert "storyModelDraft.provider" in settings
    assert "storyRagDraft.max_results" in settings


def test_031_settings_exposes_global_ai_and_rag_configuration():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    settings_start = index.index("<!-- ==================== SETTINGS PANEL ==================== -->")
    settings_end = index.index("<!-- END SETTINGS PANEL -->", settings_start)
    settings = index[settings_start:settings_end]

    assert 'id="settings-ai-api"' in settings
    assert 'id="settings-rag"' in settings
    assert 'x-model="storyModelDraft.provider"' in settings
    assert 'x-model="storyRagDraft.max_results"' in settings or 'x-model.number="storyRagDraft.max_results"' in settings
    assert '@submit.prevent="saveStoryModelSettings()"' in settings
    assert '@submit.prevent="saveStoryRagSettings()"' in settings
    assert "loadSettingsPageConfiguration" in app
    assert "loadStoryRagSettings" in app
    assert "saveStoryRagSettings" in app
    assert "globalStoryRequest" in app
    assert "settingsGlobalConfigLoading" in app
    assert "settingsGlobalConfigError" in app
    assert "settingsProjectConfig" not in app
    assert "rag-settings" in app
    assert "global_config_scope" in settings
    assert "project_config_requires_project" not in settings
