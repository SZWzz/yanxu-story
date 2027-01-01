import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { authorErrorDetail } from '../../lib/authorLabels';
import {
  backupDownloadUrl,
  createProjectBackup,
  fetchProjectBackups,
  importProjectBackup,
  restoreProjectBackup,
  type CreateBackupResult,
  type ProjectBackupItem,
  type RestoreBackupResult,
} from '../../services/backups';

type Operation = '备份' | '恢复' | '导入';
type Feedback = { error: boolean; text: string; restoredId?: string };
type ArchiveList =
  | { kind: 'loading' }
  | { kind: 'failed'; detail: string }
  | { kind: 'ready'; items: ProjectBackupItem[] };

interface Props {
  projectId: string;
  reloadToken: number;
  onReload: () => void;
  onSwitchProject?: (projectId: string) => void;
  switching: boolean;
  onBusyChange: (pending: boolean) => void;
}

function relativePath(path: string) {
  const normalized = path.replace(/\\/g, '/');
  const index = normalized.lastIndexOf('.storyide/backups/');
  return index < 0 ? normalized : normalized.slice(index);
}

export function WorkspaceBackups({ projectId, reloadToken, onReload, onSwitchProject, switching, onBusyChange }: Props) {
  const [list, setList] = useState<ArchiveList>({ kind: 'loading' });
  const [refresh, setRefresh] = useState(0);
  const [query, setQuery] = useState('');
  const [pending, setPending] = useState<Operation | null>(null);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [target, setTarget] = useState<ProjectBackupItem | null>(null);
  const [name, setName] = useState('');
  const fileInput = useRef<HTMLInputElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const result = useRef<HTMLDivElement>(null);
  const disabled = switching || pending !== null;

  useEffect(() => {
    let active = true;
    setList({ kind: 'loading' });
    setTarget(null);
    void fetchProjectBackups(projectId).then((response) => {
      if (!active) return;
      if (response.kind === 'ok') {
        setList({ kind: 'ready', items: response.backups });
        return;
      }
      setList({
        kind: 'failed',
        detail: response.kind === 'unauthorized' ? '需要登录才能查看备份列表。' : authorErrorDetail(response.detail),
      });
    });
    return () => { active = false; };
  }, [projectId, reloadToken, refresh]);

  useEffect(() => {
    if (!target) return;
    nameInput.current?.focus();
    nameInput.current?.select();
  }, [target]);

  useEffect(() => {
    if (feedback) result.current?.scrollIntoView?.({ block: 'nearest' });
  }, [feedback]);

  const run = async (
    action: Operation,
    request: () => Promise<CreateBackupResult | RestoreBackupResult>,
  ) => {
    if (disabled) return;
    setPending(action);
    onBusyChange(true);
    setFeedback(null);
    if (action !== '恢复') setTarget(null);
    try {
      const receipt = await request();
      if (receipt.kind === 'unauthorized') {
        setFeedback({ error: true, text: `请先登录，再${action}项目。` });
        return;
      }
      if (receipt.kind === 'failed') {
        setFeedback({ error: true, text: authorErrorDetail(receipt.detail) });
        return;
      }
      setTarget(null);
      setQuery('');
      if (receipt.kind === 'unconfirmed') {
        setFeedback({ error: true, text: receipt.detail });
      } else if ('restoredProjectId' in receipt) {
        setFeedback({ error: false, text: `已恢复为新项目「${receipt.name}」。`, restoredId: receipt.restoredProjectId });
      } else {
        setFeedback({ error: false, text: `已创建备份，保存于 ${relativePath(receipt.path)}` });
      }
      onReload();
    } finally {
      setPending(null);
      onBusyChange(false);
    }
  };

  const items = list.kind === 'ready' ? list.items : [];
  const canSearch = items.length > 6;
  const matches = canSearch
    ? items.filter((item) => item.filename.toLowerCase().includes(query.trim().toLowerCase()))
    : items;
  const restoredId = feedback?.restoredId;

  return (
    <section aria-label="项目备份与恢复" className="space-y-3 border-t border-line pt-4" data-testid="workspace-backups">
      <div className="space-y-1">
        <h3 className="text-ui font-semibold text-ink">项目备份与恢复</h3>
        <p className="text-meta text-ink-2">
          恢复或导入会新建项目，保留文稿、故事资料和交付文件，不会导入旧对话和授权记录。
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm" variant="accent" disabled={disabled} data-testid="workspace-backup-now"
          onClick={() => void run('备份', () => createProjectBackup(projectId))}
        >
          {pending === '备份' ? '正在备份…' : '立即备份当前项目'}
        </Button>
        <input
          ref={fileInput}
          type="file"
          accept=".zip,application/zip"
          className="hidden"
          aria-label="选择外部备份文件"
          disabled={disabled}
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = '';
            if (file) void run('导入', () => importProjectBackup(projectId, file));
          }}
        />
        <Button size="sm" variant="secondary" disabled={disabled} onClick={() => fileInput.current?.click()}>
          {pending === '导入' ? '正在导入…' : '导入外部备份…'}
        </Button>
        <Button size="sm" variant="quiet" disabled={disabled || list.kind === 'loading'} onClick={() => setRefresh((value) => value + 1)}>
          刷新列表
        </Button>
      </div>
      {feedback ? (
        <div
          ref={result} role={feedback.error ? 'alert' : 'status'} data-testid="workspace-backup-notice"
          className="flex flex-wrap items-center justify-between gap-2 rounded-control bg-field px-3 py-2 text-ui"
        >
          <span className={feedback.error ? 'break-words text-orange' : 'break-all text-ink'}>{feedback.text}</span>
          {restoredId && onSwitchProject ? (
            <Button size="sm" variant="accent" disabled={disabled} onClick={() => onSwitchProject(restoredId)}>
              立即切换到恢复的项目
            </Button>
          ) : null}
        </div>
      ) : null}
      {target ? (
        <form
          aria-label="恢复备份为新副本"
          className="space-y-2 rounded-card border border-accent-ring bg-accent-tint/30 p-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (name.trim()) void run('恢复', () => restoreProjectBackup(projectId, target.path, name.trim()));
          }}
        >
          <p className="break-all text-meta text-ink-2">
            将 <span className="font-mono text-ink">{target.filename}</span> 恢复为新项目，保留当前文稿。
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={nameInput} aria-label="新副本名称" value={name} disabled={disabled}
              onChange={(event) => setName(event.target.value)}
              placeholder="新副本名称"
              className="h-9 min-w-0 basis-full rounded-control border border-line-strong bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent sm:flex-1"
            />
            <Button type="submit" size="sm" variant="accent" disabled={disabled || !name.trim()}>
              {pending === '恢复' ? '正在恢复…' : '确认恢复'}
            </Button>
            <Button type="button" size="sm" variant="quiet" disabled={disabled} onClick={() => setTarget(null)}>
              取消
            </Button>
          </div>
        </form>
      ) : null}
      {canSearch ? (
        <input
          type="search" aria-label="搜索备份" value={query} placeholder="按文件名搜索备份"
          onChange={(event) => setQuery(event.target.value)}
          className="h-9 w-full rounded-control border border-line bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
        />
      ) : null}
      {list.kind === 'loading' ? (
        <p role="status" className="text-meta text-ink-3">正在读取备份列表…</p>
      ) : list.kind === 'failed' ? (
        <p role="alert" className="text-meta text-orange">{list.detail}</p>
      ) : !matches.length ? (
        <p className="rounded-control bg-inset/40 px-3 py-2 text-meta text-ink-3">
          {items.length ? '没有匹配的备份，请调整搜索内容。' : '还没有备份。可以先为当前项目保存一份副本。'}
        </p>
      ) : (
        <ul className="divide-y divide-line-soft rounded-card border border-line bg-page">
          {matches.map((item) => (
            <li key={item.filename} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-ui">
              <div className="min-w-0 basis-full sm:flex-1">
                <p className="break-all font-mono text-ui text-ink">{item.filename}</p>
                <p className="text-meta text-ink-3">
                  <span className={item.projectMatch ? 'text-green' : 'text-ink-2'}>{item.projectMatch ? '当前项目' : '其他项目'}</span>
                  {' · '}{item.sizeBytes > 0 ? `${Math.max(1, Math.round(item.sizeBytes / 1024))} KB` : '未知大小'}
                  {' · '}{new Date(item.createdAt).toLocaleString('zh-CN')}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <a
                  href={backupDownloadUrl(projectId, item.filename)} download={item.filename}
                  className="inline-flex h-8 items-center rounded-control px-3 text-ui font-medium text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent pointer-coarse:min-h-11"
                >
                  下载
                </a>
                <Button
                  size="sm" variant="secondary" disabled={disabled}
                  onClick={() => {
                    setFeedback(null);
                    setTarget(item);
                    setName(`${item.filename.replace(/\.zip$/i, '')} 副本`);
                  }}
                >
                  恢复为新副本…
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
