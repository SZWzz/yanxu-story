from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "frontend" / "index.html"
APP = ROOT / "frontend" / "app.js"
PICKER = ROOT / "frontend" / "story-entity-picker.js"
ZH = ROOT / "locales" / "zh-CN.json"
EN = ROOT / "locales" / "en-US.json"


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
    assert "toggleStoryBottomStatus()" in index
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


def test_story_chapter_status_labels_exist_in_all_builtin_locales():
    required = {
        "chapter_status",
        "chapter_status_planned",
        "chapter_status_drafting",
        "chapter_status_review",
        "chapter_status_completed",
        "chapter_status_archived",
    }
    for locale_path in (ZH, EN):
        story = json.loads(locale_path.read_text(encoding="utf-8"))["story"]
        assert required <= story.keys(), locale_path


def test_story_project_entry_and_workflow_tools_have_current_workspace_surfaces():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="story-project-gate"' in index
    assert 'openStoryProjectCreator()' in index
    assert 'storyProjectReady()' in index
    assert 'x-show="storyProjectReady()" @click="openStoryWorkspace()"' in index
    assert 'storyWorkspaceView' in index
    assert 'id="story-workspace-tools"' in index
    assert 'id="story-workspace-header"' in index
    assert "story-workspace-layout" in index
    assert 'id="story-overview-nav"' in index
    assert 'id="story-overview-summary"' in index
    assert 'id="story-overview-content"' in index
    assert "scrollStoryWorkspaceTo" in app
    assert 'storyProjectReady() && storyWorkspaceView !== \'project-setup\'' in index
    assert 'id="story-new-story-actions"' in index
    assert '@click="createChapterNote()"' in index
    assert '@click="openStoryProjectCreator()"' in index
    assert '@click="createNewDrawing()"' in index
    assert "openStoryChapterCreator" in app
    assert "storyProjectId: { key: 'storyProjectId', type: 'string', default: '' }" in app
    assert 'dropdownHeight = 330' in app
    assert '/static/app.js?v=__APP_VERSION__&ui=98' in index
    assert '/static/agent-react.js?v=__APP_VERSION__&ui=100' in index
    for path in (
        "model-settings",
        "agentic-rag-settings",
        "ai/test",
        "embedding-settings",
        "reranker-settings",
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
        "loadStoryAgenticRagSettings",
        "saveStoryAgenticRagSettings",
        "refreshStoryAgenticRagModels",
        "storyModelProviderCredentialState",
        "storyModelApiKeyPlaceholder",
        "loadStoryEmbeddingSettings",
        "saveStoryEmbeddingSettings",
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
    assert "draft.model = defaults.model" in app
    assert "draft.api_key = ''" in app
    assert "storyModelApiKeyPlaceholder()" in index


def test_story_tools_remove_the_redundant_review_gate_and_keep_commit_history_visible():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    # Canon writes are authorized in the Agent conversation and recorded as
    # Story Commits. The old review page must not remain an active UI gate.
    assert 'id="story-tool-review"' not in index
    assert "t('story.tool_review')" not in index
    assert '@click="openStoryTools(\'review\')"' not in index
    assert 'id="story-story-control"' in index
    assert "scrollStoryWorkspaceTo('story-story-control')" in index

    # Old deep links and persisted callers remain safe, but resolve to the
    # normal job/tools surface instead of reviving the removed review page.
    assert "if (legacyView === 'review') return 'jobs';" in app
    assert "storyToolView === 'review'" not in app
    assert "loadStoryAudits" in app  # legacy API compatibility, not active UI


def test_agent_surface_exposes_authorization_modes_without_a_second_review_queue():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="agent-authorization-mode"' in index
    assert "changeAgentAuthorizationMode" in app
    assert '@change="changeAgentAuthorizationMode($event.target.value)"' in index
    assert "this.agentSession?.authorization_mode" in app
    assert 'data-agent-review-queue' not in index
    assert "agent_review_title" not in index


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
        "author_control_desc",
        "run_story_checks",
        "keep_candidate",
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
    assert 'id="settings-page-header"' in settings
    assert 'id="settings-section-nav"' in settings
    assert 'id="settings-model-grid"' in settings
    assert 'id="settings-global-notice"' in settings
    assert 'id="settings-unsaved-indicator"' in settings
    assert 'settings-focus-layout' in index
    assert 'id="main-content-area"' in index
    assert 'id="settings-device-preferences"' in settings
    assert 'id="settings-creation-preferences"' in settings
    assert 'id="settings-backend-status"' in settings
    assert "retrySettingsBackend" in settings
    assert "localStorage.setItem(" not in settings
    assert "story.open_workspace" in settings or "openStoryWorkspace()" in settings
    assert 'id="settings-ai-api"' in settings
    assert 'id="settings-agentic-rag"' in settings
    assert 'id="settings-rag"' in settings
    assert 'id="settings-reranker"' in settings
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
    assert 'x-model="storyRagDraft.retrieval_mode"' in settings
    assert '@submit.prevent="saveStoryRerankerSettings()"' in settings
    assert '@submit.prevent="saveStoryModelSettings()"' in settings
    assert '@submit.prevent="saveStoryAgenticRagSettings()"' in settings
    assert '@submit.prevent="saveStoryRagSettings()"' in settings
    assert "loadSettingsPageConfiguration" in app
    assert "loadStoryRagSettings" in app
    assert "loadStoryAgenticRagSettings" in app
    assert "storyAgenticRagDraft.provider" in settings
    assert "storyAgenticRagSettings?.provider_credentials" in app
    assert "saveStoryRagSettings" in app
    assert "globalStoryRequest" in app
    assert "settingsGlobalConfigLoading" in app
    assert "settingsGlobalConfigError" in app
    assert "settingsProjectConfig" not in app
    assert "rag-settings" in app
    assert "global_config_scope" in settings
    assert "project_config_requires_project" not in settings
    assert 'option value="command-code"' in settings
    assert "provider_command_code" in json.loads(ZH.read_text(encoding="utf-8"))["story"]


def test_agent_uses_authorization_modes_instead_of_a_second_review_queue():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="agent-authorization-mode"' in index
    assert "changeAgentAuthorizationMode" in app
    assert 'data-agent-review-queue' not in index
    assert "agent_review_title" not in index


def test_agent_writes_chapters_in_conversation_instead_of_showing_draft_candidates():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert "storyWorkflow.candidate" not in index
    assert "draft_candidate" not in index
    assert "agent_canon_write_title" in index
    assert "agent_canon_write_title" in app


def test_agent_clears_stale_interaction_controls_after_terminal_events():
    app = APP.read_text(encoding="utf-8")

    assert "next.pending_interaction = null" in app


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


def test_story_map_has_one_ai_entry_and_keeps_provider_config_global():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    workspace_start = index.index('id="story-workspace"')
    agent_start = index.index("<!-- Agent v2 entry point", workspace_start)
    workspace = index[workspace_start:agent_start]

    # The story map is a story-state surface. Provider/model credentials and
    # AI generation actions belong to the global settings page or Agent, not
    # to a second AI workbench nested inside the map.
    assert 'id="story-tool-ai"' not in workspace
    assert "t('story.tool_ai')" not in workspace
    assert "openStoryTools('ai')" not in workspace
    assert 'id="story-setting-generation"' not in workspace
    assert "runStorySettingCandidates()" not in workspace
    assert 'id="story-map-agent-entry"' in workspace
    assert 'id="story-map-settings-entry"' in workspace

    settings_start = index.index("<!-- ==================== SETTINGS PANEL ==================== -->")
    settings_end = index.index("<!-- END SETTINGS PANEL -->", settings_start)
    settings = index[settings_start:settings_end]
    assert 'id="settings-ai-api"' in settings
    assert 'id="settings-agentic-rag"' in settings
    assert 'id="settings-rag"' in settings

    assert "storyToolView: 'jobs'" in app
    assert "async openStoryTools(view = 'jobs')" in app
    assert "normalizeStoryToolView" in app
    assert "storyRequest('context/preview'" in app
    assert "/api/notes/${encodedPath}/tags" in app


def test_global_model_settings_auto_loads_context_window_for_selected_model():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    settings_start = index.index("<!-- ==================== SETTINGS PANEL ==================== -->")
    settings_end = index.index("<!-- END SETTINGS PANEL -->", settings_start)
    settings = index[settings_start:settings_end]

    assert 'id="settings-ai-context-window"' in settings
    assert 'id="settings-ai-effective-context"' in settings
    assert 'id="settings-ai-context-override"' in settings
    assert "storyModelContextLabel()" in settings
    assert '@change="handleStoryModelProviderChange()"' in settings
    assert '@change="handleStoryModelSelectionChange()"' in settings
    assert "async handleStoryModelProviderChange()" in app
    assert "async handleStoryModelSelectionChange()" in app
    assert "storyModelSettings?.context_window" in app
    assert "storyModelContextSourceLabel" in app
    assert "storyModelEffectiveContextBudget" in app
    assert "storyEditorWorkspaceStatus" in app
    assert "agentWorkspaceState" in app
    assert "context_window_override" in app
    assert "models_registry_loaded" in app
    assert "storyModelModelsRequestSeq" in app


def test_global_model_settings_exposes_reasoning_effort_control():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    settings_start = index.index("<!-- ==================== SETTINGS PANEL ==================== -->")
    settings_end = index.index("<!-- END SETTINGS PANEL -->", settings_start)
    settings = index[settings_start:settings_end]

    assert 'id="settings-ai-reasoning-effort"' in settings
    assert 'x-model="storyModelDraft.reasoning_effort"' in settings
    assert "storyModelReasoningOptions()" in settings
    assert "reasoning_effort" in app
    assert "storyModelReasoningFallbackLabel" in app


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
    assert 'id="project-root-label"' in index
    assert 'x-text="storyProject?.name || projectRoot?.id || storyProjectId"' in index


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


def test_037_editor_is_the_anchor_for_chapter_cards_and_agent_entry():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="editor-story-actions"' in index
    assert 'id="editor-story-context"' in index[index.index('id="editor-story-actions"'):]
    assert 'id="story-task-dock-director"' not in index
    assert 'id="story-workspace-agent"' not in index
    assert 'id="story-current-chapter-context"' in index
    assert 'id="story-continue-writing"' in index
    assert "t('story.story_map')" in index
    assert 'id="story-director-chapter"' not in index
    assert "storyTaskDockMode" in app
    assert "storyCurrentChapter()" in app
    assert 'data-agent-entry="conversation"' in index
    assert 'id="agent-panel"' in index
    assert 'id="agent-messages"' in index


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
    assert 'storyContextOpen && !storyEditorHasChapter()' in index
    assert 'id="agent-toggle"' in index
    assert '@click="openAgentPanel()"' in index
    assert 'class="story-context-toggle-wrap zen-hide" x-show="false"' not in index
    assert 'id="editor-agent"' not in index


def test_039_agent_surface_is_a_conversation_drawer_with_author_control():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    zh = json.loads(ZH.read_text(encoding="utf-8"))

    assert 'id="agent-toggle"' in index
    assert 'data-agent-entry="conversation"' in index
    assert '@click="openAgentPanel()"' in index
    assert 'id="agent-panel"' in index
    assert 'id="agent-messages"' in index
    assert 'id="agent-input"' in index
    assert 'data-agent-role="assistant"' in index
    assert 'data-agent-role="activity"' in index
    assert 'data-agent-role="approval"' not in index  # role is bound after the pending kind is known
    assert "agentOpen" in app
    assert "agentTimeline" in app
    assert "agentStreamAbort" in app
    open_agent_start = app.index("async openAgentPanel()")
    open_agent_end = app.index("closeAgentPanel()", open_agent_start)
    assert "await this.loadStoryModelSettings()" in app[open_agent_start:open_agent_end]
    assert "agent_empty" in zh["story"]
    assert "agent_approval_approve" in zh["story"]


def test_agent_story_direction_question_is_author_facing():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    zh = json.loads(ZH.read_text(encoding="utf-8"))

    assert "agentInteractionIsStoryDirection" in app
    assert "story_direction" in app
    assert "!agentInteractionIsStoryDirection(turn, item)" in index
    assert zh["story"]["agent_story_direction_title"] == "本章故事走向"
    assert zh["story"]["agent_story_direction_copy"]


def test_story_editor_points_to_agent_generated_direction_questions():
    index = INDEX.read_text(encoding="utf-8")
    zh = json.loads(ZH.read_text(encoding="utf-8"))

    assert "story_direction_empty" in index
    assert "story_direction_hint" in index
    assert "storyWorkflow.cardSet ? t('story.card_set_short'" not in index
    assert "t('story.card_set_revision'" not in index
    assert zh["story"]["story_direction"] == "本章故事走向"


def test_040_editor_exposes_draft_to_chapter_promotion():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="editor-draft-actions"' in index
    assert 'id="editor-promote-draft"' in index
    assert 'promoteCurrentDraftToChapter()' in index
    assert "async promoteCurrentDraftToChapter" in app
    assert "storyRequest('drafts/promote'" in app


def test_053_settings_reranker_card_keeps_the_shared_two_column_width():
    index = INDEX.read_text(encoding="utf-8")
    grid_start = index.index(".settings-page-content > #settings-ai-api")
    grid_end = index.index("@media (max-width: 900px)", grid_start)
    settings_grid_css = index[grid_start:grid_end]

    assert ".settings-page-content > #settings-reranker" in settings_grid_css
    assert "grid-column: span 6" in settings_grid_css


def test_043_legacy_director_state_and_dead_methods_are_removed():
    app = APP.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")
    zh = json.loads(ZH.read_text(encoding="utf-8"))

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
    assert "cardSet: null" not in app
    assert "cards: []" not in app
    assert "run: null" not in app
    assert "story-task-dock-director" not in index

    story = zh["story"]
    for key in (
        "card_selected",
        "director_description",
        "director_chapter",
        "director_choose_chapter",
        "director_revision_hint",
        "save_and_draw_cards",
        "card_set_short",
        "task_dock_cards_ready",
        "task_dock_card_selected",
        "draw_cards",
        "draw_cards_hint",
        "card_set",
        "card_generation_model",
        "card_generation_builtin",
        "card_set_empty",
        "card_set_revision",
        "card_locked",
        "select_card",
        "lock_card",
        "unlock_card",
        "replace_card",
        "director_step",
        "director_instruction",
        "director_instruction_hint",
        "run_director_step",
        "director_result",
        "director_select_first",
        "director_save_first",
        "director_load_error",
        "director_create_error",
        "director_card_error",
        "director_select_error",
        "director_run_error",
        "director_apply_error",
        "director_draft_applied",
        "card_set_created",
    ):
        assert key not in story
    assert story["ask_story_direction"]
    assert story["ask_story_direction_hint"]


def test_story_editor_and_story_map_expose_contextual_accessible_names():
    index = INDEX.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")

    assert 'id="syntax-overlay"' in index
    overlay_start = index.index('id="syntax-overlay"')
    overlay_end = index.index('id="note-editor"', overlay_start)
    assert 'aria-hidden="true"' in index[overlay_start:overlay_end]
    assert 'id="editor-view-switcher"' in index
    assert 'role="group"' in index[index.index('id="editor-view-switcher"'):index.index('<!-- Note Actions Toolbar', index.index('id="editor-view-switcher"'))]
    assert ':aria-label="t(\'editor.view_modes\')"' in index

    assert ':aria-label="storyLabel(\'open_setting_for\', { name: entity.name })"' in index
    assert ':aria-label="storyLabel(\'delete_setting_for\', { name: entity.name })"' in index
    assert 'storyLabel(\'insert_story_link_for\', { name: entity.name })' in index

    assert 'aria-hidden="true"' in app[app.index('renderFolderRecursive(folder'):app.index('renderNoteItem(note)', app.index('renderFolderRecursive(folder'))]
    assert 'sidebar.new_note_in_folder' in app
    assert 'sidebar.rename_folder_for' in app
    assert 'sidebar.delete_folder_for' in app
    assert 'sidebar.delete_file_for' in app
