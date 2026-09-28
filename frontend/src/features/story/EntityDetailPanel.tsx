import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { StoryGraphPanel } from './StoryGraphPanel';
import {
  fetchFacts,
  fetchRelationshipEpisodes,
  fetchRelationships,
  fetchStoryPositions,
  type StoryEntityRow,
  type StoryFactRow,
  type StoryPositionRow,
  type StoryRelationshipRow,
  type StoryRelationshipEpisodeRow,
} from '../../services/story';

type Listing<T> = { kind: 'loading' } | { kind: 'ok'; rows: T[] } | { kind: 'failed'; detail: string };

function failureText(result: { kind: string; detail?: string }) {
  if (result.kind === 'unauthorized') return '登录状态已失效';
  return result.detail || '读取失败';
}

function evidenceText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return '';
  const item = value as Record<string, unknown>;
  return [item.source, item.locator, item.quote]
    .filter((part): part is string => typeof part === 'string' && Boolean(part.trim()))
    .join(' · ');
}

function EvidenceList({ items }: { items: unknown[] }) {
  const rows = items.map(evidenceText).filter(Boolean);
  if (rows.length === 0) return <p className="text-[12px] text-ink-3">暂无登记的原文证据。</p>;
  return (
    <ul className="mt-1 space-y-1 text-[12px] text-ink-2">
      {rows.map((row, index) => <li key={`${index}:${row}`} className="break-words">{row}</li>)}
    </ul>
  );
}

