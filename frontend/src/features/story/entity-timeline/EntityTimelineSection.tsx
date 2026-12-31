import { authorErrorDetail } from '../../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';
import { Disclosure } from '@heroui/react';

import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { Button } from '../../../components/ui/Button';
import {
  fetchEntityTimeline,
  fetchStoryPositions,
  type StoryEntityTimelineProjection,
  type StoryPositionRow,
  type StoryRelationTypeOption,
  type StoryEntityRow,
} from '../../../services/story';
import { storyRelationTypeLabel } from '../storyLabels';
import { presentEvidenceList } from './evidencePresentation';

type LoadState<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ready'; value: T; hasMore?: boolean }
  | { kind: 'failed'; detail: string };

function resultMessage(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unauthorized') return '登录状态已失效，暂时无法读取。';
  if (result.kind === 'not-found') return '资料或故事位置已不存在，请刷新后重试。';
  if (result.kind === 'refused') return result.message ?? '暂时无法查看这个时间点的资料。';
  if (result.kind === 'failed') return authorErrorDetail(result.detail ?? '读取失败。');
  return '读取失败。';
}

function occurrenceLabel(value: string | null | undefined): string {
  if (value === 'planned') return '计划中';
  if (value === 'occurred') return '已发生';
  return '未确定';
}

function relationshipStatusLabel(status: string): string {
  if (status === 'active') return '持续';
  if (status === 'ended') return '已结束';
  if (status === 'disputed') return '存在争议';
  return '状态未知';
}

function positionReasonLabel(reason: string): string {
  if (reason === 'position has no story order') return '还没有为这个时间点指定顺序';
  if (reason === 'no episode covers this position') return '没有阶段覆盖此位置';
  if (reason === 'several episodes cover this position with different statuses') return '多个阶段覆盖此位置，状态不同';
  return reason;
}

