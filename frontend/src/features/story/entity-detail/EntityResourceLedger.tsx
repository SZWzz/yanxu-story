import { authorErrorDetail } from '../../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import { NavArrowDown } from 'iconoir-react';

import { Button } from '../../../components/ui/Button';
import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { cn } from '../../../lib/utils';
import {
  acceptStoryChangesetProposal,
  fetchChapters,
  fetchEntityResources,
  recordEntityResourceDelta,
  rejectStoryChangesetProposal,
  type StoryChapterRow,
  type StoryEntityResourcesResponse,
} from '../../../services/story';

const CATEGORY_OPTIONS = [
  { id: 'weapon', label: '随身武器' },
  { id: 'injury', label: '生理状态 / 伤病' },
  { id: 'consumable', label: '消耗品 / 凭据' },
  { id: 'asset', label: '携带资产' },
  { id: 'item', label: '随身物品' },
];

const STATUS_BADGE_OPTIONS = [
  { id: 'holding', label: '持有中' },
  { id: 'limited', label: '受限中' },
  { id: 'depleted', label: '已耗尽' },
  { id: 'active', label: '有效' },
  { id: 'recovered', label: '已痊愈' },
];

function badgeClass(badge: string): string {
  if (badge === 'holding' || badge === 'active' || badge === 'recovered') {
    return 'border-green/25 bg-green-tint text-green';
  }
  if (badge === 'limited') {
    return 'border-orange/25 bg-orange-tint text-orange';
  }
  return 'border-line bg-inset text-ink-3';
}

