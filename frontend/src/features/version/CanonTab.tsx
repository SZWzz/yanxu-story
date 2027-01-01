import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { GitCommit } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { WorkspaceEmptyState } from '../../components/ui/WorkspaceEmptyState';
import { localDateTime, localDayKey, localTime } from '../../lib/time';
import { fetchChapters, fetchEntities, fetchEntity } from '../../services/story';
import { useStoryStore } from '../../state/story';
import { useBlueprintStore } from '../blueprint/state';
import { ConfirmRestoreDialog } from './ConfirmRestoreDialog';
import { VersionTagEditor } from './VersionTagEditor';
import {
  createCommit,
  createCommitTag,
  deleteCommitTag,
  fetchCommitDiff,
  fetchCommitPage,
  restoreCommit,
  type CommitCollection,
  type CommitDiff,
  type CommitRow,
} from '../../services/history';
import { humanCommitMessage } from './commitLabels';
import {
  describeChange,
  describeItem,
  shortId,
  type ChangeLine,
  type DiffLabelContext,
} from './diffLabels';
import {
  COLLECTION_LABELS,
  SPLIT_LAYOUT,
  SPLIT_LIST,
  changedFields,
  commitAuthor,
} from './versionShared';

export function CanonTab({ projectId }: { projectId: string }) {
  const [commits, setCommits] = useState<CommitRow[]>([]);
  const [tags, setTags] = useState<{ name: string; commit_id: string }[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [detail, setDetail] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [diff, setDiff] = useState<CommitDiff | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffError, setDiffError] = useState('');
  const [diffRefresh, setDiffRefresh] = useState(0);
  const [unconfirmed, setUnconfirmed] = useState<'保存' | '恢复' | '标记' | '标记已更新' | null>(null);
  const [compareTarget, setCompareTarget] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<string | null>(null);
  const [confirmCommit, setConfirmCommit] = useState<CommitRow | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [checkpointMessage, setCheckpointMessage] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [creatingCheckpoint, setCreatingCheckpoint] = useState(false);
  const [writingTag, setWritingTag] = useState(false);
  /** 快照行里全是 `ent_*` / `chapter_*`：用名字说话，别让作者对着 id 猜。 */
  const [labels, setLabels] = useState<DiffLabelContext>({
    entityNames: new Map(),
    chapterTitles: new Map(),
  });
  const generation = useRef(0);
  const diffGeneration = useRef(0);
  const requestedEntitiesRef = useRef<Set<string>>(new Set());

  const load = useCallback(async () => {
    const mine = ++generation.current;
    setLoading(true);
    setDetail('');
    const result = await fetchCommitPage(projectId, { limit: 50 });
    if (mine !== generation.current) return false;
    setLoading(false);
    if (result.kind !== 'ok') {
      setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '读取失败');
      return false;
    }
    setCommits(result.page.commits);
    setTags(result.page.tags);
    setCursor(result.page.nextCursor);
    setHasMore(result.page.hasMore);
    setSelected(result.page.commits[0]?.id ?? null);
    setCompareTarget(null);
    setDiffRefresh(value => value + 1);
    return true;
  }, [projectId]);

  useEffect(() => {
    void load();
    return () => {
      generation.current += 1;
    };
  }, [load]);

  useEffect(() => {
    let live = true;
    void Promise.all([
      fetchChapters(projectId),
      fetchEntities(projectId, { limit: 200 }),
    ]).then(([chaptersResult, entitiesResult]) => {
      if (!live) return;
      setLabels({
        chapterTitles:
          chaptersResult.kind === 'ok'
            ? new Map(chaptersResult.chapters.map((row) => [row.id, row.title]))
            : new Map(),
        entityNames:
          entitiesResult.kind === 'ok'
            ? new Map(entitiesResult.entities.map((row) => [row.id, row.name]))
            : new Map(),
      });
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  const loadMore = useCallback(async () => {
    if (!cursor) return;
    const mine = generation.current;
    const result = await fetchCommitPage(projectId, { limit: 50, cursor });
    if (mine !== generation.current || result.kind !== 'ok') return;
    setCommits((current) => [...current, ...result.page.commits]);
    setTags(result.page.tags);
    setCursor(result.page.nextCursor);
    setHasMore(result.page.hasMore);
  }, [cursor, projectId]);

  const openDiff = useCallback(
    async (commitId: string, target: string | null) => {
      const mine = ++diffGeneration.current;
      setDiffLoading(true);
      setDiffError('');
      setDiff(null);
      const result = await fetchCommitDiff(projectId, commitId, target ?? undefined);
      if (mine !== diffGeneration.current) return;
      setDiffLoading(false);
      if (result.kind !== 'ok') {
        setDiffError(result.kind === 'failed' ? authorErrorDetail(result.detail) : '差异读取失败');
        return;
      }
      setDiff(result.diff);
    },
    [projectId],
  );

  useEffect(() => {
    if (!selected) return;
    void openDiff(selected, compareTarget);
    return () => {
      diffGeneration.current += 1;
    };
  }, [selected, compareTarget, openDiff, diffRefresh]);

  const canRestore = !!diff && diff.baseCommitId === selected && !diff.targetCommitId && !compareTarget
    && !loading && !detail && !diffLoading && !unconfirmed && !creatingCheckpoint && !restoring && !writingTag;

  const restore = useCallback(
    async (commitId: string) => {
      if (!canRestore || commitId !== selected) return;
      setRestoring(commitId);
      const result = await restoreCommit(projectId, commitId);
      setRestoring(null);
      setConfirmCommit(null);
      if (result.kind === 'unknown') {
        setNotice(null);
        setUnconfirmed('恢复');
        return;
      }
      if (result.kind !== 'ok') {
        setNotice(result.kind === 'failed' ? authorErrorDetail(result.detail) : '恢复没有完成');
        return;
      }
      const skipped = result.skippedChapters?.length || 0;
      setNotice(`已恢复设定，并新增修改记录「${humanCommitMessage(result.commit.message)}」。`
        + (skipped ? `已跳过 ${skipped} 个已删除章节。` : ''));
      await load();
      const storyState = useStoryStore.getState();
      if (storyState.projectId === projectId) {
        void storyState.load(projectId);
      }
      const bpState = useBlueprintStore.getState();
      if (bpState.projectId === projectId) {
        void bpState.loadChapters(projectId, null);
        void bpState.loadCurrent(projectId, bpState.scopeKey);
      }
      window.dispatchEvent(new CustomEvent('storyide:story-changed', { detail: { projectId } }));
    },
    [projectId, load, canRestore, selected],
  );

  const tagDisabled = writingTag || !!unconfirmed || creatingCheckpoint || !!restoring || loading || !!detail;

  async function writeTag(commitId: string, name: string, previousId: string, remove = false) {
    if (tagDisabled) return false;
    setWritingTag(true);
    setNotice(null);
    const result = remove
      ? await deleteCommitTag(projectId, name, commitId)
      : await createCommitTag(projectId, commitId, name, previousId);
    setWritingTag(false);
    if (result.kind === 'unknown') {
      setUnconfirmed('标记');
      return false;
    }
    if (result.kind === 'refused' && result.code === 'commit_tag_changed') {
      setUnconfirmed('标记已更新');
      return false;
    }
    if (result.kind !== 'ok') {
      setNotice(result.kind === 'refused' ? result.message : '无法更新标记，请重新读取版本记录。');
      return false;
    }
    setTags(current => {
      const other = current.filter(tag => tag.name !== name);
      return remove ? other : [...other, result.tag];
    });
    return true;
  }

  const saveCheckpoint = useCallback(async () => {
    const submitted = checkpointMessage.trim();
    if (!submitted || creatingCheckpoint || restoring || unconfirmed || writingTag) return;
    setCreatingCheckpoint(true);
    setNotice(null);
    const result = await createCommit(projectId, submitted);
    setCreatingCheckpoint(false);
    if (result.kind === 'unknown') {
      setUnconfirmed('保存');
      return;
    }
    if (result.kind !== 'ok') {
      setNotice(result.kind === 'refused' ? result.message : result.kind === 'failed' ? authorErrorDetail(result.detail) : '存为新版本未能完成');
      return;
    }
    setCheckpointMessage((current) => (current.trim() === submitted ? '' : current));
    setNotice(`已保存设定版本「${result.row.message}」；正文不会被改动。`);
    await load();
  }, [checkpointMessage, creatingCheckpoint, projectId, load, restoring, unconfirmed, writingTag]);

  const tagsByCommit = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const tag of tags) {
      map.set(tag.commit_id, [...(map.get(tag.commit_id) ?? []), tag.name]);
    }
    return map;
  }, [tags]);

  useEffect(() => {
    if (!diff || typeof fetchEntity !== 'function') return;
    const missing = new Set<string>();
    const scan = (rec: Record<string, unknown> | undefined) => {
      if (!rec) return;
      for (const field of ['entity_id', 'subject_entity_id', 'object_entity_id', 'source_entity_id', 'target_entity_id', 'pov_entity_id']) {
        const value = rec[field];
        if (typeof value === 'string' && value.startsWith('ent_') && !labels.entityNames.has(value)) {
          const key = `${projectId}:${value}`;
          if (!requestedEntitiesRef.current.has(key)) missing.add(value);
        }
      }
      if (Array.isArray(rec.entity_ids)) {
        for (const value of rec.entity_ids) {
          if (typeof value === 'string' && value.startsWith('ent_') && !labels.entityNames.has(value)) {
            const key = `${projectId}:${value}`;
            if (!requestedEntitiesRef.current.has(key)) missing.add(value);
          }
        }
      }
    };
    for (const col of diff.collections) {
      for (const item of col.items?.added ?? []) scan(item);
      for (const item of col.items?.removed ?? []) scan(item);
      for (const item of col.items?.changed ?? []) {
        scan(item.before);
        scan(item.after);
      }
    }
    if (missing.size === 0) return;
    const ids = [...missing];
    for (const id of ids) requestedEntitiesRef.current.add(`${projectId}:${id}`);
    let live = true;
    void Promise.allSettled(ids.map((id) => fetchEntity(projectId, id))).then((results) => {
      if (!live) return;
      const patch: Array<[string, string]> = [];
      results.forEach((entry, idx) => {
        if (entry.status === 'fulfilled' && entry.value.kind === 'ok' && entry.value.entity?.name) {
          patch.push([ids[idx], entry.value.entity.name]);
        }
      });
      if (patch.length > 0) {
        setLabels((current) => {
          const next = new Map(current.entityNames);
          for (const [id, name] of patch) next.set(id, name);
          return { ...current, entityNames: next };
        });
      }
    });
    return () => {
      live = false;
    };
  }, [diff, labels.entityNames, projectId]);

  const filteredCommits = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    if (!needle) return commits;
    return commits.filter(
      (row) =>
        row.message.toLowerCase().includes(needle)
        || humanCommitMessage(row.message).toLowerCase().includes(needle),
    );
  }, [commits, searchQuery]);

  const selectedCommit = commits.find((row) => row.id === selected) ?? null;
  const changed = diff?.collections.filter((item) => item.added + item.removed + item.changed > 0) ?? [];

  function selectVersion(id: string) {
    setSelected(id);
    setCompareTarget(null);
  }

  const recheck = unconfirmed && (
    <div role="alert" className="flex flex-wrap items-center gap-2 rounded-control bg-orange-tint p-2 text-ui text-ink">
      <span>{unconfirmed === '标记已更新' ? '标记已在别处更改，请核对最新记录。' : unconfirmed + '结果未确认，请先查看最新记录。'}</span>
      <Button size="sm" variant="secondary" disabled={loading} onClick={async () => {
        if (await load()) {
          setUnconfirmed(null);
          setNotice('已重新读取版本记录，请核对后再决定是否重试。');
        }
      }}>核对版本记录</Button>
    </div>
  );

  const checkpoint = (
    <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
      <input
        type="text"
        aria-label="本版说明"
        placeholder="输入本版说明…"
        value={checkpointMessage}
        onChange={(event) => setCheckpointMessage(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
          event.preventDefault();
          void saveCheckpoint();
        }}
        className="h-11 min-w-0 flex-1 sm:h-8 rounded-control border border-line bg-field px-2.5 text-ui text-ink placeholder:text-ink-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      />
      <Button
        size="sm"
        variant={commits.length ? 'secondary' : 'accent'}
        className="h-11 shrink-0 sm:h-8"
        disabled={!checkpointMessage.trim() || creatingCheckpoint || !!unconfirmed || !!restoring || writingTag}
        onClick={() => void saveCheckpoint()}
      >
        {creatingCheckpoint ? '保存中…' : '存为新版本'}
      </Button>
    </div>
  );

  if (!commits.length) {
    return (
      <div data-testid="version-canon" className="flex h-full min-h-0 flex-col overflow-auto bg-surface">
        {loading ? (
          <p role="status" className="p-5 text-ui text-ink-2">正在读取设定版本…</p>
        ) : detail ? (
          <div className="m-auto flex flex-col items-center gap-3 p-5">
            <p role="alert" className="text-ui text-orange">无法读取设定版本：{detail}</p>
            {recheck || <Button size="sm" variant="secondary" onClick={() => void load()}>重新读取</Button>}
          </div>
        ) : (
          <WorkspaceEmptyState
            className="min-h-fit"
            label="设定版本说明"
            title="还没有保存过设定版本"
            description="写下这次改动，保存后就能对比或恢复设定。正文版本单独保存。"
            icon={<GitCommit className="size-8" />}
          >
            {checkpoint}
            {recheck}
            {notice && <p role="status" className="mt-2 text-ui text-ink-2">{notice}</p>}
          </WorkspaceEmptyState>
        )}
      </div>
    );
  }

  return (
    <div className={SPLIT_LAYOUT} data-testid="version-canon">
      <div className={SPLIT_LIST}>
        <div className="shrink-0 space-y-2 border-b border-line-soft px-3 py-2">
          {checkpoint}
          <input
            type="search"
            aria-label="搜索修改说明"
            placeholder="搜索修改说明…"
            value={searchQuery}
            className="h-7 w-full rounded-control border border-line bg-field px-2 text-ui text-ink placeholder:text-ink-3"
            onChange={(event) => {
              const raw = event.target.value;
              setSearchQuery(raw);
              const needle = raw.trim().toLowerCase();
              if (!needle) return;
              const hit = commits.find(
                (row) =>
                  row.message.toLowerCase().includes(needle)
                  || humanCommitMessage(row.message).toLowerCase().includes(needle),
              );
              if (hit) selectVersion(hit.id);
            }}
          />
        </div>
        <div role="listbox" aria-label="设定版本" className="min-h-0 flex-1 overflow-auto py-1" data-testid="version-timeline">
          {loading ? <p className="px-3 py-2 text-ui text-ink-3">读取中…</p> : null}
          {detail ? (
            <div role="alert" className="px-3 py-2 text-ui text-orange">
              {detail}
              {!unconfirmed && <Button size="sm" variant="secondary" onClick={() => void load()}>重新读取</Button>}
            </div>
          ) : null}
          {searchQuery.trim() && filteredCommits.length === 0 ? (
            <p className="px-3 py-2 text-ui text-ink-3">没有匹配「{searchQuery.trim()}」的修改记录。</p>
          ) : null}
          {filteredCommits.map((row, index) => {
            const previous = filteredCommits[index - 1];
            const showDay = !previous || localDayKey(previous.created_at) !== localDayKey(row.created_at);
            const isHead = commits[0]?.id === row.id;
            const active = row.id === selected;
            // 机器后缀只留给排查；作者读的是动作句（2026-12-13 评审 P1）。
            const label = humanCommitMessage(row.message);
            return (
              <div key={row.id} role="none">
                {showDay ? (
                  <div className="grid grid-cols-[28px_1fr] gap-2 px-2.5 pb-0.5 pt-2.5 text-meta text-ink-3">
                    <span className="relative">
                      <span className="absolute left-1/2 top-0 h-full w-px -translate-x-1/2 bg-line" />
                    </span>
                    <span>{localDayKey(row.created_at)}</span>
                  </div>
                ) : null}
                <button
                  type="button"
                  role="option"
                  data-testid="version-commit-row"
                  aria-selected={active}
                  title={label}
                  onClick={() => selectVersion(row.id)}
                  className={
                    active
                      ? 'grid w-full grid-cols-[28px_1fr] gap-2 bg-accent-tint px-2.5 py-1.5 text-left'
                      : 'grid w-full grid-cols-[28px_1fr] gap-2 px-2.5 py-1.5 text-left hover:bg-hover'
                  }
                >
                  <span className="relative grid place-items-center">
                    <span className="absolute left-1/2 top-[-6px] h-[calc(100%+12px)] w-px -translate-x-1/2 bg-line" />
                    <span
                      className={
                        active
                          ? 'relative z-10 h-2.5 w-2.5 rounded-full bg-accent ring-2 ring-accent'
                          : isHead
                            ? 'relative z-10 h-2.5 w-2.5 rounded-full bg-surface ring-2 ring-green'
                            : 'relative z-10 h-2.5 w-2.5 rounded-full bg-surface ring-2 ring-ink-3'
                      }
                    />
                  </span>
                  <span className="min-w-0">
                    <span className="flex items-center gap-1 text-ui text-ink">
                      <span className="truncate">{label}</span>
                      {isHead ? (
                        <span className="shrink-0 rounded-chip bg-accent-tint px-1 text-meta text-accent-ink">
                          最新
                        </span>
                      ) : null}
                      {(tagsByCommit.get(row.id) ?? []).map((name) => (
                        <span
                          key={name}
                          className="shrink-0 rounded-chip bg-inset px-1 text-meta text-ink-2 shadow-[0_0_0_1px_var(--line)]"
                        >
                          {name}
                        </span>
                      ))}
                    </span>
                    <span className="flex items-center gap-1 text-meta text-ink-3">
                      {localTime(row.created_at)} · {commitAuthor(row.author)}
                    </span>
                  </span>
                </button>
              </div>
            );
          })}
          {hasMore ? (
            <div className="flex justify-center py-2">
              <Button size="xs" variant="secondary" onClick={() => void loadMore()}>
                加载更早
              </Button>
            </div>
          ) : null}
        </div>
      </div>

      <div className="min-h-0 min-w-0 overflow-auto px-5 py-4" data-testid="version-diff">
        {recheck}
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
        {selectedCommit ? (
          <>
            <VersionTagEditor
              key={selectedCommit.id}
              commits={commits}
              currentId={selectedCommit.id}
              tags={tags}
              disabled={tagDisabled}
              save={(name, previousId) => writeTag(selectedCommit.id, name, previousId)}
            >
              <div className="min-w-0">
                <h2
                  className="break-words text-body font-semibold text-ink [overflow-wrap:anywhere]"
                  title={selectedCommit.message}
                >
                  {humanCommitMessage(selectedCommit.message)}
                </h2>
                <p className="text-meta text-ink-3">
                  {localDateTime(selectedCommit.created_at)} · {commitAuthor(selectedCommit.author)}
                </p>
              </div>
            </VersionTagEditor>

            <div className="flex items-center gap-2 py-3 text-ui text-ink-2">
              对比
              <select
                aria-label="对比对象"
                className="h-8 min-w-0 max-w-full rounded-control border border-line bg-field px-2 text-ui pointer-coarse:min-h-11"
                value={compareTarget ?? ''}
                onChange={(event) => setCompareTarget(event.target.value || null)}
              >
                <option value="">当前状态</option>
                {commits
                  .filter((row) => row.id !== selectedCommit.id)
                  .slice(0, 50)
                  .map((row) => (
                    <option key={row.id} value={row.id}>
                      {humanCommitMessage(row.message).slice(0, 24)}
                    </option>
                  ))}
              </select>
            </div>

            {diffLoading ? <p className="text-ui text-ink-3">正在比较两个版本…</p> : null}
            {diff && changed.length > 0 && (
              <p className="pb-2 text-meta text-ink-3">
                {compareTarget ? '从所选版本到对比版本的变化' : '从所选版本到当前状态的变化'}
              </p>
            )}
            {diffError && (
              <div role="alert" className="flex flex-wrap items-center gap-2 py-2 text-ui text-orange">
                <span>{diffError}</span>
                <Button size="sm" variant="secondary" onClick={() => void openDiff(selectedCommit.id, compareTarget)}>
                  重新比较
                </Button>
              </div>
            )}
            {!diffLoading && diff && changed.length === 0 && !diff.projectChanged ? (
              <p className="text-ui text-ink-3">这一版与对比对象没有差异。</p>
            ) : null}
            {!diffLoading && diff
              ? changed.map((collection) => (
                  <CollectionBlock
                    key={collection.name}
                    collection={collection}
                    labels={labels}
                  />
                ))
              : null}
            {diff?.projectChanged ? (
              <p className="border-b border-line-soft py-2 text-ui text-ink-2">项目本身也有变化</p>
            ) : null}

            <div className="flex flex-wrap items-center gap-3 pt-4">
              <Button
                size="sm"
                variant="primary"
                disabled={!canRestore}
                onClick={() => setConfirmCommit(selectedCommit)}
              >
                {restoring ? '正在恢复…' : '确认恢复设定'}
              </Button>
              <span className="text-meta text-ink-3">
                {compareTarget ? '要恢复这一版，请先与当前状态对比。' : '恢复故事设定和章节信息。正文、修订历史和提案都不变。'}
              </span>
            </div>
            <ConfirmRestoreDialog
              open={confirmCommit !== null}
              title="确认恢复设定"
              targetLabel={
                confirmCommit
                  ? `${humanCommitMessage(confirmCommit.message)}（${localDateTime(confirmCommit.created_at)}）`
                  : ''
              }
              impact="故事资料、关系、事实、故事线和采用的蓝图将恢复到所选版本。章节标题、状态、视角和出场人物等信息也会恢复。已删除的章节会跳过。正文不会改变，资料关联的 Markdown 文件保持原样。恢复前会自动保存一个版本。"
              confirmLabel="确认恢复"
              busy={restoring !== null}
              onCancel={() => setConfirmCommit(null)}
              onConfirm={() => {
                if (confirmCommit) void restore(confirmCommit.id);
              }}
            />

            {(tagsByCommit.get(selectedCommit.id) ?? []).length > 0 ? (
              <div className="mt-3 flex flex-wrap items-center gap-1">
                {(tagsByCommit.get(selectedCommit.id) ?? []).map((name) => (
                  <button
                    key={name}
                    type="button"
                    onClick={() => void writeTag(selectedCommit.id, name, selectedCommit.id, true)}
                    aria-label={`删除标记 ${name}`}
                    disabled={tagDisabled}
                    className="max-w-full rounded-chip bg-inset px-1.5 py-0.5 text-meta text-ink-2 shadow-[0_0_0_1px_var(--line)] hover:bg-hover disabled:opacity-50 [overflow-wrap:anywhere] pointer-coarse:min-h-11"
                    title="删除这个标记"
                  >
                    {name} ×
                  </button>
                ))}
              </div>
            ) : null}
          </>
        ) : null}
      </div>
    </div>
  );
}