function RelationshipPhases({ projectId, relationshipId, refreshToken }: { projectId: string; relationshipId: string; refreshToken: number }) {
  const [expanded, setExpanded] = useState(false);
  const [episodes, setEpisodes] = useState<Listing<StoryRelationshipEpisodeRow> | { kind: 'idle' }>({ kind: 'idle' });
  const [positions, setPositions] = useState<StoryPositionRow[] | null>(null);
  const [positionError, setPositionError] = useState<string | null>(null);

  useEffect(() => {
    setExpanded(false);
    setEpisodes({ kind: 'idle' });
    setPositions(null);
    setPositionError(null);
  }, [projectId, relationshipId, refreshToken]);

  const toggle = () => {
    const next = !expanded;
    setExpanded(next);
    if (!next || episodes.kind !== 'idle') return;
    setEpisodes({ kind: 'loading' });
    void Promise.all([
      fetchRelationshipEpisodes(projectId, relationshipId),
      fetchStoryPositions(projectId),
    ]).then(([episodeResult, positionResult]) => {
      setEpisodes(
        episodeResult.kind === 'ok'
          ? { kind: 'ok', rows: episodeResult.episodes }
          : { kind: 'failed', detail: failureText(episodeResult) },
      );
      if (positionResult.kind === 'ok') {
        setPositions(positionResult.positions);
      } else {
        setPositions([]);
        setPositionError(failureText(positionResult));
      }
    });
  };

  const positionsById = new Map((positions ?? []).map((position) => [position.id, position.label]));
  const positionLabel = (id: string) => positionsById.get(id) ?? `未读到位置（${id}）`;

  return (
    <div className="mt-2">
      <Button
        size="xs"
        variant="quiet"
        aria-expanded={expanded}
        aria-controls={`relationship-phases-${relationshipId}`}
        onClick={toggle}
      >
        {expanded ? '收起故事阶段' : '查看故事阶段'}
      </Button>
      <div id={`relationship-phases-${relationshipId}`} hidden={!expanded} className="mt-2">
        {episodes.kind === 'loading' ? <p role="status" className="text-[12px] text-ink-3">读取故事阶段中…</p> : null}
        {episodes.kind === 'failed' ? <p role="status" className="text-[12px] text-red">阶段读不到：{episodes.detail}</p> : null}
        {episodes.kind === 'ok' && episodes.rows.length === 0 ? (
          <p className="text-[12px] text-ink-3">还没有登记阶段。</p>
        ) : null}
        {positionError ? <p role="status" className="text-[12px] text-ink-3">故事位置标签读不到：{positionError}</p> : null}
        {episodes.kind === 'ok' ? (
          <ul className="space-y-2">
            {episodes.rows.map((episode) => (
              <li key={episode.id} className="rounded-md border border-line bg-surface p-2">
                <p className="font-medium">{episode.status} · {episode.occurrence === 'planned' ? '计划中' : '已发生'}</p>
                <p className="mt-1 break-words text-[11px] text-ink-3">
                  故事位置（故事内顺序）：{episode.start_position_id ? positionLabel(episode.start_position_id) : '起点未标'}
                  {' → '}{episode.end_position_id ? positionLabel(episode.end_position_id) : '未标终点（持续）'}
                </p>
                {episode.notes ? <p className="mt-1 break-words text-[12px] text-ink-2">{episode.notes}</p> : null}
                <EvidenceList items={episode.evidence} />
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  );
}

export function EntityDetailPanel({
  projectId,
  entity,
  namesById,
  sourcePath,
  refreshToken,
  onOpenSource,
  onOpenEntity,
  onBack,
}: {
  projectId: string;
  entity: StoryEntityRow;
  namesById: ReadonlyMap<string, string>;
  sourcePath: string | null;
  refreshToken: number;
  onOpenSource: (path: string) => void;
  onOpenEntity: (entityId: string) => void;
  onBack: () => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [relationships, setRelationships] = useState<Listing<StoryRelationshipRow>>({ kind: 'loading' });
  const [facts, setFacts] = useState<Listing<StoryFactRow>>({ kind: 'loading' });
  const [graphOpen, setGraphOpen] = useState(false);

  useEffect(() => {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      && window.matchMedia('(max-width: 767px)').matches) {
      headingRef.current?.focus({ preventScroll: true });
    }
  }, [entity.id]);

  useEffect(() => {
    let current = true;
    setRelationships({ kind: 'loading' });
    setFacts({ kind: 'loading' });
    void Promise.all([
      fetchRelationships(projectId, { entityId: entity.id }),
      fetchFacts(projectId, { entityId: entity.id }),
    ]).then(([relationshipResult, factResult]) => {
      if (!current) return;
      setRelationships(
        relationshipResult.kind === 'ok'
          ? { kind: 'ok', rows: relationshipResult.relationships }
          : { kind: 'failed', detail: failureText(relationshipResult) },
      );
      setFacts(
        factResult.kind === 'ok'
          ? { kind: 'ok', rows: factResult.facts }
          : { kind: 'failed', detail: failureText(factResult) },
      );
    });
    return () => { current = false; };
  }, [projectId, entity.id, refreshToken]);

  const otherEntityName = (relationship: StoryRelationshipRow) => {
    const otherId = relationship.source_entity_id === entity.id
      ? relationship.target_entity_id
      : relationship.source_entity_id;
    return namesById.get(otherId) ?? otherId;
  };

  return (
    <aside
      aria-label={`${entity.name}详情`}
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-lg border border-line bg-inset p-3"
      data-testid="story-entity-detail"
    >
      <header className="flex items-start gap-2 border-b border-line pb-2">
        <Button size="sm" variant="ghost" className="md:hidden" onClick={onBack}>
          返回人物与地点
        </Button>
        <div className="min-w-0 flex-1">
          <h2 ref={headingRef} tabIndex={-1} className="truncate text-[15px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" title={entity.name}>{entity.name}</h2>
          <p className="mt-1 break-words text-[12px] text-ink-2">{entity.summary || '暂无简介'}</p>
          <p className="mt-1 text-[11px] text-ink-3">{entity.kind} · {entity.status}</p>
        </div>
        {sourcePath ? (
          <Button size="sm" variant="ghost" className="shrink-0" onClick={() => onOpenSource(sourcePath)}>
            打开 {sourcePath}
          </Button>
        ) : <span className="shrink-0 text-[11px] text-ink-3">暂无对应文档</span>}
        <Button
          size="sm"
          variant="quiet"
          aria-expanded={graphOpen}
          aria-controls={`story-graph-${entity.id}`}
          onClick={() => setGraphOpen((open) => !open)}
        >
          {graphOpen ? '收起局部图' : '查看局部图'}
        </Button>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-auto py-3 text-[13px]">
        {graphOpen ? (
          <div id={`story-graph-${entity.id}`}>
            <StoryGraphPanel
              key={`${projectId}:${entity.id}`}
              projectId={projectId}
              initialFocus={{ id: entity.id, type: 'entity', label: entity.name }}
              onOpenEntity={onOpenEntity}
            />
          </div>
        ) : null}
        <section aria-label="关联人物与地点">
          <h3 className="font-medium">关联人物与地点</h3>
          {relationships.kind === 'loading' ? <p role="status" className="mt-1 text-[12px] text-ink-3">读取关系中…</p> : null}
          {relationships.kind === 'failed' ? <p role="status" className="mt-1 text-[12px] text-red">关系读不到：{relationships.detail}</p> : null}
          {relationships.kind === 'ok' && relationships.rows.length === 0 ? (
            <p className="mt-1 text-[12px] text-ink-3">还没有登记关联关系。</p>
          ) : null}
          {relationships.kind === 'ok' ? (
            <ul className="mt-1 space-y-2">
              {relationships.rows.map((row) => (
                <li key={row.id} className="rounded-md border border-line bg-surface p-2">
                  <p className="break-words">
                    <span className="font-medium">{otherEntityName(row)}</span>
                    <span className="mx-1 text-ink-2">· {row.relation_type}</span>
                    <span className="text-ink-3">{row.status}</span>
                  </p>
                  <EvidenceList items={row.evidence} />
                  <RelationshipPhases projectId={projectId} relationshipId={row.id} refreshToken={refreshToken} />
                </li>
              ))}
            </ul>
          ) : null}
        </section>

        <section aria-label="相关事实">
          <h3 className="font-medium">相关事实</h3>
          {facts.kind === 'loading' ? <p role="status" className="mt-1 text-[12px] text-ink-3">读取事实中…</p> : null}
          {facts.kind === 'failed' ? <p role="status" className="mt-1 text-[12px] text-red">事实读不到：{facts.detail}</p> : null}
          {facts.kind === 'ok' && facts.rows.length === 0 ? (
            <p className="mt-1 text-[12px] text-ink-3">还没有登记相关事实。</p>
          ) : null}
          {facts.kind === 'ok' ? (
            <ul className="mt-1 space-y-2">
              {facts.rows.map((row) => {
                const subject = namesById.get(row.subject_entity_id) ?? row.subject_entity_id;
                const object = row.object_entity_id
                  ? namesById.get(row.object_entity_id) ?? row.object_entity_id
                  : row.object_value || '（无对象）';
                return (
                  <li key={row.id} className="rounded-md border border-line bg-surface p-2">
                    <p className="break-words"><span className="font-medium">{subject}</span> {row.predicate} <span className="font-medium">{object}</span></p>
                    <p className="mt-1 text-[11px] text-ink-3">{row.status} · {row.confidence}</p>
                    <EvidenceList items={row.evidence} />
                  </li>
                );
              })}
            </ul>
          ) : null}
        </section>
      </div>
    </aside>
  );
}
