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
    assert '@click="deleteStoryEntity(entity)"' in index
    assert '@click="deleteStoryRelationship(relationship)"' in index
    assert 'x-show="storyTaskDockOpen"' in index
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
    assert "deleteStoryEntity" in app
    assert "deleteStoryRelationship" in app
    assert "method: 'DELETE'" in app
    assert "storyRuleRelationLabel" in app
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
    assert '@click="createChapterNote()"' in index
    assert '@click="openStoryProjectCreator()"' in index
    assert '@click="createNewDrawing()"' in index
    assert "openStoryChapterCreator" in app
    assert "storyProjectId: { key: 'storyProjectId', type: 'string', default: '' }" in app
    assert 'dropdownHeight = 330' in app
    assert '/static/app.js?v=__APP_VERSION__&ui=21' in index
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
    assert "t('story.global_settings')" in index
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


def test_033_story_knowledge_layer_is_connected_to_the_current_workspace():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="story-unified-graph"' in index
    assert 'id="story-context-builder"' in index
    assert 'x-model="graphView"' in index
    assert 'x-model="storyContextDraft.scene"' in index
    assert 'x-model="noteTagDraft"' in index
    assert "openStoryGraph(" in app
    assert "loadStoryKnowledgeGraph" in app
    assert "previewStoryContext" in app
    assert "updateCurrentNoteTags" in app
    assert "storyRequest('context/preview'" in app
    assert "/api/notes/${encodedPath}/tags" in app


def test_034_story_capabilities_are_entered_from_one_left_sidebar_panel():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    for panel_id in (
        "story-world-panel",
        "story-entities-panel",
        "story-relations-panel",
        "story-threads-panel",
        "story-rag-panel",
        "story-graph-panel",
    ):
        assert f'id="{panel_id}"' in index
    for panel_name in (
        "story-world",
        "story-entities",
        "story-relations",
        "story-threads",
        "story-rag",
        "story-graph",
    ):
        assert f"activePanel === '{panel_name}'" in index
    assert "openStorySidebarPanel" in index
    assert "openStorySidebarPanel" in app
    assert "storySidebarPanel" in app
    assert "project_overview" in index
    assert "世界.md" in app
    assert "人物.md" in app
    assert "关系.md" in app
    assert "故事线.md" in app
    assert "storyRuleModuleForPath" in app
    assert "storyRequest('scaffold'" in app
    assert "storyRequest('rules'" in app
    assert "storyRuleRelationLabel(entry.relation_type || entry.predicate)" in index
    assert "projectRoot" in app
    assert 'x-text="projectRoot?.id || storyProjectId"' in index


def test_035_sidebar_navigation_keeps_all_features_above_settings():
    index = INDEX.read_text(encoding="utf-8")
    rail_start = index.index("<!-- Icon Rail -->")
    rail = index[rail_start:index.index("<!-- Sidebar Panel -->", rail_start)]

    spacer_position = rail.index('class="icon-rail-spacer"')
    settings_position = rail.index("<!-- Settings -->")
    assert settings_position > spacer_position
    for panel_name in (
        "story-world",
        "story-entities",
        "story-relations",
        "story-threads",
        "story-rag",
        "story-graph",
    ):
        assert rail.index(panel_name) < spacer_position
    toggle_position = rail.index('data-nav-icon="panel-toggle"')
    assert spacer_position < toggle_position < settings_position


def test_036_story_navigation_icons_have_distinct_semantic_shapes():
    index = INDEX.read_text(encoding="utf-8")
    rail_start = index.index("<!-- Icon Rail -->")
    rail = index[rail_start:index.index("<!-- Sidebar Panel -->", rail_start)]

    expected_roles = {
        "story-overview": "project-dashboard",
        "story-world": "world-globe",
        "story-entities": "character-pair",
        "story-relations": "relation-map",
        "story-threads": "plot-curve",
        "story-rag": "retrieval-stack",
        "story-graph": "knowledge-graph",
    }
    icon_markup = {}
    for icon_name, role in expected_roles.items():
        marker = f'data-nav-icon="{icon_name}" data-icon-role="{role}"'
        marker_position = rail.index(marker)
        svg_start = rail.index("<svg", marker_position)
        svg_end = rail.index("</svg>", svg_start) + len("</svg>")
        icon_markup[icon_name] = rail[svg_start:svg_end]

    assert len(set(icon_markup.values())) == len(expected_roles)
    assert "M5 5.5c4 0 3 5.5 7 5.5s3 5.5 7 5.5" in icon_markup["story-threads"]
    assert "retrieval-stack" in rail