function EvidenceRows({
  values,
  onOpenSource,
}: {
  values: unknown[];
  onOpenSource: (path: string) => void;
}) {
  const rows = presentEvidenceList(values);
  if (!rows.length) return <p className="mt-1 text-meta text-ink-3">暂无登记的原文证据。</p>;
  return (
    <ul className="mt-1 space-y-1 text-meta text-ink-2">
      {rows.map((row, index) => (
        <li key={`${row.display}:${index}`} className="break-words">
          <span>{row.display}</span>
          {row.openPath ? (
            <button
              type="button"
              className="ml-2 text-accent-ink underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              onClick={() => onOpenSource(row.openPath!)}
            >
              打开来源
            </button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

export function EntityTimelineSection({
  projectId,
  entity,
  relationTypes,
  namesById,
  refreshToken,
  onOpenSource,
}: {
  projectId: string;
  entity: StoryEntityRow;
  relationTypes: StoryRelationTypeOption[];
  namesById: ReadonlyMap<string, string>;
  refreshToken: number;
  onOpenSource: (path: string) => void;
}) {
  const positionsRequest = useRef(0);
  const timelineRequest = useRef(0);
  const [positions, setPositions] = useState<LoadState<StoryPositionRow[]>>({ kind: 'loading' });
  const [selectedPositionId, setSelectedPositionId] = useState('');
  const [timeline, setTimeline] = useState<LoadState<StoryEntityTimelineProjection>>({ kind: 'idle' });
  const [loadingMore, setLoadingMore] = useState(false);
  const [positionsPageError, setPositionsPageError] = useState<string | null>(null);

  useEffect(() => {
    const request = ++positionsRequest.current;
    timelineRequest.current += 1;
    setPositions({ kind: 'loading' });
    setSelectedPositionId('');
    setTimeline({ kind: 'idle' });
    setLoadingMore(false);
    setPositionsPageError(null);
    void fetchStoryPositions(projectId, { limit: 50, offset: 0 }).then((result) => {
      if (positionsRequest.current !== request) return;
      if (result.kind === 'ok') setPositions({ kind: 'ready', value: result.positions, hasMore: result.hasMore });
      else setPositions({ kind: 'failed', detail: resultMessage(result) });
    }).catch((error: unknown) => {
      if (positionsRequest.current === request) {
        setPositions({ kind: 'failed', detail: error instanceof Error ? error.message : '请求失败。' });
      }
    });
    return () => {
      positionsRequest.current += 1;
      timelineRequest.current += 1;
    };
  }, [projectId, entity.id, refreshToken]);

  useEffect(() => {
    if (!selectedPositionId) {
      setTimeline({ kind: 'idle' });
      return;
    }
    const request = ++timelineRequest.current;
    setTimeline({ kind: 'loading' });
    void fetchEntityTimeline(projectId, entity.id, selectedPositionId).then((result) => {
      if (timelineRequest.current !== request) return;
      if (result.kind === 'ok') setTimeline({ kind: 'ready', value: result.timeline });
      else setTimeline({ kind: 'failed', detail: resultMessage(result) });
    }).catch((error: unknown) => {
      if (timelineRequest.current === request) {
        setTimeline({ kind: 'failed', detail: error instanceof Error ? error.message : '请求失败。' });
      }
    });
  }, [projectId, entity.id, selectedPositionId]);

  const loadMorePositions = async () => {
    if (positions.kind !== 'ready' || loadingMore) return;
    setLoadingMore(true);
    setPositionsPageError(null);
    try {
      const result = await fetchStoryPositions(projectId, { limit: 50, offset: positions.value.length });
      if (result.kind !== 'ok') {
        setPositionsPageError(resultMessage(result));
        return;
      }
      setPositions((current) => current.kind === 'ready'
        ? {
          kind: 'ready',
          value: [...current.value, ...result.positions.filter((row) => !current.value.some((item) => item.id === row.id))],
          hasMore: result.hasMore,
        }
        : current);
    } catch (error) {
      setPositionsPageError(error instanceof Error ? error.message : '请求失败。');
    } finally {
      setLoadingMore(false);
    }
  };

  const positionOptions = positions.kind === 'ready' ? positions.value : [];
  const selected = timeline.kind === 'ready' ? timeline.value : null;

  return (
    <section aria-label="故事时点与资料依据" className="border-t border-line py-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="min-w-0 flex-1 font-medium">故事时点与资料依据</h3>
        <ProjectSelect
          className="min-w-0 max-w-full sm:min-w-56"
          label="查看时点"
          ariaLabel="查看故事时点"
          value={selectedPositionId || null}
          placeholder="选择故事位置"
          options={positionOptions.map((position) => ({
            id: position.id,
            label: `${position.label}${position.ordinal === null ? ' · 顺序待定' : ` · 顺序 ${position.ordinal}`}`,
          }))}
          disabled={positions.kind !== 'ready' || positionOptions.length === 0}
          onChange={(next) => setSelectedPositionId(next ?? '')}
        />
      </div>

      {positions.kind === 'loading' ? <p role="status" className="mt-2 text-ui text-ink-3">正在读取故事位置…</p> : null}
      {positions.kind === 'failed' ? <p role="alert" className="mt-2 text-ui text-red">故事位置读不到：{authorErrorDetail(positions.detail)}</p> : null}
      {positions.kind === 'ready' && positionOptions.length === 0 ? (
        <p className="mt-2 text-ui text-ink-3">还没有故事位置；登记位置后可查看资料在不同阶段的状态。</p>
      ) : null}
      {positions.kind === 'ready' && positionOptions.length > 0 && positions.hasMore ? (
        <Button size="xs" variant="quiet" className="mt-1" disabled={loadingMore} onClick={() => void loadMorePositions()}>
          {loadingMore ? '正在读取更多位置…' : '加载更多故事位置'}
        </Button>
      ) : null}
      {positionsPageError ? <p role="alert" className="mt-1 text-meta text-red">后续故事位置读不到：{positionsPageError}</p> : null}
      {selectedPositionId && timeline.kind === 'loading' ? <p role="status" className="mt-2 text-ui text-ink-3">正在组合此时点的关系、事件和依据…</p> : null}
      {selectedPositionId && timeline.kind === 'failed' ? <p role="alert" className="mt-2 text-ui text-red">时点资料读不到：{authorErrorDetail(timeline.detail)}</p> : null}
      {positions.kind === 'ready' && positionOptions.length > 0 && !selectedPositionId ? (
        <p className="mt-2 text-ui text-ink-3">选择故事位置查看此时点的关系、事件与依据；不按章节顺序推断。</p>
      ) : null}

      {selected ? (
        <div className="mt-3 grid gap-3 2xl:grid-cols-2">
          <p className="text-meta text-ink-3 2xl:col-span-2">
            {selected.position.chapter
              ? `对应章节：${selected.position.chapter.title} · ${selected.position.label}`
              : `故事位置：${selected.position.label}`}
            {selected.position.ordinal === null ? ' · 故事顺序尚未登记' : ` · 指定顺序 ${selected.position.ordinal}`}
          </p>

          <section aria-label="此时点的人物与设定状态" className="min-w-0 rounded-chip border border-line bg-surface p-2 2xl:col-span-2">
            <h4 className="text-ui font-medium">字段状态</h4>
            <p className="mt-1 text-meta text-ink-3">只显示有明确时点依据的值。</p>
            {selected.entity_state?.fields.length ? (
              <dl className="mt-2 grid gap-2 sm:grid-cols-2">
                {selected.entity_state.fields.map((field) => {
                  const display = (value: unknown) => value === null || value === undefined
                    ? '未设置'
                    : typeof value === 'string' ? value : JSON.stringify(value);
                  const valueText = field.status === 'known'
                    ? display(field.value)
                    : field.status === 'conflict'
                      ? '多条变化之间没有明确先后，无法判定'
                      : field.status === 'unanchored'
                        ? `当前值：${display(field.current_value)}（尚未锚定到故事时点）`
                        : field.status === 'unknown' && field.changes.length > 0
                          ? '已有变化记录，但与此位置的先后尚未确定'
                        : '没有足够的时点记录';
                  return (
                    <div key={`${field.field_kind}:${field.field_id}`} className="min-w-0 rounded-control border border-line bg-inset px-2 py-1.5">
                      <dt className="truncate text-meta text-ink-3">{field.label}</dt>
                      <dd className="mt-1 break-words text-ui">{valueText}</dd>
                    </div>
                  );
                })}
              </dl>
            ) : <p className="mt-2 text-meta text-ink-3">这个资料还没有字段时点记录。</p>}
          </section>

          <section aria-label="此时点的关系" className="min-w-0 rounded-chip border border-line bg-surface p-2">
            <h4 className="text-ui font-medium">关系阶段（{selected.coverage.relationship_count}）</h4>
            {selected.relationships.length ? (
              <ul className="mt-2 space-y-2">
                {selected.relationships.map((row) => {
                  const otherId = row.relationship.source_entity_id === entity.id
                    ? row.relationship.target_entity_id
                    : row.relationship.source_entity_id;
                  return (
                    <li key={row.relationship.id} className="min-w-0 border-t border-line pt-2 first:border-0 first:pt-0">
                      <p className="break-words text-ui">
                        <span className="font-medium">{storyRelationTypeLabel(row.relationship.relation_type, relationTypes)}</span>
                        {' · '}{namesById.get(otherId) ?? otherId}
                      </p>
                      <p className="mt-1 text-meta text-ink-3">
                        {relationshipStatusLabel(row.at_position.status)}
                        {row.at_position.occurrence ? ` · ${occurrenceLabel(row.at_position.occurrence)}` : ''}
                        {row.at_position.reason ? ` · ${positionReasonLabel(row.at_position.reason)}` : ''}
                      </p>
                      {(row.at_position.candidates.length
                        ? row.at_position.candidates
                        : row.at_position.episode ? [row.at_position.episode] : []
                      ).map((episode) => (
                        <div key={episode.id} className="mt-1 rounded-chip border border-line bg-inset p-1.5">
                          <p className="text-meta text-ink-3">
                            {relationshipStatusLabel(episode.status)} · {occurrenceLabel(episode.occurrence)}
                          </p>
                          <EvidenceRows values={episode.evidence} onOpenSource={onOpenSource} />
                        </div>
                      ))}
                      {row.at_position.status === 'disputed' ? <p className="mt-1 text-meta text-orange">有 {row.at_position.candidates.length} 个重叠候选，暂不替作者选择。</p> : null}
                      {row.episodes_truncated ? <p className="mt-1 text-meta text-ink-3">该关系的阶段记录过多，当前只显示前 50 条。</p> : null}
                    </li>
                  );
                })}
              </ul>
            ) : <p className="mt-1 text-meta text-ink-3">暂无已登记关系。</p>}
          </section>

          <section aria-label="此时点的事件" className="min-w-0 rounded-chip border border-line bg-surface p-2">
            <h4 className="text-ui font-medium">关联事件（{selected.coverage.event_count}）</h4>
            {selected.events.length ? (
              <ul className="mt-2 space-y-2">
                {selected.events.map((row) => (
                  <li key={row.event.id} className="min-w-0 border-t border-line pt-2 first:border-0 first:pt-0">
                    <p className="break-words text-ui font-medium">{row.event.title}</p>
                    <p className="mt-1 text-meta text-ink-3">
                      {occurrenceLabel(row.event.occurrence)}
                      {row.storyline_refs.length ? ` · ${row.storyline_refs.map((ref) => ref.thread_title).join('、')}` : ''}
                    </p>
                    {row.event.summary ? <p className="mt-1 break-words text-ui text-ink-2">{row.event.summary}</p> : null}
                    <EvidenceRows values={row.event.evidence} onOpenSource={onOpenSource} />
                    {row.storyline_refs.some((ref) => ref.evidence.length) ? (
                      <Disclosure className="mt-1 text-meta">
                        <Disclosure.Heading>
                          <Disclosure.Trigger className="flex items-center gap-1 rounded-control text-ink-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                            故事线节点依据
                            <Disclosure.Indicator />
                          </Disclosure.Trigger>
                        </Disclosure.Heading>
                        <Disclosure.Content>
                          <Disclosure.Body className="motion-reduce:transition-none">
                            {row.storyline_refs.filter((ref) => ref.evidence.length).map((ref) => (
                              <EvidenceRows key={ref.node_id} values={ref.evidence} onOpenSource={onOpenSource} />
                            ))}
                          </Disclosure.Body>
                        </Disclosure.Content>
                      </Disclosure>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : <p className="mt-1 text-meta text-ink-3">此位置还没有关联事件。</p>}
          </section>

          {selected.unplaced_relationships.length ? (
            <section aria-label="未标时点的关系" className="min-w-0 rounded-chip border border-line bg-inset p-2">
              <h4 className="text-ui font-medium">未标时点的关系（{selected.coverage.unplaced_relationship_count}）</h4>
              <ul className="mt-1 space-y-2">
                {selected.unplaced_relationships.map((row) => (
                  <li key={row.relationship.id} className="text-ui">
                    {storyRelationTypeLabel(row.relationship.relation_type, relationTypes)}{' · '}
                    {namesById.get(row.relationship.source_entity_id === entity.id ? row.relationship.target_entity_id : row.relationship.source_entity_id)
                      ?? (row.relationship.source_entity_id === entity.id ? row.relationship.target_entity_id : row.relationship.source_entity_id)}
                    {row.episodes.map((episode) => <EvidenceRows key={episode.id} values={episode.evidence} onOpenSource={onOpenSource} />)}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {selected.untimed_events.length ? (
            <section aria-label="未标时点的事件" className="min-w-0 rounded-chip border border-line bg-inset p-2">
              <h4 className="text-ui font-medium">未标时点的事件（{selected.coverage.untimed_event_count}）</h4>
              <ul className="mt-1 space-y-2">
                {selected.untimed_events.map((row) => (
                  <li key={row.event.id} className="text-ui">
                    <span className="font-medium">{row.event.title}</span> · {occurrenceLabel(row.event.occurrence)}
                    <EvidenceRows values={row.event.evidence} onOpenSource={onOpenSource} />
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <section aria-label="未标时点的相关事实" className="min-w-0 rounded-chip border border-line bg-inset p-2 2xl:col-span-2">
            <h4 className="text-ui font-medium">未标时点的相关事实（{selected.coverage.fact_count}）</h4>
            {selected.untimed_facts.length ? (
              <ul className="mt-1 grid min-w-0 gap-2 sm:grid-cols-2">
                {selected.untimed_facts.map((fact) => (
                  <li key={fact.id} className="min-w-0 break-words text-ui">
                    {namesById.get(fact.subject_entity_id) ?? fact.subject_entity_id} {fact.predicate}{' '}
                    {fact.object_entity_id ? namesById.get(fact.object_entity_id) ?? fact.object_entity_id : fact.object_value}
                    <EvidenceRows values={fact.evidence} onOpenSource={onOpenSource} />
                  </li>
                ))}
              </ul>
            ) : <p className="mt-1 text-meta text-ink-3">没有登记相关事实；事实当前没有直接绑定故事位置。</p>}
          </section>

          {Object.values(selected.coverage.truncated).some(Boolean) ? (
            <p role="status" className="text-meta text-orange 2xl:col-span-2">部分列表达到读取上限，当前时点视图可能不完整。</p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
