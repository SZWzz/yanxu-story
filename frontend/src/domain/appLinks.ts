/**
 * Controlled inline app links (`yanxu://...`).
 *
 * The model may only quote a link returned by a tool. This parser is the single
 * frontend gate: unknown routes, query keys, duplicate keys, empty values,
 * project identifiers, traversal, fragments, userinfo and overlong values all
 * return `null` so the renderer can degrade the anchor to plain text.
 */

export const APP_LINK_SCHEME = 'yanxu:';
export const PREVIEW_APP_HREF = '#app';

const APP_LINK_PREFIX = 'yanxu://';
const APP_LINK_MAX_LENGTH = 256;
const APP_LINK_ID_RE = /^[A-Za-z0-9_.:-]{1,128}$/;

export type DeliveryIssueCode =
  | 'no_chapters'
  | 'chapter_not_completed'
  | 'chapter_content_missing'
  | 'stale_result'
  | 'blocking_finding';

const DELIVERY_ISSUE_CODES = new Set<string>([
  'no_chapters',
  'chapter_not_completed',
  'chapter_content_missing',
  'stale_result',
  'blocking_finding',
]);

export type AppLinkTarget =
  | { kind: 'version-proposals'; proposalId?: string }
  | { kind: 'blueprint-book'; reviewId?: string }
  | { kind: 'blueprint-chapter'; chapterId: string; tab: 'plan' | 'workflow'; stage?: 'drafting' | 'continuity' | 'review'; reviewId?: string }
  | { kind: 'plot'; chapterId: string; graphId?: string; nodeId?: string; batch?: boolean }
  | { kind: 'delivery'; chapterId?: string; issue?: DeliveryIssueCode }
  // Entity targets and draft review are author controls. Neither is a model-authored URL.
  | { kind: 'story-entity'; entityId: string }
  | { kind: 'conversation'; sessionId: string; turnId?: string; artifactId?: string; openDraft?: boolean };

export function isAppLinkId(value: unknown): value is string {
  return typeof value === 'string' && value !== '.' && !value.includes('..') && APP_LINK_ID_RE.test(value);
}

function safeId(value: string): string | null {
  return isAppLinkId(value) ? value : null;
}

function parseQuery(query: string): Map<string, string> | null {
  if (query === '') return null;
  const pairs = query.split('&');
  const parsed = new Map<string, string>();
  for (const pair of pairs) {
    const separator = pair.indexOf('=');
    if (separator <= 0 || separator === pair.length - 1) return null;
    const key = pair.slice(0, separator);
    const value = pair.slice(separator + 1);
    if (parsed.has(key)) return null;
    if (value === '') return null;
    parsed.set(key, value);
  }
  return parsed;
}

