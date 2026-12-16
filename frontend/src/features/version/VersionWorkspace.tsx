import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Book, BookStack, GitCommit, Label, Page } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { localDateTime } from '../../lib/time';
import { humanCommitMessage } from './commitLabels';
import {
  describeChange,
  describeItem,
  shortId,
  type ChangeLine,
  type DiffLabelContext,
} from './diffLabels';
import { fetchChapters, fetchEntities, type StoryChapterRow } from '../../services/story';
import {
  createCommitTag,
  deleteCommitTag,
  fetchCommitDiff,
  fetchCommitPage,
  restoreCommit,
  type CommitCollection,
  type CommitDiff,
  type CommitRow,
} from '../../services/history';
import {
  fetchChapterRevision,
  fetchChapterRevisions,
  fetchPendingCanonProposals,
  fetchPendingProposals,
  type CanonProposal,
  type ChapterRevisionDetail,
  type ChapterRevisionRow,
  type PendingProposal,
} from '../../services/version';
import { fetchDocumentTree, readDocument, saveDocument } from '../../services/documents';
import {
  adoptBlueprintDraft,
  fetchBlueprintChapters,
  fetchBlueprintCurrent,
  fetchBlueprintDraft,
  fetchBlueprintHistory,
  fetchBlueprintRevision,
  rejectBlueprintProposal,
  restoreBlueprintRevision,
} from '../blueprint/services';
import type {
  BlueprintChapterSummary,
  BlueprintContent,
  BlueprintCurrent,
  BlueprintRevisionDetail,
  BlueprintRevisionSummary,
} from '../blueprint/types';
import { useBlueprintStore } from '../blueprint/state';

/**
 * 版本页的双栏骨架（2026-12-13 评审 P0）。
 *
 * 340px 固定左列在文稿栏并排时只剩 166px 详情（1512）与 68px（1280），标题被挤成
 * 竖排。容器查询在 768px 以下改成上下两段：列表固定 240px、详情占满剩余，两者
 * 各自滚动；`@container` 由根节点声明。
 */
const SPLIT_LAYOUT =
  'grid h-full min-h-0 grid-cols-1 grid-rows-[240px_minmax(0,1fr)] @3xl:grid-cols-[340px_1fr] @3xl:grid-rows-1';
const SPLIT_LIST = 'flex min-h-0 flex-col border-b border-line @3xl:border-b-0 @3xl:border-r';

/**
 * 版本管理（2026-12-11）。
 *
 * 三个标签，三件不同的事：
 * - 正典检查点：结构化状态的快照。恢复只回退正典，不动正文、修订链与提案。
 * - 正文版本：一章的修订链。恢复会写回文件并产生一条新修订。
 * - 蓝图版本：每个 scope 的采用版本。恢复按那一版内容新增一个采用版本。
 *
 * 三者分开是因为它们的"恢复"动的东西不一样；混在一个按钮里，一次误点就会覆盖
 * 作者正在写的东西。
 */

type Tab = 'canon' | 'prose' | 'blueprint' | 'proposals';

const TABS: { id: Tab; label: string; icon: typeof GitCommit }[] = [
  { id: 'canon', label: '正典检查点', icon: GitCommit },
  { id: 'prose', label: '正文版本', icon: Page },
  { id: 'blueprint', label: '蓝图版本', icon: Book },
  { id: 'proposals', label: '提案', icon: Label },
];

const COLLECTION_LABELS: Record<string, string> = {
  entities: '人物与设定',
  relationships: '关系',
  blueprint_heads: '蓝图采用',
  chapters: '章节',
  facts: '事实',
  threads: '故事线',
  audits: '审阅',
  findings: '发现',
  waivers: '豁免',
  proposal_meta: '提案附注',
  jobs: '任务',
  job_events: '任务事件',
  catalogs: '资料目录',
  catalog_members: '目录成员',
  positions: '故事位置',
  position_edges: '位置先后',
  relationship_episodes: '关系阶段',
  events: '事件',
  thread_nodes: '故事线节点',
  cognitions: '人物认知',
  disclosures: '读者披露',
  visibility_grants: 'POV 名单',
  assets: '形象图',
  card_sets: '卡片组',
  story_cards: '故事卡',
  narrative_runs: '生成运行',
  draft_candidates: '草稿候选',
  setting_candidates: '设定候选',
  delivery_artifacts: '交付成果',
};

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return JSON.stringify(value);
}

function changedFields(before: Record<string, unknown>, after: Record<string, unknown>): string[] {
  const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
  return [...keys].filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]));
}

function dayOf(iso: string): string {
  return iso.slice(0, 10);
}

function timeOf(iso: string): string {
  return iso.slice(11, 16);
}

