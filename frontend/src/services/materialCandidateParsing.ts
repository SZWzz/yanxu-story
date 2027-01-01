import type { StoryEntityRow } from './story';
import type { MaterialCandidateApplyResult, MaterialCandidatePreview, MaterialCandidateRow } from './storyMaterials';

export interface CandidateSelection {
  entityId?: string;
  selectedPaths: string[];
  previewHash: string;
}

export function isStoryEntityRow(value: unknown): value is StoryEntityRow {
  const row = value as Partial<StoryEntityRow> | null;
  return Boolean(
    row
    && typeof row === 'object'
    && typeof row.id === 'string'
    && typeof row.project_id === 'string'
    && typeof row.kind === 'string'
    && typeof row.name === 'string'
    && typeof row.summary === 'string'
    && Array.isArray(row.aliases)
    && row.aliases.every((alias) => typeof alias === 'string')
    && typeof row.status === 'string'
    && typeof row.metadata === 'object'
    && row.metadata !== null
    && !Array.isArray(row.metadata)
    && typeof row.revision_id === 'string'
    && (row.source_stamp === null || typeof row.source_stamp === 'string')
    && typeof row.created_at === 'string'
    && typeof row.updated_at === 'string'
  );
}

export function candidateApplyResultOf(
  payload: unknown, projectId: string, proposalId: string, selection: CandidateSelection,
): MaterialCandidateApplyResult | null {
  const row = payload as Partial<MaterialCandidateApplyResult> | null;
  if (
    !row
    || typeof row !== 'object'
    || typeof row.replayed !== 'boolean'
    || row.proposal_id !== proposalId
    || typeof row.selection_proposal_id !== 'string'
    || typeof row.story_commit_id !== 'string'
    || !row.selection_proposal_id.trim() || !row.story_commit_id.trim()
    || !isStoryEntityRow(row.entity)
    || row.entity.project_id !== projectId
    || (selection.entityId !== undefined && row.entity.id !== selection.entityId)
    || !Array.isArray(row.applied_paths)
    || row.applied_paths.length !== selection.selectedPaths.length
    || new Set(row.applied_paths).size !== row.applied_paths.length
    || !row.applied_paths.every((path) => selection.selectedPaths.includes(path))
    || !Array.isArray(row.pending_suggestions)
    || row.preview_hash !== selection.previewHash
  ) {
    return null;
  }
  return row as MaterialCandidateApplyResult;
}

export function candidateRowOf(payload: unknown): MaterialCandidateRow | null {
  const typed = payload as Partial<MaterialCandidateRow> | null;
  if (!typed || typeof typed.proposal_id !== 'string' || typeof typed.entity_id !== 'string') {
    return null;
  }
  return {
    proposal_id: typed.proposal_id,
    entity_id: typed.entity_id,
    kind: typeof typed.kind === 'string' ? typed.kind : '',
    status: typeof typed.status === 'string' ? typed.status : '',
    source_revision: typeof typed.source_revision === 'string' ? typed.source_revision : '',
    reason: typeof typed.reason === 'string' ? typed.reason : '',
    changed_fields: Array.isArray(typed.changed_fields) ? typed.changed_fields.map(String) : [],
    new_attribute_suggestions:
      typeof typed.new_attribute_suggestions === 'number' ? typed.new_attribute_suggestions : 0,
    applyable: typed.applyable === true,
    created_at: typeof typed.created_at === 'string' ? typed.created_at : '',
    updated_at: typeof typed.updated_at === 'string' ? typed.updated_at : '',
  };
}

export function candidatePreviewOf(payload: unknown): MaterialCandidatePreview | null {
  const typed = payload as Partial<MaterialCandidatePreview> | null;
  if (!typed || typeof typed.proposal_id !== 'string' || typeof typed.preview_hash !== 'string') {
    return null;
  }
  if (typeof typed.entity_revision !== 'string' || !typed.entity_revision || !typed.preview_hash) return null;
  const { fields, selected_paths: paths, new_attribute_suggestions: suggestions } = typed;
  if (!Array.isArray(fields) || !fields.every((field) =>
    typeof field?.path === 'string' && field.path && typeof field.label === 'string'
    && 'after' in field && 'before' in field)) return null;
  const visible = new Set(fields.map((field) => field.path));
  if (visible.size !== fields.length || !Array.isArray(paths)
    || paths.some((path) => !visible.has(path)) || new Set(paths).size !== paths.length) return null;
  if (suggestions !== undefined && (!Array.isArray(suggestions) || suggestions.some((item) =>
    typeof item?.name !== 'string' || (item.note != null && typeof item.note !== 'string')))) return null;
  return {
    proposal_id: typed.proposal_id,
    entity_id: typeof typed.entity_id === 'string' ? typed.entity_id : '',
    status: typeof typed.status === 'string' ? typed.status : '',
    source_revision: typeof typed.source_revision === 'string' ? typed.source_revision : '',
    entity_revision: typed.entity_revision,
    updated_at: typeof typed.updated_at === 'string' ? typed.updated_at : '',
    preview_hash: typed.preview_hash,
    available_paths: Array.isArray(typed.available_paths) ? typed.available_paths.map(String) : [],
    selected_paths: paths,
    fields,
    requested: (typed.requested ?? {}) as Record<string, unknown>,
    new_attribute_suggestions: suggestions ?? [],
    suggestions_state: typeof typed.suggestions_state === 'string' ? typed.suggestions_state : '',
    applyable: typed.applyable === true,
    blocked_reason: typeof typed.blocked_reason === 'string' ? typed.blocked_reason : null,
  };
}
