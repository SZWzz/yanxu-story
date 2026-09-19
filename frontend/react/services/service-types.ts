export type ProjectId = string;

export type ProjectSummary = {
  id: ProjectId;
  name?: string;
  description?: string;
  is_implicit?: boolean;
  has_story_data?: boolean;
  [key: string]: unknown;
};

export type ProjectCatalog = {
  projects: ProjectSummary[];
  unclaimed_projects?: ProjectSummary[];
};

export type NoteSummary = {
  path: string;
  name?: string;
  type?: string;
  size?: number;
  mtime?: string;
  [key: string]: unknown;
};

export type NotesResponse = {
  project_id: ProjectId;
  project_root?: { id: ProjectId; path: string };
  notes: NoteSummary[];
  folders: string[];
  pagination?: { total: number; limit: number; offset: number; has_more: boolean };
};

export type NoteDocument = {
  path: string;
  content: string;
  metadata?: Record<string, unknown>;
  backlinks?: unknown[];
  [key: string]: unknown;
};

export type StoryProject = ProjectSummary & {
  schema_version?: string;
};

export type StoryChapter = {
  id: string;
  note_path?: string;
  title?: string;
  content?: string;
  status?: string;
  current_revision_id?: string | null;
  [key: string]: unknown;
};

export type StoryEntity = {
  id: string;
  project_id?: ProjectId;
  kind?: string;
  type?: string;
  name?: string;
  status?: string;
  [key: string]: unknown;
};

export type StoryRelationship = {
  id: string;
  project_id?: ProjectId;
  source_id?: string;
  target_id?: string;
  relation_type?: string;
  [key: string]: unknown;
};

export type StoryList<T> = {
  items?: T[];
  [key: string]: unknown;
};

export type SettingsSnapshot = Record<string, unknown>;

export type AgentSession = {
  id: string;
  project_id?: ProjectId;
  authorization_mode?: string;
  chapter_id?: string | null;
  [key: string]: unknown;
};

export type AgentSessionSnapshot = {
  session: AgentSession;
  turns?: unknown[];
  events?: unknown[];
  last_sequence?: number;
  [key: string]: unknown;
};

export type AgentEventPage = {
  events: unknown[];
  last_sequence?: number;
  [key: string]: unknown;
};
