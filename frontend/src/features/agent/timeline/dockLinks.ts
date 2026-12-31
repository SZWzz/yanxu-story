import type { TurnView } from '../../../domain/agentStream';
import { isAppLinkId, parseAppLink, type AppLinkTarget } from '../../../domain/appLinks';
import { resolveProjectPath } from '../../../domain/preview';
import { displayValue, recordValue, type ExecutionCall } from './eventProjection';

type DockLink = { label: string } & ({ target: AppLinkTarget } | { path: string });
const ENTITY_KINDS = new Set(['character', 'place', 'world', 'world_rule', 'entity']);

function diagnosticPath(value: unknown): string | null {
  if (typeof value !== 'string' || !/\.md$/i.test(value) || /[:?#%\x00-\x1f]/.test(value)) return null;
  const resolved = resolveProjectPath('', value);
  return resolved.ok && resolved.path === value && !value.split('/').some(part => part.startsWith('.')) ? value : null;
}

/** Only author-selected references and successful structured reads can offer a destination. */
export function extractTurnDockLinks(projectId: string, turn: TurnView, calls: readonly ExecutionCall[]): DockLink[] {
  if (turn.outcome !== 'succeeded' || !turn.assistantText || turn.context?.trigger === 'subagent_wakeup') return [];
  if (turn.context?.project_id !== undefined && turn.context.project_id !== projectId) return [];
  const links = new Map<string, DockLink>();
  const chapters = new Map<string, string>();
  const reviews = new Set<string>();
  const addEntity = (id: unknown, name: unknown) => {
    const label = displayValue(name, 80);
    if (!isAppLinkId(id) || !label || links.has('entity:' + id)) return;
    links.set('entity:' + id, { label: '查看资料 · ' + label, target: { kind: 'story-entity', entityId: id } });
  };
  const addReview = (row: Record<string, unknown>, link: unknown) => {
    const target = typeof link === 'string' && parseAppLink(link);
    if (row.project_id !== projectId || !target || target.kind !== 'blueprint-chapter' ||
        target.tab !== 'workflow' || target.chapterId !== row.chapter_id) return;
    reviews.add(target.chapterId);
  };
  const refs = turn.context?.mentioned_references;
  for (const item of Array.isArray(refs) ? refs : []) {
    const ref = recordValue(item);
    const source = ref.source_id;
    const label = displayValue(ref.label, 80);
    if (!label || typeof source !== 'string' || ref.selectable === false ||
        (ref.project_id !== undefined && ref.project_id !== projectId)) continue;
    if (ref.kind === 'chapter' && source.startsWith('chapter:')) {
      const chapterId = source.slice('chapter:'.length);
      if (isAppLinkId(chapterId)) chapters.set(chapterId, label);
    } else if (typeof ref.kind === 'string' && ENTITY_KINDS.has(ref.kind) && source.startsWith('entity:')) {
      addEntity(source.slice('entity:'.length), label);
    } else if (ref.kind === 'blueprint' && source === 'blueprint:book') {
      links.set(source, { label: '查看蓝图 · ' + label, target: { kind: 'blueprint-book' } });
    } else if (ref.kind === 'blueprint' && source.startsWith('blueprint:chapter:')) {
      const chapterId = source.slice('blueprint:chapter:'.length);
      if (isAppLinkId(chapterId)) links.set(source, {
        label: '查看蓝图 · ' + label, target: { kind: 'blueprint-chapter', chapterId, tab: 'plan' },
      });
    }
  }
  for (const call of calls) {
    if (call.status !== '已完成') continue;
    const result = recordValue(call.result);
    if (result.project_id !== projectId ||
        (result.withheld !== undefined && (!Array.isArray(result.withheld) || result.withheld.length))) continue;
    if (call.toolName === 'get_story_entity') {
      const entity = recordValue(result.entity);
      if (entity.project_id === projectId) addEntity(entity.id, entity.name);
    } else if (call.toolName === 'create_story_audit') {
      addReview(recordValue(result.audit), result.link);
    } else if (call.toolName === 'list_story_audits' && Array.isArray(result.audits)) {
      for (const row of result.audits) {
        const audit = recordValue(row);
        addReview(audit, audit.link);
      }
    } else if (call.toolName === 'list_story_diagnostics' && Array.isArray(result.diagnostics)) {
      for (const row of result.diagnostics) {
        const issue = recordValue(row);
        if (issue.code !== 'dangling_marker' || (issue.project_id !== undefined && issue.project_id !== projectId)) continue;
        const path = diagnosticPath(issue.path);
        if (path) links.set('document:' + path, { label: '检查失效标记 · ' + path, path });
      }
    }
  }
  // A single chapter is unambiguous. Never pick the first chapter of a multi-chapter check.
  const actions: DockLink[] = [];
  if (chapters.size === 1) {
    const [[chapterId, label]] = chapters;
    actions.push({ label: '查看剧情图 · ' + label, target: { kind: 'plot', chapterId } });
  }
  if (reviews.size === 1) {
    const [chapterId] = reviews;
    actions.push({ label: '查看章节审阅', target: { kind: 'blueprint-chapter', chapterId, tab: 'workflow', stage: 'review' } });
  }
  return [...actions, ...links.values()].slice(0, 4);
}