function CollectionBlock({
  collection,
  labels,
}: {
  collection: CommitCollection;
  labels: DiffLabelContext;
}) {
  /** 蓝图行没有 name/title：用范围说话，版本号折成短号。 */
  const describe = (item: Record<string, unknown>): string => {
    if (collection.name === 'blueprint_heads') {
      const scopeKey = String(item.scope_key ?? '');
      const chapterId = String(item.chapter_id ?? '');
      const title = labels.chapterTitles.get(chapterId);
      const scope = scopeKey === 'book' ? '全书蓝图' : title ? `章节蓝图 · ${title}` : '章节蓝图';
      const revision = item.current_revision_id ? ` · 采用 ${shortId(item.current_revision_id)}` : '';
      return `${scope}${revision}`;
    }
    return describeItem(collection.name, item, labels);
  };
  const items = collection.items ?? { added: [], removed: [], changed: [] };
  const total = collection.added + collection.removed + collection.changed;
  return (
    <details className="border-b border-line-soft" data-testid={`version-collection-${collection.name}`}>
      <summary className="flex cursor-pointer items-center gap-2 py-2 text-ui text-ink hover:bg-hover">
        <span className="text-ink-2">▸</span>
        <span className="font-medium">{COLLECTION_LABELS[collection.name] ?? collection.name}</span>
        <span className="flex-1" />
        <span className="text-meta text-ink-3">
          {collection.added} 新增 · {collection.removed} 删除 · {collection.changed} 修改
        </span>
      </summary>
      <div className="flex flex-col gap-1 pb-2.5 pl-5">
        {items.added.map((item) => (
          <div key={`add-${item.id}`} className="rounded-control bg-inset px-2 py-1.5 text-ui">
            <p className="flex items-center gap-1">
              <span className="rounded-chip bg-green/15 px-1 text-meta text-green">新增</span>
              <span className="truncate">{describe(item)}</span>
            </p>
          </div>
        ))}
        {items.removed.map((item) => (
          <div key={`del-${item.id}`} className="rounded-control bg-inset px-2 py-1.5 text-ui">
            <p className="flex items-center gap-1">
              <span className="rounded-chip bg-red/15 px-1 text-meta text-red">删除</span>
              <span className="truncate">{describe(item)}</span>
            </p>
          </div>
        ))}
        {items.changed.map((item) => {
          const before = item.before ?? {};
          const after = item.after ?? {};
          const lines = changedFields(before, after)
            .flatMap((field) => describeChange(collection.name, field, before[field], after[field], labels));
          return (
            <div key={`mod-${item.id}`} className="rounded-control bg-inset px-2 py-1.5 text-ui">
              <p className="flex items-center gap-1">
                <span className="rounded-chip bg-orange/15 px-1 text-meta text-orange">修改</span>
                <span className="truncate">{describe(after)}</span>
              </p>
              <div className="mt-1 flex flex-col gap-1 text-meta text-ink-2">
                {lines.map((line, index) => (
                  <ChangeRow key={`${line.label}-${index}`} line={line} />
                ))}
              </div>
            </div>
          );
        })}
        {total > items.added.length + items.removed.length + items.changed.length ? (
          <p className="text-meta text-ink-3">还有更多条目未展开。</p>
        ) : null}
      </div>
    </details>
  );
}

function ChangeRow({ line }: { line: ChangeLine }) {
  return (
    <p className="grid grid-cols-[96px_1fr] gap-2">
      <span className="truncate text-ink-3" title={line.label}>{line.label}</span>
      <span className="min-w-0 break-words">
        <span className="text-red line-through">{line.before}</span>
        {' → '}
        <span className="text-green">{line.after}</span>
      </span>
    </p>
  );
}