function newOperationId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `op_${Date.now()}_${Math.random().toString(16).slice(2)}`;
}

export function VersionWorkspace({
  projectId,
  onClose,
  onOpenBlueprint,
  initialTab = 'canon',
}: {
  projectId: string;
  onClose: () => void;
  /** 「以此提案编辑」：把提案复制成工作副本，再跳到蓝图工作区。 */
  onOpenBlueprint?: (scopeKey: string) => void;
  initialTab?: Tab;
}) {
  const [tab, setTab] = useState<Tab>(initialTab);

  return (
    <div className="@container flex h-full min-h-0 flex-col bg-page" data-testid="version-workspace">
      <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-4 py-2.5">
        <h1 className="shrink-0 whitespace-nowrap text-title font-semibold text-ink">版本管理</h1>
        <div
          className="flex max-w-full min-w-0 items-center gap-1 overflow-x-auto rounded-control bg-inset p-0.5"
          role="tablist"
        >
          {TABS.map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`version-tab-${item.id}`}
                onClick={() => setTab(item.id)}
                className={
                  active
                    ? 'flex h-7 items-center gap-1 rounded-control bg-surface px-2.5 text-ui text-ink shadow-btn'
                    : 'flex h-7 items-center gap-1 rounded-control px-2.5 text-ui text-ink-2 hover:bg-hover'
                }
              >
                <Icon width={13} height={13} aria-hidden="true" />
                {item.label}
              </button>
            );
          })}
        </div>
        <Button size="sm" variant="quiet" className="ml-auto" onClick={onClose}>
          关闭
        </Button>
      </header>
      <div className="min-h-0 flex-1">
        {tab === 'canon' ? <CanonTab projectId={projectId} /> : null}
        {tab === 'prose' ? <ProseTab projectId={projectId} /> : null}
        {tab === 'blueprint' ? <BlueprintTab projectId={projectId} /> : null}
        {tab === 'proposals' ? (
          <ProposalsTab projectId={projectId} onOpenBlueprint={onOpenBlueprint} />
        ) : null}
      </div>
    </div>
  );
}

/* ── 正典检查点 ─────────────────────────────────────────────────────────── */