export function EntityResourceLedger({
  projectId,
  entityId,
  entityName,
}: {
  projectId: string;
  entityId: string;
  entityName: string;
}) {
  const [chapters, setChapters] = useState<StoryChapterRow[]>([]);
  const [upToChapterId, setUpToChapterId] = useState<string>('');
  const [ledger, setLedger] = useState<StoryEntityResourcesResponse | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [proposalBusyId, setProposalBusyId] = useState<string | null>(null);
  const [form, setForm] = useState({
    name: '',
    category: 'item',
    chapterId: '',
    valueAfter: '',
    statusBadge: 'holding',
    note: '',
    message: '',
  });
  const reqRef = useRef(0);

  const loadLedger = useCallback(async (chapterFilter: string) => {
    if (typeof fetchEntityResources !== 'function') return;
    const req = ++reqRef.current;
    setLoading(true);
    setLoadError(null);
    try {
      const res = await fetchEntityResources(projectId, entityId, chapterFilter || undefined);
      if (req !== reqRef.current) return;
      setLoading(false);
      if (res.kind === 'ok') {
        setLedger(res.ledger);
      } else {
        setLoadError(
          res.kind === 'unauthorized'
            ? '登录状态已失效，无法读取资源账本。'
            : authorErrorDetail(res.detail),
        );
      }
    } catch (error) {
      if (req !== reqRef.current) return;
      setLoading(false);
      setLoadError(error instanceof Error ? error.message : '读取资源账本失败，请稍后重试。');
    }
  }, [projectId, entityId]);

  useEffect(() => {
    setUpToChapterId('');
    setLedger(null);
    setNotice(null);
    if (typeof fetchChapters === 'function') {
      void fetchChapters(projectId)
        .then((res) => {
          if (res.kind === 'ok') setChapters(res.chapters);
        })
        .catch(() => {});
    }
    void loadLedger('');
    return () => { reqRef.current += 1; };
  }, [projectId, entityId, loadLedger]);

  const submitDelta = async () => {
    if (!form.name.trim() || saving) return;
    const commitMsg =
      form.message.trim() ||
      `更新「${form.name.trim()}」状态为「${form.valueAfter.trim() || form.statusBadge}」`;
    setSaving(true);
    setNotice(null);
    const res = await recordEntityResourceDelta(projectId, entityId, {
      name: form.name.trim(),
      category: form.category,
      chapterId: form.chapterId || undefined,
      valueAfter: form.valueAfter.trim(),
      statusBadge: form.statusBadge,
      note: form.note.trim(),
      message: commitMsg,
    });
    setSaving(false);
    if (res.kind === 'ok') {
      setAdding(false);
      setForm({ name: '', category: 'item', chapterId: '', valueAfter: '', statusBadge: 'holding', note: '', message: '' });
      setNotice(`已记录资源变更（修改记录 ${res.storyCommit.id}）。`);
      void loadLedger(upToChapterId);
    } else {
      setNotice(res.kind === 'refused' ? `未能入账：${res.message}` : '记录资源变更失败。');
    }
  };

  const handleProposal = async (proposalId: string, accept: boolean) => {
    setProposalBusyId(proposalId);
    setNotice(null);
    const res = accept
      ? await acceptStoryChangesetProposal(projectId, proposalId)
      : await rejectStoryChangesetProposal(projectId, proposalId);
    setProposalBusyId(null);
    if (res.kind === 'ok') {
      setNotice(accept ? '已入账，详情可在修改记录中查看。' : '已暂不处理该资源提案。');
      void loadLedger(upToChapterId);
    } else {
      setNotice(res.kind === 'refused' ? `处理提案失败：${res.message}` : '处理提案未送达。');
    }
  };

  return (
    <details
      open
      className="group mt-4 rounded-card border border-line-soft bg-inset/60 p-3"
      data-testid="entity-resource-ledger"
    >
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-ui font-semibold text-ink [&::-webkit-details-marker]:hidden">
        <span>动态资源与状态账本（{entityName}）</span>
        <NavArrowDown className="size-4 shrink-0 text-ink-3 transition-transform duration-150 group-open:rotate-180" aria-hidden />
      </summary>
      <div className="mt-2 grid gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <ProjectSelect
            label="视角章"
            ariaLabel="资源账本视角章"
            className="min-w-[160px]"
            value={upToChapterId}
            options={[
              { id: '', label: '最新全书进度' },
              ...chapters.map((ch) => ({ id: ch.id, label: ch.title })),
            ]}
            onChange={(value) => {
              const next = value ?? '';
              setUpToChapterId(next);
              void loadLedger(next);
            }}
          />
          <Button
            size="xs"
            variant="secondary"
            className="ml-auto"
            onClick={() => setAdding((v) => !v)}
          >
            {adding ? '收起登记' : '+ 登记变更'}
          </Button>
        </div>

        {notice ? <p role="status" className="text-meta text-ink-2">{notice}</p> : null}
        {loading ? <p role="status" className="text-meta text-ink-3">读取动态资源账本中…</p> : null}
        {loadError ? (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-red/25 bg-red-tint/40 px-2.5 py-2 text-meta text-red">
            <span>资源账本读取失败：{loadError}</span>
            <Button size="xs" variant="quiet" onClick={() => void loadLedger(upToChapterId)}>
              重新读取
            </Button>
          </div>
        ) : null}

        {!loadError && ledger && ledger.items.length === 0 ? (
          <p className="text-meta text-ink-3">尚未登记随身物品、伤病或消耗品状态。</p>
        ) : null}

        {ledger && ledger.items.length > 0 ? (
          <div className="grid gap-2">
            {new Set(ledger.items.map((item) => item.category)).size > 1 ? (
              <div className="flex flex-wrap gap-1" role="group" aria-label="按资源分类筛选">
                {[
                  { id: 'all', label: `全部（${ledger.items.length}）` },
                  ...CATEGORY_OPTIONS.filter((opt) => ledger.items.some((it) => it.category === opt.id)),
                ].map((opt) => (
                  <Button
                    key={opt.id}
                    size="xs"
                    variant={categoryFilter === opt.id ? 'primary' : 'quiet'}
                    aria-pressed={categoryFilter === opt.id}
                    onClick={() => setCategoryFilter(opt.id)}
                  >
                    {opt.label}
                  </Button>
                ))}
              </div>
            ) : null}
            <div className="overflow-x-auto rounded-card border border-line bg-surface">
              <table className="w-full border-collapse text-left text-meta">
                <thead className="border-b border-line-soft bg-inset/70 text-ink-2">
                  <tr>
                    <th className="px-2.5 py-2 font-medium">资源 / 状态项</th>
                    <th className="px-2.5 py-2 font-medium">当前值 / 数量</th>
                    <th className="px-2.5 py-2 font-medium">最近变更来源</th>
                    <th className="px-2.5 py-2 font-medium">状态</th>
                    <th className="px-2.5 py-2 font-medium text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {ledger.items
                    .filter((item) => categoryFilter === 'all' || item.category === categoryFilter)
                    .map((item) => (
                      <tr key={item.resource_id} className="border-b border-line-soft transition-colors last:border-b-0 hover:bg-hover/40">
                        <td className="px-2.5 py-2">
                          <div className="font-medium text-ink">{item.name}</div>
                          <div className="text-ink-3">{item.category_label}</div>
                        </td>
                        <td className="px-2.5 py-2 text-ink numeric">
                          {item.value_after || (item.quantity_after != null ? `${item.quantity_after}${item.unit}` : '—')}
                        </td>
                        <td className="px-2.5 py-2 text-ink-2">
                          {[item.latest_chapter_title, item.latest_note].filter(Boolean).join(' · ') || '手工录入'}
                        </td>
                        <td className="px-2.5 py-2">
                          <span className={cn('rounded-full border px-2 py-0.5 text-meta font-medium', badgeClass(item.status_badge))}>
                            {item.status_label}
                          </span>
                        </td>
                        <td className="px-2.5 py-2 text-right">
                          <Button
                            size="xs"
                            variant="quiet"
                            aria-label={`变更资源 ${item.name}`}
                            onClick={() => {
                              setForm({
                                name: item.name,
                                category: item.category,
                                chapterId: '',
                                valueAfter: item.value_after || '',
                                statusBadge: item.status_badge || 'holding',
                                note: '',
                                message: `更新「${item.name}」状态`,
                              });
                              setAdding(true);
                            }}
                          >
                            变更
                          </Button>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        {adding ? (
          <div className="grid gap-2 rounded-control border border-line bg-surface p-2.5 sm:grid-cols-2" aria-label="登记资源变更">
            <ProjectTextField
              label="资源或伤病名称"
              ariaLabel="资源或伤病名称"
              value={form.name}
              placeholder="例如：通行火漆令 / 左肩箭伤"
              onChange={(name) => setForm((c) => ({ ...c, name }))}
            />
            <ProjectSelect
              label="分类"
              ariaLabel="资源分类"
              value={form.category}
              options={CATEGORY_OPTIONS}
              onChange={(category) => setForm((c) => ({ ...c, category: category ?? c.category }))}
            />
            <ProjectTextField
              label="变更后状态/数量"
              ariaLabel="变更后状态数量"
              value={form.valueAfter}
              placeholder="例如：剩余 0 枚 / 120 两"
              onChange={(valueAfter) => setForm((c) => ({ ...c, valueAfter }))}
            />
            <ProjectSelect
              label="状态标签"
              ariaLabel="资源状态标签"
              value={form.statusBadge}
              options={STATUS_BADGE_OPTIONS}
              onChange={(statusBadge) => setForm((c) => ({ ...c, statusBadge: statusBadge ?? c.statusBadge }))}
            />
            <ProjectSelect
              label="发生章节"
              ariaLabel="资源发生章节"
              value={form.chapterId}
              options={[
                { id: '', label: '不限章节' },
                ...chapters.map((ch) => ({ id: ch.id, label: ch.title })),
              ]}
              onChange={(chapterId) => setForm((c) => ({ ...c, chapterId: chapterId ?? '' }))}
            />
            <ProjectTextField
              label="变更摘要"
              ariaLabel="资源变更摘要"
              value={form.note}
              placeholder="例如：第 7 章交予守卫"
              onChange={(note) => setForm((c) => ({ ...c, note }))}
            />
            <ProjectTextField
              label="修改说明"
              ariaLabel="资源修改说明"
              className="sm:col-span-2"
              value={form.message}
              placeholder="例如：记录第七章消耗通行火漆令"
              onChange={(message) => setForm((c) => ({ ...c, message }))}
            />
            <div className="flex justify-end gap-2 sm:col-span-2">
              <Button size="xs" variant="ghost" disabled={saving} onClick={() => setAdding(false)}>取消</Button>
              <Button
                size="xs"
                variant="primary"
                disabled={saving || !form.name.trim()}
                onClick={() => void submitDelta()}
              >
                {saving ? '入账中…' : '确认登记并保存记录'}
              </Button>
            </div>
          </div>
        ) : null}

        {ledger && ledger.pending_proposals.length > 0 ? (
          <div
            className="grid gap-2 rounded-control border border-accent/30 bg-surface p-2.5 text-meta"
            data-testid="resource-pending-proposals"
          >
            {ledger.pending_proposals.map((prop) => (
              <div key={prop.proposal_id} className="grid gap-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <strong className="text-ink">待确认设定变更提案</strong>
                  <span className="rounded-full bg-inset px-2 py-0.5 text-accent">需作者确认才改写设定</span>
                </div>
                <ul className="space-y-1 text-ink-2">
                  {prop.actions.map((act, idx) => (
                    <li key={`${prop.proposal_id}-${idx}`}>
                      <strong>{act.name}</strong> → {act.value_after || act.status_badge}
                      {act.evidence_paragraph ? `（证据：第 ${act.evidence_paragraph} 段）` : ''}
                      {act.note ? ` · ${act.note}` : ''}
                    </li>
                  ))}
                </ul>
                <div className="flex flex-wrap justify-end gap-2">
                  <Button
                    size="xs"
                    variant="secondary"
                    disabled={proposalBusyId === prop.proposal_id}
                    onClick={() => void handleProposal(prop.proposal_id, false)}
                  >
                    暂不处理
                  </Button>
                  <Button
                    size="xs"
                    variant="primary"
                    disabled={proposalBusyId === prop.proposal_id}
                    onClick={() => void handleProposal(prop.proposal_id, true)}
                  >
                    确认入账并保存记录
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </details>
  );
}
