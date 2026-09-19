/**
 * Stage 0 ownership map for the single StoryIDE workspace.
 *
 * This is intentionally data-only. It records which runtime owns a visible
 * surface during the migration and gives the static test a small, reviewable
 * contract. It is not a second UI registry and must not become a source of
 * product state.
 */
export const RUNTIME_FILES = Object.freeze({
  reactEntry: "react/main.tsx",
  legacyController: "app.js",
  staticHost: "index.html",
});

export const REACT_ENTRYPOINTS = Object.freeze([RUNTIME_FILES.reactEntry]);

export const TRANSITIONAL_ADAPTER_FILES = Object.freeze([
  "react/agent/agent-bridge.ts",
  "react/app/workspace-bridge.ts",
]);

export const VISIBLE_SURFACES = Object.freeze([
  {
    id: "agent-shell",
    owner: "react",
    source: "react/app/ReactApp.tsx#agent-shell",
    mountId: "agent-react-header",
    fallback: "#agent-legacy-header",
    behaviorContract: "agent snapshot, SSE projection, author actions, approval and question recovery",
  },
  {
    id: "workspace-navigation",
    owner: "react",
    source: "react/app/WorkspaceNav.tsx",
    mountId: "react-workspace-nav-root",
    fallback: "nav.icon-rail",
    behaviorContract: "panel navigation, responsive rail state and keyboard labels",
  },
  {
    id: "settings-chrome",
    owner: "react",
    source: "react/app/SettingsChrome.tsx",
    mountId: "react-settings-root",
    fallback: "#settings-page-header, #settings-section-nav",
    behaviorContract: "settings title, global configuration forms, validation, save lifecycle and section navigation",
  },
  {
    id: "editor-context-actions",
    owner: "react",
    source: "react/app/EditorSurface.tsx",
    mountId: "react-editor-surface-root",
    fallback: "#editor-story-actions, #editor-story-context-drawer",
    behaviorContract: "editor story actions, context drawer and Agent handoff",
  },
  {
    id: "task-dock",
    owner: "react",
    source: "react/app/TaskDock.tsx",
    mountId: "react-task-dock-root",
    fallback: "#story-task-dock",
    behaviorContract: "task summary, task details and story statistics disclosure",
  },
  {
    id: "story-workspace-chrome",
    owner: "react",
    source: "react/app/StoryWorkspaceChrome.tsx",
    mountId: "react-story-workspace-header-root",
    fallback: "#story-workspace-header",
    behaviorContract: "story workspace title, delivery/tools navigation and return action",
  },
  {
    id: "story-project-setup",
    owner: "react",
    source: "react/app/StoryProjectSetup.tsx",
    mountId: "react-story-project-setup-root",
    fallback: "#legacy-story-project-setup",
    behaviorContract: "project creation/claim form, validation, project-scoped persistence and explicit failure state",
  },
  {
    id: "global-dialogs",
    owner: "react",
    source: "react/app/GlobalDialogs.tsx",
    mountId: "react-dialogs-root",
    fallback: "#legacy-confirm-modal, *-modal",
    behaviorContract: "confirmation alertdialog, Escape/cancel, focus order and host-confirm action forwarding",
  },
  {
    id: "story-chapters",
    owner: "react",
    source: "react/app/StoryChaptersPanel.tsx",
    mountId: "react-story-chapters-root",
    fallback: "#legacy-story-chapters",
    behaviorContract: "project-scoped chapter list, chapter binding, loading/error recovery and document handoff",
  },
  {
    id: "workspace-shell",
    owner: "legacy",
    source: "index.html#app-main + app.js#noteApp",
    behaviorContract: "single-page layout, project context, panel state and URL restoration",
  },
  {
    id: "project-file-workspace",
    owner: "react",
    source: "react/app/WorkspaceFilePanel.tsx",
    mountId: "react-file-panel-root",
    fallback: "#sidebar-file-panel",
    behaviorContract: "project switch/create, file tree, folder/note creation, drag move and document handoff",
  },
  {
    id: "document-editor",
    owner: "legacy",
    source: "index.html#note-editor + editor-document.js + app.js",
    behaviorContract: "Markdown draft, preview, autosave, revision/CAS, conflict and recovery",
  },
  {
    id: "document-editor-input",
    owner: "react",
    source: "react/app/DocumentEditor.tsx",
    mountId: "react-document-editor-root",
    fallback: "#legacy-note-editor",
    behaviorContract: "visible Markdown draft, autosave, chapter revision CAS, conflict and unknown outcome status",
  },
  {
    id: "story-content",
    owner: "react",
    source: "react/app/StoryWorkspaceContent.tsx",
    mountId: "react-story-content-root",
    fallback: "#legacy-story-overview-content, #story-delivery, #story-tools",
    behaviorContract: "story overview, chapters, entities, relationships, graph, RAG, jobs, backups and delivery",
  },
  {
    id: "story-context-rail",
    owner: "legacy",
    source: "index.html#story-context-rail + app.js",
    behaviorContract: "chapter context, linked entities, relationships, RAG and graph context",
  },
  {
    id: "story-sidebar-panels",
    owner: "react",
    source: "react/app/StorySidebarPanels.tsx",
    mountId: "react-story-sidebar-root",
    fallback: "#story-world-panel, #story-entities-panel, #story-relations-panel, #story-threads-panel, #story-rag-panel, #story-graph-panel",
    behaviorContract: "project-scoped world, entity, relationship, thread, RAG and graph entry panels with explicit loading/error/confirm states",
  },
  {
    id: "global-interactions",
    owner: "react",
    source: "react/app/GlobalInteractions.tsx",
    mountId: "react-global-interactions-root",
    behaviorContract: "confirm/dialog fallback, toast, keyboard shortcuts, theme and locale; React owns the global new menu",
  },
  {
    id: "legacy-agent-adapter",
    owner: "adapter",
    source: "react/agent/agent-bridge.ts",
    behaviorContract: "bounded snapshot reads and host action forwarding only",
  },
  {
    id: "legacy-workspace-adapter",
    owner: "adapter",
    source: "react/app/workspace-bridge.ts",
    behaviorContract: "bounded workspace snapshot reads and host action forwarding only",
  },
]);

export const OWNERSHIP_RULES = Object.freeze({
  oneReactEntryPoint: true,
  legacyControllerMayNotMountReact: true,
  reactUiMayNotImportLegacyController: true,
  adaptersAreTheOnlyTransitionalDomBoundary: true,
});
