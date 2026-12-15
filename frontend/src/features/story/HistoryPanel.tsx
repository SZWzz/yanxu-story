import { useEffect, useRef, useState } from 'react';
import { AlertDialog } from '@heroui/react';

import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { useHistoryStore } from '../../state/history';
import type { CommitRow } from '../../services/history';

import './material-management-heroui.css';

/**
 * The story history face (T18「历史的工作面」，§10.1 链路里「Story Commit」那一步).
 *
 * A commit is a snapshot of the **structured** canon, so the two things this panel must
 * never do are: assemble a diff locally (the numbers the author confirms a restore on are
 * `diff_commit`'s own, from the code that will perform it), and let "回到这一版" read as
 * undoing the prose. It does not — Markdown files stay as they are, which the confirmation
 * says out loud before a single write happens.
 */

const COLLECTION_LABELS: Record<string, string> = {
  entities: '设定',
  relationships: '关系',
  blueprint_heads: '蓝图采用',
  chapters: '章节',
  facts: '事实',
  threads: '伏笔',
  audits: '审阅',
  findings: '发现',
  waivers: '豁免',
  proposal_meta: '提案附注',
  jobs: '任务',
  job_events: '任务事件',
  // K02 导航层级（分类不是正典）/ K03 位置与阶段 / K04 认知与披露 / DEC-007 POV 名单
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

export function HistoryPanel({
  projectId,
  onOpenVersion,
}: {
  projectId: string;
  onOpenVersion?: () => void;
}) {
  const commits = useHistoryStore((state) => state.commits);
  const loading = useHistoryStore((state) => state.loading);
  const detail = useHistoryStore((state) => state.detail);
  const openDiffFor = useHistoryStore((state) => state.openDiffFor);
  const diff = useHistoryStore((state) => state.diff);
  const diffLoading = useHistoryStore((state) => state.diffLoading);
  const diffDetail = useHistoryStore((state) => state.diffDetail);
  const restoring = useHistoryStore((state) => state.restoring);
  const notice = useHistoryStore((state) => state.notice);
  const load = useHistoryStore((state) => state.load);
  const openDiff = useHistoryStore((state) => state.openDiff);
  const closeDiff = useHistoryStore((state) => state.closeDiff);
  const create = useHistoryStore((state) => state.create);
  const restore = useHistoryStore((state) => state.restore);
  const forgetProject = useHistoryStore((state) => state.forgetProject);

  const [pending, setPending] = useState<CommitRow | null>(null);
  const [message, setMessage] = useState('');
  const [creating, setCreating] = useState(false);
  const opener = useRef<HTMLElement | null>(null);

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  // HeroUI owns modal focus while open; return the author to the row action after closing.
  useEffect(() => {
    if (!pending) opener.current?.focus();
  }, [pending]);

  const askRestore = (row: CommitRow, trigger: HTMLElement) => {
    opener.current = trigger;
    setPending(row);
  };

  const changed = diff?.collections.filter((item) => item.added + item.removed + item.changed > 0) ?? [];

  const saveNewVersion = async () => {
    const submitted = message.trim();
    if (!submitted || creating) return;
    setCreating(true);
    try {
      const outcome = await create(submitted);
      if (outcome === 'ok') {
        // A refusal or unknown result must leave the author's explanation available.
        // If they edited it while the request was in flight, keep that newer text too.
        setMessage((current) => current === submitted ? '' : current);
      }
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto text-ui" data-testid="history-panel">
      {onOpenVersion ? (
        <div className="flex items-center justify-between gap-2 rounded-chip bg-inset px-2 py-1.5">
          <span className="text-meta text-ink-3">时间线、差异与正文版本在整页里看。</span>
          <Button size="xs" variant="secondary" onClick={onOpenVersion}>
            打开完整版本管理
          </Button>
        </div>
      ) : null}
      <div className="flex items-end gap-2 border-b border-line pb-2">
        <ProjectTextField
          label="本版说明"
          ariaLabel="本版说明"
          labelClassName="sr-only"
          className="min-w-0 flex-1"
          inputClassName="rounded-chip border border-line bg-inset px-2 py-1"
          placeholder="记一句话：这一版为什么值得留下"
          value={message}
          onChange={setMessage}
          onKeyDown={(event) => {
            if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
            event.preventDefault();
            void saveNewVersion();
          }}
        />
        <Button
          size="sm"
          disabled={!message.trim() || creating}
          onClick={() => void saveNewVersion()}
        >
          {creating ? '正在保存版本…' : '存为新版本'}
        </Button>
      </div>

      {detail ? (
        <p role="alert" className="text-orange">
          {detail}
        </p>
      ) : null}
      {notice ? (
        <p role="status" className="text-ink-2">
          {notice}
        </p>
      ) : null}

      <ul className="min-h-0 flex-1 overflow-auto" aria-label="故事版本列表">
        {commits.map((row) => (
          <li key={row.id} className="border-b border-line py-1.5" data-testid="history-commit-row">
            <div className="flex items-center gap-2">
              <span className="truncate font-medium">{row.message}</span>
              <span className="shrink-0 text-ink-3">{row.author}</span>
              <span className="shrink-0 text-ink-3">{row.created_at}</span>
              <span className="ml-auto flex shrink-0 items-center gap-1">
                <Button
                  size="xs"
                  variant="ghost"
                  onClick={() => (openDiffFor === row.id ? closeDiff() : void openDiff(projectId, row.id))}
                >
                  {openDiffFor === row.id ? '收起差异' : '看差异'}
                </Button>
                <Button
                  size="xs"
                  variant="secondary"
                  disabled={restoring !== null}
                  onClick={(event) => askRestore(row, event.currentTarget)}
                >
                  回到这一版
                </Button>
              </span>
            </div>
            <p className="text-meta text-ink-3">{row.id}</p>

            {openDiffFor === row.id ? (
              <div className="mt-1 rounded-chip border border-line bg-inset p-2" data-testid="history-diff">
                {diffLoading ? <p className="text-ink-3">服务端正在算差异…</p> : null}
                {diffDetail ? <p className="text-orange">{diffDetail}</p> : null}
                {diff && !diffLoading ? (
                  <>
                    {changed.length === 0 && !diff.projectChanged ? (
                      <p className="text-ink-3">这一版与当前的结构化状态没有差异。</p>
                    ) : (
                      <ul>
                        {changed.map((item) => (
                          <li key={item.name} data-testid={`history-collection-${item.name}`}>
                            {COLLECTION_LABELS[item.name] ?? item.name}：{item.added} 新增 · {item.removed} 删除 ·{' '}
                            {item.changed} 修改
                          </li>
                        ))}
                        {diff.projectChanged ? <li>项目本身也有变化</li> : null}
                      </ul>
                    )}
                  </>
                ) : null}
              </div>
            ) : null}
          </li>
        ))}
        {commits.length === 0 && !loading && !detail ? (
          <li className="py-2 text-ink-3">还没有一条提交：先审批一次会改动主设定的成果，或在这里「存为新版本」。</li>
        ) : null}
        {loading ? <li className="py-2 text-ink-3">读取中</li> : null}
      </ul>

      {pending ? (
        <AlertDialog.Backdrop
          isOpen
          isDismissable={false}
          isKeyboardDismissDisabled
          onOpenChange={(next) => { if (!next) setPending(null); }}
          className="fixed inset-0 z-50 bg-ink/30 p-4"
        >
          <AlertDialog.Container size="sm" className="w-full max-w-lg">
            <AlertDialog.Dialog
              aria-label="确认回到这一版"
              className="w-full rounded-control border border-line bg-surface p-3 shadow-md"
            >
              <AlertDialog.Header>
                <AlertDialog.Heading className="font-medium">
                  回到「{pending.message}」这一版？
                </AlertDialog.Heading>
              </AlertDialog.Header>
              <AlertDialog.Body className="mt-1 text-ui text-ink-2">
                <p>
                  恢复只回退结构化状态（设定、关系、事实、章节登记、提案与生成记录），
                  <span className="font-medium">不会</span>改写 Markdown 正文。
                  恢复前会自动存一版当前状态。
                </p>
              </AlertDialog.Body>
              <AlertDialog.Footer className="mt-2 flex items-center justify-end gap-2">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setPending(null);
                    closeDiff();
                  }}
                >
                  先不恢复
                </Button>
                <Button
                  size="sm"
                  disabled={restoring !== null}
                  onClick={() => {
                    const target = pending;
                    setPending(null);
                    void restore(target.id);
                  }}
                >
                  确认回到这一版
                </Button>
              </AlertDialog.Footer>
            </AlertDialog.Dialog>
          </AlertDialog.Container>
        </AlertDialog.Backdrop>
      ) : null}
    </div>
  );
}
