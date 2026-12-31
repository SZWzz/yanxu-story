import type { AgentArtifactRow } from '../../services/agent';

export function isDraftArtifact(row: AgentArtifactRow): boolean {
  return !row.incomplete && ['draft', 'chapter_continuation', 'passage_rewrite'].includes(row.kind);
}

export function isReviewableDraft(row: AgentArtifactRow): boolean {
  return row.status === 'staged' && isDraftArtifact(row);
}