function CanonTab({ projectId }: { projectId: string }) {
  const [commits, setCommits] = useState<CommitRow[]>([]);
  const [tags, setTags] = useState<{ name: string; commit_id: string }[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [detail, setDetail] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [diff, setDiff] = useState<CommitDiff | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [compareTarget, setCompareTarget] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tagging, setTagging] = useState('');
  const [tagOpen, setTagOpen] = useState(false);
  /** 快照行里全是 `ent_*` / `chapter_*`：用名字说话，别让作者对着 id 猜。 */
  const [labels, setLabels] = useState<DiffLabelContext>({
    entityNames: new Map(),
    chapterTitles: new Map(),
  });
  const generation = useRef(0);

  const load = useCallback(async () => {
    const mine = ++generation.current;
    setLoading(true);
    setDetail('');
    const result = await fetchCommitPage(projectId, { limit: 50 });
    if (mine !== generation.current) return;
    setLoading(false);
    if (result.kind !== 'ok') {
      setDetail(result.kind === 'failed' ? result.detail : '读取失败');
      return;
    }
    setCommits(result.page.commits);
    setTags(result.page.tags);
    setCursor(result.page.nextCursor);
    setHasMore(result.page.hasMore);
    if (result.page.commits.length > 0) {
      setSelected(result.page.commits[0].id);
    }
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
      setDiffLoading(true);
      setDiff(null);
      const result = await fetchCommitDiff(projectId, commitId, target ?? undefined);
      setDiffLoading(false);
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? result.detail : '差异读取失败');
        return;
      }
      setDetail('');
      setDiff(result.diff);
    },
    [projectId],
  );

  useEffect(() => {
    if (!selected) return;
    void openDiff(selected, compareTarget);
  }, [selected, compareTarget, openDiff]);

  const restore = useCallback(
    async (commitId: string) => {
      setRestoring(commitId);
      const result = await restoreCommit(projectId, commitId);
      setRestoring(null);
      if (result.kind !== 'ok') {
        setNotice(result.kind === 'failed' ? result.detail : '恢复没有完成');
        return;
      }
      setNotice(`已回退正典，并留下一条「${humanCommitMessage(result.commit.message)}」`);
      await load();
    },
    [projectId, load],
  );

  const addTag = useCallback(
    async (commitId: string, name: string) => {
      const clean = name.trim();
      if (!clean) return;
      const result = await createCommitTag(projectId, commitId, clean);
      if (result.kind !== 'ok') {
        setNotice(result.kind === 'failed' ? result.detail : '标记没有保存');
        return;
      }
      setTagging('');
      setTagOpen(false);
      await load();
    },
    [projectId, load],
  );

  const removeTag = useCallback(
    async (name: string) => {
      const result = await deleteCommitTag(projectId, name);
      if (result.kind !== 'ok') {
        setNotice(result.kind === 'failed' ? result.detail : '标记没有删除');
        return;
      }
      await load();
    },
    [projectId, load],
  );

  const tagsByCommit = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const tag of tags) {
      map.set(tag.commit_id, [...(map.get(tag.commit_id) ?? []), tag.name]);
    }
    return map;
  }, [tags]);

  const selectedCommit = commits.find((row) => row.id === selected) ?? null;
  const changed = diff?.collections.filter((item) => item.added + item.removed + item.changed > 0) ?? [];

  return (
    <div className={SPLIT_LAYOUT} data-testid="version-canon">
      <div className={SPLIT_LIST}>
        <div className="shrink-0 border-b border-line-soft px-3 py-2">
          <input
            type="search"
            aria-label="搜索提交消息"
            placeholder="搜索提交消息…"
            className="h-7 w-full rounded-control border border-line bg-field px-2 text-ui text-ink placeholder:text-ink-3"
            onChange={(event) => {
              const needle = event.target.value.trim().toLowerCase();
              if (!needle) return;
              const hit = commits.find((row) =>
                humanCommitMessage(row.message).toLowerCase().includes(needle),
              );
              if (hit) setSelected(hit.id);
            }}
          />
        </div>
        <div className="min-h-0 flex-1 overflow-auto py-1" data-testid="version-timeline">
          {loading ? <p className="px-3 py-2 text-ui text-ink-3">读取中…</p> : null}
          {detail ? <p className="px-3 py-2 text-ui text-orange">{detail}</p> : null}
          {commits.map((row, index) => {
            const previous = commits[index - 1];
            const showDay = !previous || dayOf(previous.created_at) !== dayOf(row.created_at);
            const isHead = index === 0;
            const active = row.id === selected;
            // 机器后缀只留给排查；作者读的是动作句（2026-12-13 评审 P1）。
            const label = humanCommitMessage(row.message);
            return (
              <div key={row.id}>
                {showDay ? (
                  <div className="grid grid-cols-[28px_1fr] gap-2 px-2.5 pb-0.5 pt-2.5 text-meta text-ink-3">
                    <span className="relative">
                      <span className="absolute left-1/2 top-0 h-full w-px -translate-x-1/2 bg-line" />
                    </span>
                    <span>{dayOf(row.created_at)}</span>
                  </div>
                ) : null}
                <button
                  type="button"
                  data-testid="version-commit-row"
                  aria-selected={active}
                  title={label}
                  onClick={() => setSelected(row.id)}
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
                          HEAD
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
                      {timeOf(row.created_at)} · {row.author}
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
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
        {selectedCommit ? (
          <>
            <div className="flex items-start gap-3 border-b border-line-soft pb-3">
              <div className="min-w-0">
                <h2
                  className="break-words text-body font-semibold text-ink [overflow-wrap:anywhere]"
                  title={selectedCommit.message}
                >
                  {humanCommitMessage(selectedCommit.message)}
                </h2>
                <p className="text-meta text-ink-3">
                  {localDateTime(selectedCommit.created_at)} · {selectedCommit.author}
                </p>
              </div>
              <span className="flex-1" />
              <div className="relative">
                <Button size="xs" variant="secondary" onClick={() => setTagOpen((open) => !open)}>
                  <Label width={12} height={12} aria-hidden="true" />
                  标记这一版
                </Button>
                {tagOpen ? (
                  <div className="absolute right-0 top-8 z-10 flex w-56 gap-1 rounded-card bg-surface p-2 shadow-card">
                    <input
                      aria-label="标记名称"
                      value={tagging}
                      onChange={(event) => setTagging(event.target.value)}
                      placeholder="完稿 / 投稿版"
                      className="h-7 min-w-0 flex-1 rounded-control border border-line bg-field px-2 text-ui"
                    />
                    <Button
                      size="xs"
                      variant="primary"
                      onClick={() => void addTag(selectedCommit.id, tagging)}
                    >
                      保存
                    </Button>
                  </div>
                ) : null}
              </div>
            </div>

            <div className="flex items-center gap-2 py-3 text-ui text-ink-2">
              对比
              <select
                aria-label="对比对象"
                className="h-7 rounded-control border border-line bg-field px-2 text-ui"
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

            {diffLoading ? <p className="text-ui text-ink-3">服务端正在算差异…</p> : null}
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

            <div className="flex items-center gap-3 pt-4">
              <Button
                size="sm"
                variant="primary"
                disabled={restoring !== null}
                onClick={() => void restore(selectedCommit.id)}
              >
                {restoring ? '正在回退…' : '确认回退正典'}
              </Button>
              <span className="text-meta text-ink-3">
                只回退结构化状态；正文、修订链与提案都不动。
              </span>
            </div>

            {(tagsByCommit.get(selectedCommit.id) ?? []).length > 0 ? (
              <div className="mt-3 flex flex-wrap items-center gap-1">
                {(tagsByCommit.get(selectedCommit.id) ?? []).map((name) => (
                  <button
                    key={name}
                    type="button"
                    onClick={() => void removeTag(name)}
                    className="rounded-chip bg-inset px-1.5 py-0.5 text-meta text-ink-2 shadow-[0_0_0_1px_var(--line)] hover:bg-hover"
                    title="删除这个标记"
                  >
                    {name} ×
                  </button>
                ))}
              </div>
            ) : null}
          </>
        ) : (
          <p className="text-ui text-ink-3">还没有提交。</p>
        )}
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
            .flatMap((field) => describeChange(collection.name, field, before[field], after[field], labels))
            .slice(0, 8);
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

/* ── 正文版本 ───────────────────────────────────────────────────────────── */

function ProseTab({ projectId }: { projectId: string }) {
  const [chapters, setChapters] = useState<StoryChapterRow[]>([]);
  const [selectedChapter, setSelectedChapter] = useState<string | null>(null);
  const [revisions, setRevisions] = useState<ChapterRevisionRow[]>([]);
  const [selectedRevision, setSelectedRevision] = useState<string | null>(null);
  const [preview, setPreview] = useState<ChapterRevisionDetail | null>(null);
  const [detail, setDetail] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);

  useEffect(() => {
    let live = true;
    void fetchChapters(projectId).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? result.detail : '章节读取失败');
        return;
      }
      setChapters(result.chapters);
      if (result.chapters.length > 0) setSelectedChapter(result.chapters[0].id);
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  useEffect(() => {
    if (!selectedChapter) return;
    let live = true;
    setRevisions([]);
    setSelectedRevision(null);
    setPreview(null);
    void fetchChapterRevisions(projectId, selectedChapter).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? result.detail : '修订读取失败');
        return;
      }
      setRevisions(result.revisions);
      const latest = result.revisions[result.revisions.length - 1];
      if (latest) setSelectedRevision(latest.id);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedChapter]);

  useEffect(() => {
    if (!selectedChapter || !selectedRevision) return;
    let live = true;
    void fetchChapterRevision(projectId, selectedChapter, selectedRevision).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? result.detail : '这一版读不出来');
        return;
      }
      setPreview(result.revision);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedChapter, selectedRevision]);

  const chapter = chapters.find((row) => row.id === selectedChapter) ?? null;
  const currentRevisionId = chapter?.current_revision_id ?? '';

  const restoreProse = useCallback(async () => {
    if (!chapter || !preview) return;
    setRestoring(true);
    setNotice(null);
    const tree = await fetchDocumentTree(projectId);
    if (tree.kind !== 'ok') {
      setRestoring(false);
      setNotice(tree.kind === 'failed' ? tree.detail : '读不到文稿目录');
      return;
    }
    const document = tree.documents.find((row) => row.path === chapter.note_path);
    if (!document) {
      setRestoring(false);
      setNotice('这一章对应的文件不在文稿目录里');
      return;
    }
    const current = await readDocument(projectId, document.document_id);
    if (current.kind !== 'ok') {
      setRestoring(false);
      setNotice(current.kind === 'failed' ? current.detail : '读不到当前正文');
      return;
    }
    const saved = await saveDocument(projectId, {
      documentId: document.document_id,
      content: preview.content,
      expectedFingerprint: current.fingerprint,
      operationId: newOperationId(),
    });
    setRestoring(false);
    if (saved.kind !== 'ok') {
      setNotice(saved.kind === 'failed' ? saved.detail : '写回没有完成');
      return;
    }
    setNotice('已写回这一版正文，并产生一条新修订。');
  }, [chapter, preview, projectId]);

  return (
    <div className={SPLIT_LAYOUT} data-testid="version-prose">
      <div className={SPLIT_LIST}>
        <div className="min-h-0 flex-1 overflow-auto py-1">
          {detail ? <p className="px-3 py-2 text-ui text-orange">{detail}</p> : null}
          {chapters.map((row, index) => (
            <button
              key={row.id}
              type="button"
              data-testid="version-chapter-row"
              aria-selected={row.id === selectedChapter}
              onClick={() => setSelectedChapter(row.id)}
              className={
                row.id === selectedChapter
                  ? 'flex w-full items-center gap-2 bg-accent-tint px-3 py-1.5 text-left text-ui text-accent-ink'
                  : 'flex w-full items-center gap-2 px-3 py-1.5 text-left text-ui text-ink hover:bg-hover'
              }
            >
              <Page width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
              <span className="w-5 shrink-0 font-mono text-meta text-ink-3">
                {String(index + 1).padStart(2, '0')}
              </span>
              <span className="truncate">{row.title}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="min-h-0 min-w-0 overflow-auto px-5 py-4">
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
        {chapter ? (
          <>
            <h2 className="text-body font-semibold text-ink">{chapter.title}</h2>
            <p className="text-meta text-ink-3">
              当前修订 <span className="font-mono">{currentRevisionId.slice(-8)}</span>
            </p>
            <div className="mt-3 flex flex-col gap-1" data-testid="version-revision-list">
              {[...revisions].reverse().map((row) => {
                const active = row.id === selectedRevision;
                const isCurrent = row.id === currentRevisionId;
                return (
                  <button
                    key={row.id}
                    type="button"
                    aria-selected={active}
                    onClick={() => setSelectedRevision(row.id)}
                    className={
                      active
                        ? 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control bg-accent-tint px-2.5 py-1.5 text-left'
                        : 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control px-2.5 py-1.5 text-left hover:bg-hover'
                    }
                  >
                    <span>
                      <span className="block font-mono text-meta text-ink-3">
                        {localDateTime(row.created_at)}
                      </span>
                      <span className="block text-meta text-ink-2">
                        {row.author} · {row.content_length} 字
                      </span>
                    </span>
                    {isCurrent ? (
                      <span className="rounded-chip bg-accent-tint px-1 text-meta text-accent-ink">
                        当前
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
            {preview ? (
              <div className="mt-3 max-h-56 overflow-auto rounded-card bg-inset px-3 py-2.5 text-ui leading-relaxed text-ink-2">
                {preview.content.split(/\n{2,}/).filter(Boolean).map((paragraph, index) => (
                  <p key={index} className="mb-2 last:mb-0">
                    {paragraph}
                  </p>
                ))}
              </div>
            ) : null}
            <div className="flex items-center gap-3 pt-4">
              <Button
                size="sm"
                variant="secondary"
                disabled={restoring || !preview || selectedRevision === currentRevisionId}
                onClick={() => void restoreProse()}
              >
                {restoring ? '正在写回…' : '恢复这段正文'}
              </Button>
              <span className="text-meta text-ink-3">
                会写回文件并产生一条新修订；当前这一版不会丢。
              </span>
            </div>
          </>
        ) : (
          <p className="text-ui text-ink-3">还没有章节。</p>
        )}
      </div>
    </div>
  );
}

/* ── 蓝图版本 ───────────────────────────────────────────────────────────── */

function BlueprintTab({ projectId }: { projectId: string }) {
  const [scopes, setScopes] = useState<BlueprintChapterSummary[]>([]);
  const [selectedScope, setSelectedScope] = useState<string>('book');
  const [revisions, setRevisions] = useState<BlueprintRevisionSummary[]>([]);
  const [selectedRevision, setSelectedRevision] = useState<string | null>(null);
  const [preview, setPreview] = useState<BlueprintRevisionDetail | null>(null);
  const [detail, setDetail] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);

  useEffect(() => {
    let live = true;
    // 服务端把 limit 卡在 1..50；传 100 会被 422 拒掉，面板只会显示一句"读取失败"。
    void fetchBlueprintChapters(projectId, { limit: 50 }).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(
          result.kind === 'refused'
            ? result.message
            : result.kind === 'failed'
              ? result.detail
              : '蓝图范围读取失败',
        );
        return;
      }
      setScopes(result.value.items);
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  useEffect(() => {
    let live = true;
    setRevisions([]);
    setSelectedRevision(null);
    setPreview(null);
    void fetchBlueprintHistory(projectId, selectedScope, { limit: 50 }).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(
          result.kind === 'refused'
            ? result.message
            : result.kind === 'failed'
              ? result.detail
              : '蓝图版本读取失败',
        );
        return;
      }
      setRevisions(result.value.items);
      if (result.value.items.length > 0) setSelectedRevision(result.value.items[0].id);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedScope]);

  useEffect(() => {
    if (!selectedRevision) return;
    let live = true;
    void fetchBlueprintRevision(projectId, selectedRevision).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setDetail(result.kind === 'failed' ? result.detail : '这一版读不出来');
        return;
      }
      setPreview(result.value);
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedRevision]);

  const restore = useCallback(async () => {
    if (!preview) return;
    setRestoring(true);
    setNotice(null);
    const current = await fetchBlueprintCurrent(projectId, selectedScope);
    if (current.kind !== 'ok') {
      setRestoring(false);
      setNotice(current.kind === 'failed' ? current.detail : '读不到当前蓝图');
      return;
    }
    const result = await restoreBlueprintRevision(projectId, {
      revision_id: preview.id,
      expected_current_hash: current.value.content_hash,
      expected_adopted_revision_id: current.value.adopted_revision_id,
      operation_id: newOperationId(),
    });
    setRestoring(false);
    if (result.kind !== 'ok') {
      setNotice(result.kind === 'unknown' ? result.detail : '恢复没有完成');
      return;
    }
    setNotice('已按这一版新增一个采用版本。');
  }, [preview, projectId, selectedScope]);

  const scopeLabel = (scopeKey: string) => {
    if (scopeKey === 'book') return '全书蓝图';
    const chapter = scopes.find((row) => row.scope_key === scopeKey);
    return chapter?.title ?? scopeKey;
  };

  return (
    <div className={SPLIT_LAYOUT} data-testid="version-blueprint">
      <div className={SPLIT_LIST}>
        <div className="min-h-0 flex-1 overflow-auto py-1">
          {detail ? <p className="px-3 py-2 text-ui text-orange">{detail}</p> : null}
          <button
            type="button"
            aria-selected={selectedScope === 'book'}
            onClick={() => setSelectedScope('book')}
            className={
              selectedScope === 'book'
                ? 'flex w-full items-center gap-2 bg-accent-tint px-3 py-1.5 text-left text-ui text-accent-ink'
                : 'flex w-full items-center gap-2 px-3 py-1.5 text-left text-ui text-ink hover:bg-hover'
            }
          >
            <BookStack width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
            全书蓝图
          </button>
          {scopes.map((row, index) => (
            <button
              key={row.scope_key}
              type="button"
              data-testid="version-blueprint-scope"
              aria-selected={row.scope_key === selectedScope}
              onClick={() => setSelectedScope(row.scope_key)}
              className={
                row.scope_key === selectedScope
                  ? 'flex w-full items-center gap-2 bg-accent-tint px-3 py-1.5 text-left text-ui text-accent-ink'
                  : 'flex w-full items-center gap-2 px-3 py-1.5 text-left text-ui text-ink hover:bg-hover'
              }
            >
              <Page width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
              <span className="w-5 shrink-0 font-mono text-meta text-ink-3">
                {String(index + 1).padStart(2, '0')}
              </span>
              <span className="truncate">{row.title}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="min-h-0 min-w-0 overflow-auto px-5 py-4">
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
        <h2 className="text-body font-semibold text-ink">{scopeLabel(selectedScope)}</h2>
        <div className="mt-3 flex flex-col gap-1" data-testid="version-blueprint-revisions">
          {revisions.map((row) => {
            const active = row.id === selectedRevision;
            return (
              <button
                key={row.id}
                type="button"
                aria-selected={active}
                onClick={() => setSelectedRevision(row.id)}
                className={
                  active
                    ? 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control bg-accent-tint px-2.5 py-1.5 text-left'
                    : 'grid grid-cols-[1fr_auto] items-center gap-2 rounded-control px-2.5 py-1.5 text-left hover:bg-hover'
                }
              >
                <span>
                  <span className="block font-mono text-meta text-ink-3">
                    {localDateTime(row.adopted_at || row.created_at)}
                  </span>
                  <span className="block text-meta text-ink-2">
                    {String(row.source?.kind ?? '手工调整')}
                  </span>
                </span>
                <span className="font-mono text-meta text-ink-3">{row.id.slice(-8)}</span>
              </button>
            );
          })}
          {revisions.length === 0 ? <p className="text-ui text-ink-3">这个范围还没有采用版本。</p> : null}
        </div>
        {preview ? (
          <div className="mt-3 max-h-56 overflow-auto rounded-card bg-inset px-3 py-2.5 text-ui leading-relaxed text-ink-2">
            <BlueprintPreview content={preview.content} />
          </div>
        ) : null}
        <div className="flex items-center gap-3 pt-4">
          <Button
            size="sm"
            variant="secondary"
            disabled={restoring || !preview}
            onClick={() => void restore()}
          >
            {restoring ? '正在恢复…' : '恢复这一版'}
          </Button>
          <span className="text-meta text-ink-3">
            按这一版内容新增一个采用版本；当前这一版不会丢。
          </span>
        </div>
      </div>
    </div>
  );
}

function BlueprintPreview({ content }: { content: BlueprintContent }) {
  const entries = Object.entries(content ?? {}).filter(([, value]) => {
    if (value === null || value === undefined || value === '') return false;
    if (Array.isArray(value)) return value.length > 0;
    return true;
  });
  if (entries.length === 0) return <p className="text-ink-3">这一版是空的。</p>;
  return (
    <>
      {entries.slice(0, 12).map(([key, value]) => (
        <p key={key} className="mb-1 last:mb-0">
          <span className="text-ink-3">{key}：</span>
          {typeof value === 'string' ? value : JSON.stringify(value)}
        </p>
      ))}
    </>
  );
}

/* ── 提案收件箱 ─────────────────────────────────────────────────────────── */

function ProposalsTab({
  projectId,
  onOpenBlueprint,
}: {
  projectId: string;
  onOpenBlueprint?: (scopeKey: string) => void;
}) {
  const [proposals, setProposals] = useState<PendingProposal[]>([]);
  const [canon, setCanon] = useState<CanonProposal[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<{
    draft: BlueprintContent;
    current: BlueprintCurrent;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    const [blueprints, canonResult] = await Promise.all([
      fetchPendingProposals(projectId),
      fetchPendingCanonProposals(projectId),
    ]);
    setLoading(false);
    if (blueprints.kind !== 'ok') {
      setError(blueprints.kind === 'failed' ? blueprints.detail : '提案读取失败');
      return;
    }
    setError('');
    setProposals(blueprints.proposals);
    setCanon(canonResult.kind === 'ok' ? canonResult.proposals : []);
    setSelected((current) =>
      current && blueprints.proposals.some((row) => row.id === current)
        ? current
        : (blueprints.proposals[0]?.id ?? null),
    );
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const selectedProposal = proposals.find((row) => row.id === selected) ?? null;

  useEffect(() => {
    if (!selectedProposal) {
      setDetail(null);
      return;
    }
    let live = true;
    void Promise.all([
      fetchBlueprintDraft(projectId, selectedProposal.id),
      fetchBlueprintCurrent(projectId, selectedProposal.scope_key),
    ]).then(([draft, current]) => {
      if (!live) return;
      if (draft.kind !== 'ok' || current.kind !== 'ok') {
        setError('这一条提案读不出来');
        setDetail(null);
        return;
      }
      setDetail({ draft: draft.value.content, current: current.value });
    });
    return () => {
      live = false;
    };
    // selectedProposal 每次渲染都是新对象；用 id 当依赖。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, selected]);

  const adopt = useCallback(async () => {
    if (!selectedProposal) return;
    setBusy(true);
    setNotice(null);
    const current = await fetchBlueprintCurrent(projectId, selectedProposal.scope_key);
    if (current.kind !== 'ok') {
      setBusy(false);
      setNotice('读不到当前蓝图');
      return;
    }
    const result = await adoptBlueprintDraft(projectId, {
      draft_id: selectedProposal.id,
      expected_draft_revision: selectedProposal.revision,
      expected_current_hash: current.value.content_hash,
      expected_adopted_revision_id: current.value.adopted_revision_id,
      operation_id: newOperationId(),
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setNotice(result.kind === 'unknown' ? result.detail : '采用没有完成');
      return;
    }
    setNotice('已采用这一版蓝图。');
    await load();
  }, [projectId, selectedProposal, load]);

  const reject = useCallback(async () => {
    if (!selectedProposal) return;
    setBusy(true);
    setNotice(null);
    const result = await rejectBlueprintProposal(projectId, selectedProposal.id, {
      expected_draft_revision: selectedProposal.revision,
      operation_id: newOperationId(),
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setNotice(result.kind === 'unknown' ? result.detail : '驳回没有完成');
      return;
    }
    setNotice('已驳回这一条提案。');
    await load();
  }, [projectId, selectedProposal, load]);

  const copyToEdit = useCallback(() => {
    if (!selectedProposal || !detail) return;
    // 种子交给蓝图工作区去种：它读完 current 之后才种，否则会被编辑器挂载时的基线覆盖。
    useBlueprintStore
      .getState()
      .requestCopyToEdit(projectId, selectedProposal.scope_key, detail.draft);
    onOpenBlueprint?.(selectedProposal.scope_key);
  }, [selectedProposal, detail, projectId, onOpenBlueprint]);

  const total = proposals.length + canon.length;

  return (
    <div className={SPLIT_LAYOUT} data-testid="version-proposals">
      <div className={SPLIT_LIST}>
        <div className="shrink-0 border-b border-line-soft px-3 py-2 text-meta text-ink-3">
          {loading ? '读取中…' : `${total} 条待确认 · ${proposals.length} 条蓝图 · ${canon.length} 条正典`}
        </div>
        <div className="min-h-0 flex-1 overflow-auto py-1">
          {error ? <p className="px-3 py-2 text-ui text-orange">{error}</p> : null}
          {proposals.map((row) => (
            <button
              key={row.id}
              type="button"
              data-testid="version-proposal-row"
              aria-selected={row.id === selected}
              onClick={() => setSelected(row.id)}
              className={
                row.id === selected
                  ? 'flex w-full flex-col gap-1 bg-accent-tint px-3 py-2 text-left'
                  : 'flex w-full flex-col gap-1 px-3 py-2 text-left hover:bg-hover'
              }
            >
              <span className="flex items-center gap-1">
                <Book width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
                <span className="truncate text-ui text-ink">{row.scope_label}</span>
                <span className="flex-1" />
                <span
                  className={
                    row.freshness.state === 'fresh'
                      ? 'rounded-chip bg-green/15 px-1 text-meta text-green'
                      : 'rounded-chip bg-orange/15 px-1 text-meta text-orange'
                  }
                >
                  {row.freshness.state === 'fresh' ? '有效' : '已过期'}
                </span>
              </span>
              <span className="text-meta text-ink-3">
                {row.origin === 'ai' ? 'Agent 提案' : '手工副本'} · {localDateTime(row.updated_at)}
              </span>
            </button>
          ))}
          {canon.map((row) => (
            <div
              key={row.id}
              data-testid="version-canon-proposal-row"
              className="flex flex-col gap-1 px-3 py-2"
            >
              <span className="flex items-center gap-1">
                <GitCommit width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
                <span className="truncate text-ui text-ink">{row.kind}</span>
              </span>
              <span className="text-meta text-ink-3">
                正典提案 · {localDateTime(row.created_at)} · 在对话里确认
              </span>
            </div>
          ))}
          {!loading && total === 0 ? (
            <p className="px-3 py-2 text-ui text-ink-3">没有待确认的提案。</p>
          ) : null}
        </div>
      </div>
      <div className="min-h-0 min-w-0 overflow-auto px-5 py-4">
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
        {selectedProposal ? (
          <>
            <h2 className="text-body font-semibold text-ink">{selectedProposal.scope_label}</h2>
            <p className="text-meta text-ink-3">
              {selectedProposal.origin === 'ai' ? 'Agent 提案' : '手工副本'} ·{' '}
              {localDateTime(selectedProposal.updated_at)} ·{' '}
              {selectedProposal.freshness.state === 'fresh' ? '基于当前蓝图' : '基于旧版蓝图'}
            </p>
            {detail ? (
              <div className="mt-3" data-testid="version-proposal-diff">
                <BlueprintDiff before={detail.current.content} after={detail.draft} />
              </div>
            ) : (
              <p className="mt-3 text-ui text-ink-3">正在读取差异…</p>
            )}
            <div className="flex items-center gap-3 pt-4">
              <Button size="sm" variant="primary" disabled={busy} onClick={() => void adopt()}>
                {busy ? '正在处理…' : '采用这一版'}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={busy || !detail || !onOpenBlueprint}
                onClick={copyToEdit}
              >
                以此提案编辑
              </Button>
              <Button size="sm" variant="quiet" disabled={busy} onClick={() => void reject()}>
                驳回
              </Button>
              <span className="text-meta text-ink-3">
                采用会新增一个蓝图版本；当前这一版不会丢。
              </span>
            </div>
          </>
        ) : (
          <p className="text-ui text-ink-3">
            {canon.length > 0
              ? '正典提案在对话里确认；这里只列出它们，避免它们悄悄挂着。'
              : '没有待确认的提案。'}
          </p>
        )}
      </div>
    </div>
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

function BlueprintDiff({
  before,
  after,
}: {
  before: BlueprintContent;
  after: BlueprintContent;
}) {
  const left = (before ?? {}) as unknown as Record<string, unknown>;
  const right = (after ?? {}) as unknown as Record<string, unknown>;
  const keys = new Set([...Object.keys(left), ...Object.keys(right)]);
  const changed = [...keys].filter(
    (key) => JSON.stringify(left[key]) !== JSON.stringify(right[key]),
  );
  if (changed.length === 0) return <p className="text-ui text-ink-3">这一版与当前蓝图没有差异。</p>;
  return (
    <div className="flex flex-col gap-1">
      {changed.map((key) => (
        <div key={key} className="rounded-control bg-inset px-2 py-1.5 text-ui">
          <p className="text-meta text-ink-3">{key}</p>
          <p className="mt-1 font-mono text-meta">
            <span className="text-red line-through">{show(left[key])}</span>
            {' → '}
            <span className="text-green">{show(right[key])}</span>
          </p>
        </div>
      ))}
    </div>
  );
}