def test_037_editor_is_the_anchor_for_chapter_cards_and_global_agent():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="editor-story-actions"' in index
    assert 'id="editor-story-draw-cards"' in index
    assert '@click="openAgentAndDrawCards()"' in index[index.index('id="editor-story-actions"'):]
    assert 'id="story-task-dock-director"' not in index
    assert 'id="story-workspace-agent"' in index
    assert 'id="story-current-chapter-context"' in index
    assert 'id="story-continue-writing"' in index
    assert "t('story.story_map')" in index
    assert 'id="story-director-chapter"' not in index
    assert "storyTaskDockMode" in app
    assert "storyCurrentChapter()" in app


def test_038_story_context_is_inline_to_the_chapter_editor_with_global_fallback():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="editor-story-context-drawer"' in index
    assert 'id="editor-story-context"' in index
    assert '@click="toggleStoryEditorContext()"' in index
    assert ':aria-expanded="storyEditorContextOpen.toString()"' in index
    assert 'aria-controls="editor-story-context-drawer"' in index
    assert 'storyEditorContextOpen' in app
    assert 'storyEditorHasChapter()' in app
    assert 'storyContextOpen && !agentOpen && !storyEditorHasChapter()' in index
    assert 'id="agent-toggle"' in index
    assert '@click="toggleAgentStoryContext()"' in index
    assert 'class="story-context-toggle-wrap zen-hide" x-show="false"' in index


def test_039_agent_is_the_global_story_tool_surface():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    zh = json.loads(ZH.read_text(encoding="utf-8"))

    assert 'id="agent-toggle"' in index
    assert 'id="agent-panel"' in index
    assert 'id="agent-messages"' in index
    assert 'id="agent-input"' in index
    assert '@click="openAgent()"' in index
    assert 'sendAgentIntent(\'plan_workflow\'' in index
    assert "['draw_cards', 'plan_workflow'].includes(agentToolResult(message)?.tool_name)" in index
    assert 'async agentRequest' in app
    assert 'agentContextPayload' in app
    assert 'async sendAgentMessage' in app
    assert 'async selectAgentCard' in app
    assert 'story.agent' in index
    for key in (
        "agent",
        "agent_open",
        "agent_welcome_title",
        "agent_input_placeholder",
        "agent_quick_cards",
    ):
        assert zh["story"][key]


def test_040_editor_exposes_draft_to_chapter_promotion():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="editor-draft-actions"' in index
    assert 'id="editor-promote-draft"' in index
    assert 'promoteCurrentDraftToChapter()' in index
    assert "async promoteCurrentDraftToChapter" in app
    assert "storyRequest('drafts/promote'" in app


def test_041_agent_first_hardening_has_one_accessible_tool_surface():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert '<main id="app-main"' in index
    assert 'id="agent-panel"' in index
    assert 'role="dialog"' in index
    assert 'aria-modal="true"' in index
    assert 'x-for="session in agentSessions"' in index
    assert 'id="agent-session-select"' in index
    assert 'id="agent-confirm-action"' not in index
    assert 'lockAgentCard' in app
    assert 'replaceAgentCard' in app
    assert 'confirmAgentTool' in app
    assert 'pollAgentTask' in app
    assert 'agent_search_results' in index
    assert 'agent_delivery_issues' in index
    assert 'agent-task-status' in index
    assert 'plan_workflow' in index
    assert 'plan_workflow' in app
    assert "promote_draft_to_chapter" in app
    assert "apply_draft" in app


def test_042_agent_core_closure_contract_is_present():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    agent = (ROOT / "backend" / "agent.py").read_text(encoding="utf-8")

    assert '"plan_workflow"' in agent
    assert "agentResultPresentation" in app
    assert "agentRunAction" in app
    assert "source.path" in index
    assert "data-agent-message-id" in index
    assert "inert" in app
    assert 'id="story-task-dock-director"' not in index


def test_043_legacy_director_state_and_dead_methods_are_removed():
    app = APP.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")

    assert "storyWorkflow" in app
    assert "storyDirector" not in app
    for method in (
        "drawStoryCards",
        "loadStoryDirector",
        "updateStoryDirectorCard",
        "replaceStoryDirectorCard",
        "selectStoryDirectorCard",
        "runStoryNarrativeStep",
        "storyDirectorResultText",
        "applyStoryDirectorDraft",
        "rejectStoryDirectorDraft",
    ):
        assert method not in app
    assert "story-task-dock-director" not in index
