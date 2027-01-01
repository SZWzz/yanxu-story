import type { BookSelection, TaskTarget } from '../features/agent/chapterTask';
import type { AgentSkillArchiveAttachment, AgentSkillReference, AgentWorkflow } from '../services/agent';
import type { CreativeTeam } from './creativeTeam';
import type { PlotAttachment, PlotRef } from './plotNavigation';
import type { QuotedPassage } from './quotedPassages';

export type SubmitOutcome =
  | 'plot-draft-ready'
  | 'accepted'
  | 'preparing'
  | 'submission-terminal'
  | 'failed'
  | 'unauthorized'
  | 'not-found'
  | 'request-conflict'
  | 'context-stale'
  | 'outcome-unknown'
  | 'no-draft'
  /** 上一笔还在飞：这一次点击是空操作（F03 验收「请求待定不能重复提交」）。 */
  | 'in-flight';
export type ActionOutcome = 'ok' | 'failed' | 'unauthorized' | 'not-found';

export function messageWritePolicy(value: unknown) {
  return value === 'no_write' || value === 'candidate_only' || value === 'no_candidate' ? value : undefined;
}

export interface AgentContextSelection {
  creativeTeam?: CreativeTeam;
  authorWorkflowSource?: Record<string, unknown> | null;
  plotRef?: PlotRef;
  writePolicy?: ReturnType<typeof messageWritePolicy>;
  bookSelection?: BookSelection;
  voiceTarget?: string;
  scene: 'chapter_generation' | 'continuity_review';
  knowledgeMode?: 'author' | 'character' | 'inherit';
  workScope?: 'project' | 'chapter' | 'selection';
  chapterId?: string;
  sourceIds: string[];
  excludedSourceIds: string[];
  mentionedReferences?: ReadonlyArray<{ sourceId: string; kind: string; label: string; detail?: string }>;
  storyPositionId?: string;
  readerPositionId?: string;
  viewerEntityId?: string;
  contextPreparationId?: string;
  contextFingerprint?: string;
  targetSelection?: { kind: 'chapter' | 'document'; id: string };
  reasoningEffort?: string;
  skills?: AgentSkillReference[];
  quotedPassages?: readonly QuotedPassage[];
}

export interface PendingSubmission {
  projectId: string;
  requestId: string;
  content: string;
  submittedAt?: number;
  originalDraft?: string;
  /** Exact draft text present when this immutable request was created. */
  draftSnapshot?: string;
  /** Local identity only. Never send this with the model context. */
  plotAttachment?: PlotAttachment;
  workflow?: AgentWorkflow;
  targetSelection?: { kind: 'chapter' | 'document'; id: string };
  reasoningEffort?: string;
  skills?: AgentSkillReference[];
  skillArchives?: AgentSkillArchiveAttachment[];
  context: Record<string, unknown> & { plot_ref?: PlotRef; book_selection?: BookSelection; voice_target?: string };
}

export interface OptimisticAgentMessage {
  id: string;
  prompt: string;
  submittedAt: number;
  status: 'running' | 'checking';
  quotedPassages?: readonly QuotedPassage[];
}

export interface ComposerPrefillOptions {
  chapterTask?: TaskTarget;
  creativeTeam?: CreativeTeam;
  preserveDraft?: boolean;
  targetSessionId?: string | null;
  /** The blueprint has placed the editable text in the right project or session already. */
  blueprintTarget?: { projectId: string; chapter: { id: string; title: string } | null };
}
