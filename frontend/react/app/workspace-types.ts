export type WorkspaceSnapshot = {
  projectId: string;
  documentTreeRevision: string;
  activePanel: string;
  storyWorkspaceOpen: boolean;
  storyWorkspaceView: string;
  storyProjectName: string;
  storyProjectClaimId: string;
  pendingCreateAction: string;
  pendingProjectAction: string;
  createNameModalOpen: boolean;
  createNameModalKind: "note" | "folder" | "chapter" | "";
  createNameModalTargetFolder: string;
  createNameModalInput: string;
  confirmModalOpen: boolean;
  confirmModalTitle: string;
  confirmModalMessage: string;
  confirmModalCancelLabel: string;
  confirmModalConfirmLabel: string;
  confirmModalDanger: boolean;
  showGraph: boolean;
  sidebarPanelCollapsed: boolean;
  currentNote: string;
  currentNoteName: string;
  chapterId: string;
  currentNoteRevision: string;
  searchResultCount: number;
  selectedTagCount: number;
  outlineCount: number;
  sharedCount: number;
  backlinkCount: number;
  storyProjectReady: boolean;
  contextOpen: boolean;
  editorContextOpen: boolean;
  settingsActiveSection: string;
  settingsDirty: boolean;
  chapterTitle: string;
  chapterStatus: string;
  chapterRevision: string;
  storyDirectionHint: string;
  contextEntities: StoryContextRecord[];
  contextRelationships: StoryContextRecord[];
  semanticDiagnostics: StoryContextRecord[];
  semanticReferences: StoryContextRecord[];
  taskDockOpen: boolean;
  statsExpanded: boolean;
  bottomDetailMode: "tasks" | "stats";
  statsPluginEnabled: boolean;
  noteStats: StoryContextRecord | null;
  taskHeadline: string;
  taskStats: StoryContextRecord[];
  proposalCount: number;
  diagnosticCount: number;
  commitCount: number;
  jobCount: number;
};

export type StoryContextRecord = Record<string, any>;

export type WorkspaceAction =
  | { type: "open-panel"; panel: string }
  | { type: "open-story-panel"; panel: string }
  | { type: "open-story-workspace" }
  | { type: "open-story-graph" }
  | { type: "toggle-sidebar" }
  | { type: "go-home" };
