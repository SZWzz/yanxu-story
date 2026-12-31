import { useEffect, useId, useMemo, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  fetchEntities,
  fetchEntity,
  fetchThreads,
  type StoryThreadRow,
} from '../../services/story';
import type { ChapterBlueprintContent } from './types';

function resolveEntityName(id: string, nameMap: ReadonlyMap<string, string>): string {
  const known = nameMap.get(id);
  if (known) return known;
  return /^ent_/.test(id) ? '未命名人物' : id;
}

function resolveThreadTitle(id: string, titleMap: ReadonlyMap<string, string>): string {
  const known = titleMap.get(id);
  if (known) return known;
  return /^thread_/.test(id) ? '未命名故事线' : id;
}

export function ChapterCastAndThreadsFields({
  projectId,
  content,
  actors = [],
  disabled,
  onChange,
}: {
  projectId?: string;
  content: ChapterBlueprintContent;
  actors?: ReadonlyArray<{ id: string; name: string }>;
  disabled?: boolean;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
  const castPickerId = useId();
  const threadPickerId = useId();
  const [castPickerOpen, setCastPickerOpen] = useState(false);
  const [threadPickerOpen, setThreadPickerOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<Array<{ id: string; name: string }>>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [resolvedActors, setResolvedActors] = useState<Record<string, string>>({});
  const [threads, setThreads] = useState<StoryThreadRow[]>([]);
  const [selectedThreadId, setSelectedThreadId] = useState('');
  const [threadNote, setThreadNote] = useState('');

  const actorNameMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const actor of actors) map.set(actor.id, actor.name);
    for (const actor of searchResults) map.set(actor.id, actor.name);
    for (const [id, name] of Object.entries(resolvedActors)) map.set(id, name);
    return map;
  }, [actors, searchResults, resolvedActors]);

  const threadTitleMap = useMemo(
    () => new Map(threads.map((row) => [row.id, row.title] as const)),
    [threads],
  );

  const mentionedIds = useMemo(
    () => (Array.isArray(content.mentioned_entity_ids) ? content.mentioned_entity_ids : []),
    [content.mentioned_entity_ids],
  );

  // Resolve any referenced character IDs not in the initial 60-item actor list.
  const missingActorIdsKey = useMemo(() => {
    const ids = new Set<string>();
    if (content.pov_entity_id) ids.add(content.pov_entity_id);
    for (const id of content.participant_entity_ids) ids.add(id);
    for (const id of mentionedIds) ids.add(id);
    return [...ids]
      .filter((id) => !actorNameMap.has(id))
      .sort()
      .join(',');
  }, [content.pov_entity_id, content.participant_entity_ids, mentionedIds, actorNameMap]);

  useEffect(() => {
    if (!projectId || !missingActorIdsKey || typeof fetchEntity !== 'function') return;
    let active = true;
    const ids = missingActorIdsKey.split(',').filter(Boolean);
    void Promise.all(
      ids.map(async (id) => {
        const res = await fetchEntity(projectId, id);
        return res.kind === 'ok' ? ([id, res.entity.name] as const) : null;
      }),
    )
      .then((pairs) => {
        if (!active) return;
        const patch: Record<string, string> = {};
        for (const pair of pairs) {
          if (pair) patch[pair[0]] = pair[1];
        }
        if (Object.keys(patch).length > 0) {
          setResolvedActors((prev) => ({ ...prev, ...patch }));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [projectId, missingActorIdsKey]);

  useEffect(() => {
    if (!projectId || typeof fetchThreads !== 'function') return;
    let active = true;
    void fetchThreads(projectId, { limit: 50 })
      .then((res) => {
        if (!active || res.kind !== 'ok') return;
        setThreads(res.threads);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [projectId]);

  const runSearch = async () => {
    if (!projectId || typeof fetchEntities !== 'function') return;
    setSearching(true);
    setSearchError(null);
    const res = await fetchEntities(projectId, {
      kind: 'character',
      q: searchQuery.trim() || undefined,
      limit: 60,
    }).catch(() => ({ kind: 'failed' as const, detail: '搜索失败' }));
    setSearching(false);
    if (res.kind !== 'ok') {
      setSearchError('人物检索失败，请稍后重试。');
      return;
    }
    setSearchResults(res.entities.map((row) => ({ id: row.id, name: row.name })));
  };

  const candidates = searchResults.length > 0 ? searchResults : actors;

  const setPov = (entityId: string | null) => {
    onChange({ ...content, pov_entity_id: entityId });
  };

  const addParticipant = (entityId: string) => {
    const alreadyParticipant = content.participant_entity_ids.includes(entityId);
    const isMentioned = mentionedIds.includes(entityId);
    if (alreadyParticipant && !isMentioned) return;
    const nextParticipants = alreadyParticipant
      ? content.participant_entity_ids
      : [...content.participant_entity_ids, entityId];
    const nextMentioned = mentionedIds.filter((id) => id !== entityId);
    onChange({
      ...content,
      participant_entity_ids: nextParticipants,
      ...(isMentioned ? { mentioned_entity_ids: nextMentioned.length > 0 ? nextMentioned : undefined } : {}),
    });
  };

  const removeParticipant = (entityId: string) => {
    onChange({
      ...content,
      participant_entity_ids: content.participant_entity_ids.filter((id) => id !== entityId),
    });
  };

  const addMentioned = (entityId: string) => {
    const alreadyMentioned = mentionedIds.includes(entityId);
    const isParticipant = content.participant_entity_ids.includes(entityId);
    if (alreadyMentioned && !isParticipant) return;
    const nextMentioned = alreadyMentioned ? mentionedIds : [...mentionedIds, entityId];
    const nextParticipants = isParticipant
      ? content.participant_entity_ids.filter((id) => id !== entityId)
      : content.participant_entity_ids;
    onChange({
      ...content,
      participant_entity_ids: nextParticipants,
      mentioned_entity_ids: nextMentioned,
    });
  };

  const removeMentioned = (entityId: string) => {
    const nextMentioned = mentionedIds.filter((id) => id !== entityId);
    onChange({
      ...content,
      mentioned_entity_ids: nextMentioned.length > 0 ? nextMentioned : undefined,
    });
  };

  const addThreadPlan = () => {
    const tid = selectedThreadId.trim();
    if (!tid) return;
    const note = threadNote.trim();
    const existing = content.thread_plans.find((plan) => plan.thread_id === tid);
    const nextPlans = existing
      ? content.thread_plans.map((plan) => (plan.thread_id === tid ? { ...plan, note } : plan))
      : [...content.thread_plans, { thread_id: tid, note }];
    onChange({ ...content, thread_plans: nextPlans });
    setSelectedThreadId('');
    setThreadNote('');
  };

  const updateThreadPlanNote = (index: number, note: string) => {
    onChange({
      ...content,
      thread_plans: content.thread_plans.map((plan, i) => (i === index ? { ...plan, note } : plan)),
    });
  };

  const removeThreadPlan = (index: number) => {
    onChange({
      ...content,
      thread_plans: content.thread_plans.filter((_, i) => i !== index),
    });
  };

  const hasAnyCast = Boolean(
    content.pov_entity_id
    || content.participant_entity_ids.length > 0
    || mentionedIds.length > 0,
  );

  return (
    <div className="grid gap-3">
      <section aria-label="视角与出场人物" className="grid gap-2">
        <div className="flex flex-wrap items-center gap-2 text-meta">
          <span className="shrink-0 font-medium text-ink-2">人物</span>
          {hasAnyCast && (
            <>
              {content.pov_entity_id ? (
                <span className="inline-flex items-center gap-1 rounded-chip bg-accent-tint px-2 py-0.5 text-accent-ink">
                  视角：{resolveEntityName(content.pov_entity_id, actorNameMap)}
                  <button
                    type="button"
                    aria-label="清除视角人物"
                    disabled={disabled}
                    className="ml-1 text-meta hover:underline"
                    onClick={() => setPov(null)}
                  >
                    ×
                  </button>
                </span>
              ) : null}
              {content.participant_entity_ids.map((id) => {
                const name = resolveEntityName(id, actorNameMap);
                return (
                  <span
                    key={id}
                    className="inline-flex items-center gap-1 rounded-chip border border-line bg-inset px-2 py-0.5 text-ink"
                  >
                    {name}
                    <button
                      type="button"
                      aria-label={`移除出场人物：${name}`}
                      disabled={disabled}
                      className="ml-1 text-ink-3 hover:text-red"
                      onClick={() => removeParticipant(id)}
                    >
                      ×
                    </button>
                  </span>
                );
              })}
              {mentionedIds.map((id) => {
                const name = resolveEntityName(id, actorNameMap);
                return (
                  <span
                    key={id}
                    className="inline-flex items-center gap-1 rounded-chip border border-dashed border-line-strong bg-surface px-2 py-0.5 text-ink-2"
                  >
                    仅提及：{name}
                    <button
                      type="button"
                      aria-label={`移除仅提及人物：${name}`}
                      disabled={disabled}
                      className="ml-1 text-ink-3 hover:text-red"
                      onClick={() => removeMentioned(id)}
                    >
                      ×
                    </button>
                  </span>
                );
              })}
            </>
          )}
          <Button
            size="xs"
            variant="quiet"
            disabled={disabled}
            aria-expanded={castPickerOpen}
            aria-controls={castPickerId}
            onClick={() => setCastPickerOpen((open) => !open)}
          >
            {castPickerOpen ? '收起人物管理' : '+ 管理人物'}
          </Button>
        </div>

        {castPickerOpen ? (
          <div id={castPickerId} className="grid gap-2 rounded-control border border-line-soft bg-page p-2">
            <p className="text-meta text-ink-3">只在对话或回忆里提到，不会误报为已故人物出场</p>
            <div className="flex flex-wrap items-end gap-2">
              <ProjectTextField
                label="搜索人物"
                ariaLabel="搜索人物"
                className="min-w-0 flex-1"
                value={searchQuery}
                disabled={disabled || searching}
                placeholder="输入人物姓名检索（突破 60 人上限）"
                onChange={setSearchQuery}
              />
              <Button
                size="xs"
                variant="secondary"
                disabled={disabled || searching}
                onClick={() => {
                  void runSearch();
                }}
              >
                {searching ? '搜索中…' : '搜索人物'}
              </Button>
            </div>
            {searchError ? <p className="text-meta text-red">{searchError}</p> : null}

            {candidates.length > 0 ? (
              <ul className="flex max-h-40 flex-col gap-1 overflow-y-auto rounded-control bg-inset p-2">
                {candidates.slice(0, 30).map((actor) => {
                  const isPov = content.pov_entity_id === actor.id;
                  const isParticipant = content.participant_entity_ids.includes(actor.id);
                  const isMentioned = mentionedIds.includes(actor.id);
                  return (
                    <li
                      key={actor.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-control bg-surface px-2 py-1 text-meta"
                    >
                      <span className="font-medium text-ink">{actor.name}</span>
                      <span className="flex items-center gap-1">
                        <Button
                          size="xs"
                          variant={isPov ? 'primary' : 'quiet'}
                          disabled={disabled || isPov}
                          aria-label={`设为视角人物：${actor.name}`}
                          onClick={() => setPov(actor.id)}
                        >
                          {isPov ? '当前视角' : '设为视角'}
                        </Button>
                        <Button
                          size="xs"
                          variant="quiet"
                          disabled={disabled || isParticipant}
                          aria-label={`加入出场人物：${actor.name}`}
                          onClick={() => addParticipant(actor.id)}
                        >
                          {isParticipant ? '已出场' : '加入出场'}
                        </Button>
                        <Button
                          size="xs"
                          variant="quiet"
                          disabled={disabled || isMentioned}
                          aria-label={`标记仅提及人物：${actor.name}`}
                          onClick={() => addMentioned(actor.id)}
                        >
                          {isMentioned ? '已仅提及' : '仅提及'}
                        </Button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-meta text-ink-3">暂无可选人物，请先在故事资料中创建人物或点击搜索。</p>
            )}
          </div>
        ) : null}
      </section>

      <section aria-label="故事线计划" className="grid gap-2">
        <div className="flex flex-wrap items-center gap-2 text-meta">
          <span className="shrink-0 font-medium text-ink-2">故事线</span>
          <Button
            size="xs"
            variant="quiet"
            disabled={disabled}
            aria-expanded={threadPickerOpen}
            aria-controls={threadPickerId}
            onClick={() => setThreadPickerOpen((open) => !open)}
          >
            {threadPickerOpen ? '收起故事线' : '+ 关联故事线'}
          </Button>
        </div>
        {content.thread_plans.length > 0 ? (
          <ul className="grid gap-2">
            {content.thread_plans.map((plan, index) => {
              const title = resolveThreadTitle(plan.thread_id, threadTitleMap);
              return (
                <li
                  key={`${plan.thread_id}-${index}`}
                  className="flex flex-wrap items-center gap-2"
                >
                  <span className="shrink-0 text-meta font-medium text-ink">{title}</span>
                  <ProjectTextField
                    label={`故事线「${title}」推进要点`}
                    labelClassName="sr-only"
                    className="min-w-0 flex-1"
                    value={plan.note}
                    disabled={disabled}
                    placeholder="本章如何推进这条线索"
                    onChange={(value) => updateThreadPlanNote(index, value)}
                  />
                  <Button
                    size="xs"
                    variant="quiet"
                    className="text-red"
                    disabled={disabled}
                    aria-label={`删除故事线计划：${title}`}
                    onClick={() => removeThreadPlan(index)}
                  >
                    删除
                  </Button>
                </li>
              );
            })}
          </ul>
        ) : null}
        {threadPickerOpen ? (
          <div
            id={threadPickerId}
            className="grid gap-2 rounded-control border border-line-soft bg-page p-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)_auto] sm:items-end"
          >
            <label className="grid gap-1 text-meta text-ink-2">
              <span>选择故事线</span>
              <select
                aria-label="选择故事线"
                className="min-h-9 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
                value={selectedThreadId}
                disabled={disabled}
                onChange={(event) => setSelectedThreadId(event.target.value)}
              >
                <option value="">请选择故事线…</option>
                {threads.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.title}
                  </option>
                ))}
              </select>
            </label>
            <ProjectTextField
              label="故事线推进要点"
              ariaLabel="故事线推进要点"
              value={threadNote}
              disabled={disabled}
              placeholder="例如：借茶棚谈话埋下暗线"
              onChange={setThreadNote}
            />
            <Button
              size="xs"
              variant="secondary"
              className="min-h-9"
              disabled={disabled || !selectedThreadId}
              onClick={addThreadPlan}
            >
              添加故事线计划
            </Button>
          </div>
        ) : null}
      </section>
    </div>
  );
}