export function parseAppLink(raw: string): AppLinkTarget | null {
  if (typeof raw !== 'string') return null;
  if (raw.length === 0 || raw.length > APP_LINK_MAX_LENGTH) return null;
  if (!raw.startsWith(APP_LINK_PREFIX)) return null;
  if (/[\s\u0000-\u001f\u007f]/.test(raw)) return null;
  if (raw.includes('#') || raw.includes('\\') || raw.includes('..') || raw.includes('@')) return null;
  if (raw.toLowerCase().includes('%2f') || raw.toLowerCase().includes('%5c')) return null;

  const rest = raw.slice(APP_LINK_PREFIX.length);
  const queryIndex = rest.indexOf('?');
  const pathPart = queryIndex === -1 ? rest : rest.slice(0, queryIndex);
  const queryPart = queryIndex === -1 ? null : rest.slice(queryIndex + 1);
  if (pathPart === '' || pathPart.endsWith('/')) return null;
  const segments = pathPart.split('/');
  if (segments.some((segment) => segment === '')) return null;

  const query = queryPart === null ? new Map<string, string>() : parseQuery(queryPart);
  if (query === null) return null;

  if (segments.length === 2 && segments[0] === 'version' && segments[1] === 'proposals') {
    if ([...query.keys()].some((key) => key !== 'proposal')) return null;
    const proposalId = query.get('proposal');
    if (proposalId !== undefined) {
      const safe = safeId(proposalId);
      if (safe === null) return null;
      return { kind: 'version-proposals', proposalId: safe };
    }
    return { kind: 'version-proposals' };
  }

  if (segments.length === 2 && segments[0] === 'blueprint' && segments[1] === 'book') {
    if (query.size > 0) return null;
    return { kind: 'blueprint-book' };
  }

  if (segments.length === 3 && segments[0] === 'plot' && segments[1] === 'chapter') {
    const chapterId = safeId(segments[2]);
    if (!chapterId || [...query.keys()].some(k => k !== 'graph' && k !== 'node')) return null;
    const graphId = query.get('graph');
    const nodeId = query.get('node');
    if ((graphId !== undefined && !safeId(graphId)) || (nodeId !== undefined && (!graphId || !safeId(nodeId)))) return null;
    return { kind: 'plot', chapterId, ...(graphId && { graphId }), ...(nodeId && { nodeId }) };
  }

  if (segments.length === 3 && segments[0] === 'blueprint' && segments[1] === 'chapter') {
    const chapterId = safeId(segments[2]);
    if (chapterId === null) return null;
    const tab = query.get('tab') ?? 'plan';
    if ([...query.keys()].some((key) => key !== 'tab')) return null;
    if (tab !== 'plan' && tab !== 'workflow') return null;
    return { kind: 'blueprint-chapter', chapterId, tab };
  }

  if (segments.length === 1 && segments[0] === 'delivery') {
    if ([...query.keys()].some((key) => key !== 'chapter' && key !== 'issue')) return null;
    const chapterRaw = query.get('chapter');
    const issueRaw = query.get('issue');
    let chapterId: string | undefined;
    if (chapterRaw !== undefined) {
      const safe = safeId(chapterRaw);
      if (safe === null) return null;
      chapterId = safe;
    }
    if (issueRaw !== undefined && !DELIVERY_ISSUE_CODES.has(issueRaw)) return null;
    return {
      kind: 'delivery',
      ...(chapterId !== undefined ? { chapterId } : {}),
      ...(issueRaw !== undefined ? { issue: issueRaw as DeliveryIssueCode } : {}),
    };
  }

  if (segments.length === 2 && segments[0] === 'conversation') {
    if (query.size > 0) return null;
    const sessionId = safeId(segments[1]);
    if (sessionId === null) return null;
    return { kind: 'conversation', sessionId };
  }

  return null;
}

export function formatAppLink(target: AppLinkTarget): string {
  switch (target.kind) {
    case 'story-entity':
      return '';
    case 'version-proposals': {
      if (target.proposalId === undefined) return 'yanxu://version/proposals';
      const proposalId = safeId(target.proposalId);
      return proposalId === null ? '' : `yanxu://version/proposals?proposal=${proposalId}`;
    }
    case 'blueprint-book':
      return 'yanxu://blueprint/book';
    case 'plot': {
      const { chapterId, graphId, nodeId } = target;
      if (!safeId(chapterId) || (graphId !== undefined && !safeId(graphId)) || (nodeId !== undefined && (!graphId || !safeId(nodeId)))) return '';
      const link = 'yanxu://plot/chapter/' + chapterId + (graphId ? '?graph=' + graphId : '') + (nodeId ? '&node=' + nodeId : '');
      return link.length <= APP_LINK_MAX_LENGTH ? link : '';
    }
    case 'blueprint-chapter': {
      const chapterId = safeId(target.chapterId);
      if (chapterId === null) return '';
      const base = `yanxu://blueprint/chapter/${chapterId}`;
      return target.tab === 'workflow' ? `${base}?tab=workflow` : base;
    }
    case 'delivery': {
      const query: string[] = [];
      if (target.chapterId !== undefined) {
        const chapterId = safeId(target.chapterId);
        if (chapterId === null) return '';
        query.push(`chapter=${chapterId}`);
      }
      if (target.issue !== undefined) {
        if (!DELIVERY_ISSUE_CODES.has(target.issue)) return '';
        query.push(`issue=${target.issue}`);
      }
      return query.length > 0 ? `yanxu://delivery?${query.join('&')}` : 'yanxu://delivery';
    }
    case 'conversation': {
      const sessionId = safeId(target.sessionId);
      return sessionId === null ? '' : `yanxu://conversation/${sessionId}`;
    }
  }
}
