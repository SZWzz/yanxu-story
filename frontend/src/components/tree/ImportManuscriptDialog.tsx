import { authorErrorDetail } from '../../lib/authorLabels';
import { useRef, useState } from 'react';
import { Button } from '../ui/Button';

export interface ManuscriptPreviewItem {
  index: number;
  title: string;
  filename: string;
  content: string;
  char_count: number;
}

interface ManuscriptPreviewResponse {
  project_id: string;
  source_filename: string;
  format: string;
  encoding: string;
  split_mode: string;
  total_chars: number;
  items: ManuscriptPreviewItem[];
}

export function ImportManuscriptDialog({
  projectId,
  onClose,
  onImported,
}: {
  projectId: string;
  onClose: () => void;
  onImported: (result: { created: number; registeredChapters: number }) => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [splitMode, setSplitMode] = useState<'auto' | 'single'>('auto');
  const [targetDir, setTargetDir] = useState('正文');
  const [registerChapters, setRegisterChapters] = useState(true);
  const [preview, setPreview] = useState<ManuscriptPreviewResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runPreview = async (file: File, mode: 'auto' | 'single') => {
    setBusy(true);
    setError(null);
    setPreview(null);
    const form = new FormData();
    form.append('file', file);
    form.append('split_mode', mode);
    try {
      const response = await fetch(
        `/api/notes/import/preview?project_id=${encodeURIComponent(projectId)}`,
        { method: 'POST', credentials: 'same-origin', body: form },
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = (payload as { detail?: { message?: string } | string } | null)?.detail;
        const msg = typeof detail === 'string' ? detail : detail?.message || `预览失败（${authorErrorDetail(`http_${response.status}`)}）`;
        setError(msg);
      } else {
        setPreview(payload as ManuscriptPreviewResponse);
      }
    } catch {
      setError('网络不可用，无法解析文稿。');
    } finally {
      setBusy(false);
    }
  };

  const commit = async () => {
    if (!preview || !preview.items.length || busy) return;
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(
        `/api/notes/import/commit?project_id=${encodeURIComponent(projectId)}`,
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({
            target_dir: targetDir.trim(),
            register_chapters: registerChapters,
            conflict: 'rename',
            items: preview.items,
          }),
        },
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = (payload as { detail?: { message?: string } | string } | null)?.detail;
        const msg = typeof detail === 'string' ? detail : detail?.message || `导入失败（${authorErrorDetail(`http_${response.status}`)}）`;
        setError(msg);
      } else {
        const body = payload as { created?: number; registered_chapters?: number };
        onImported({
          created: body.created ?? 0,
          registeredChapters: body.registered_chapters ?? 0,
        });
      }
    } catch {
      setError('网络不可用，无法导入文稿。');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="导入文稿存稿"
      data-testid="import-manuscript-dialog"
      className="fixed inset-0 z-50 grid place-items-center bg-canvas/80 p-4"
      onKeyDown={(e) => { if (e.key === 'Escape' && !busy) onClose(); }}
    >
      <div className="flex max-h-[85dvh] w-full max-w-[560px] flex-col gap-3 rounded-window border border-line bg-surface p-4 text-ui text-ink shadow-overlay">
        <header className="flex items-center justify-between gap-2 border-b border-line-soft pb-2">
          <h2 className="text-title font-semibold">导入存稿（.md / .txt / .docx）</h2>
          <Button size="xs" variant="quiet" disabled={busy} onClick={onClose}>关闭</Button>
        </header>

        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".md,.markdown,.txt,.docx,text/markdown,text/plain,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            aria-label="选择存稿文件"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0] ?? null;
              event.target.value = '';
              if (!file) return;
              setSelectedFile(file);
              void runPreview(file, splitMode);
            }}
          />
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => fileRef.current?.click()}>
            {selectedFile ? '更换文件…' : '选择文件…'}
          </Button>
          {selectedFile ? (
            <span className="truncate font-mono text-meta text-ink-2">{selectedFile.name}</span>
          ) : (
            <span className="text-meta text-ink-3">支持 UTF-8 / GB18030 纯文本、Markdown 与 Word（.docx）</span>
          )}
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-meta text-ink-2">
            <span>拆章模式</span>
            <select
              aria-label="拆章模式"
              value={splitMode}
              onChange={(event) => {
                const next = event.target.value === 'single' ? 'single' : 'auto';
                setSplitMode(next);
                if (selectedFile) void runPreview(selectedFile, next);
              }}
              className="h-8 rounded-control border border-line-strong bg-field px-2 text-ui text-ink"
            >
              <option value="auto">自动拆章（第X章/卷、Chapter N）</option>
              <option value="single">作为单个文稿导入</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-meta text-ink-2">
            <span>导入目录（留空则放根目录）</span>
            <input
              aria-label="导入目标目录"
              value={targetDir}
              onChange={(event) => setTargetDir(event.target.value)}
              placeholder="例如：正文"
              className="h-8 rounded-control border border-line-strong bg-field px-2 text-ui text-ink"
            />
          </label>
        </div>

        <label className="flex items-center gap-2 text-meta text-ink-2">
          <input
            type="checkbox"
            checked={registerChapters}
            onChange={(event) => setRegisterChapters(event.target.checked)}
          />
          <span>同时注册为故事章节（状态默认为「草稿中」）</span>
        </label>

        {busy ? <p role="status" className="text-meta text-ink-3">正在处理…</p> : null}
        {error ? <p role="alert" className="rounded-control bg-red-tint px-3 py-2 text-meta text-red">{error}</p> : null}

        {preview ? (
          <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-hidden rounded-card border border-line bg-inset p-3" data-testid="import-preview-list">
            <div className="flex flex-wrap items-center justify-between gap-2 text-meta text-ink-2">
              <span>
                共拆出 <strong>{preview.items.length}</strong> 篇 · 约 {preview.total_chars.toLocaleString('zh-CN')} 字
              </span>
              <span className="font-mono text-ink-3">{preview.encoding}</span>
            </div>
            <ul className="min-h-0 flex-1 divide-y divide-line-soft overflow-y-auto">
              {preview.items.map((item) => (
                <li key={`${item.index}-${item.filename}`} className="flex items-center justify-between gap-3 py-2 text-meta">
                  <span className="min-w-0 flex-1 truncate text-ink">
                    <span className="mr-2 font-mono text-ink-3">{String(item.index).padStart(2, '0')}</span>
                    {item.title}
                  </span>
                  <span className="shrink-0 font-mono text-ink-3">{item.char_count} 字</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <footer className="flex items-center justify-end gap-2 border-t border-line-soft pt-2">
          <Button size="sm" variant="quiet" disabled={busy} onClick={onClose}>取消</Button>
          <Button
            size="sm"
            variant="accent"
            disabled={busy || !preview || preview.items.length === 0}
            onClick={() => void commit()}
          >
            {busy ? '正在导入…' : `确认导入${preview ? `（${preview.items.length} 篇）` : ''}`}
          </Button>
        </footer>
      </div>
    </div>
  );
}
