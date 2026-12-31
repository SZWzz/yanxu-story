import { authorErrorDetail } from '../../lib/authorLabels';
import { useState } from 'react';
import { Modal } from '@heroui/react';

import { Button } from '../ui/Button';
import { ProjectTextField } from '../forms/ProjectTextField';
import { replaceInDocuments, type ReplaceReport } from '../../services/documents';

/**
 * 跨全书替换（2026-11-24 创作者缺失功能 3）。
 *
 * 两步：先 `dry_run` 看命中，再真写。**中断语义要如实说** —— 写到第 3 篇失败时
 * 前 2 篇已落盘，界面必须说「已替换 2 篇，第 3 篇失败」，不能报「全部成功」。
 */
export function ReplaceDialog({
  projectId,
  onClose,
  onReplaced,
}: {
  projectId: string;
  onClose: () => void;
  onReplaced?: (report: ReplaceReport) => void;
}) {
  const [find, setFind] = useState('');
  const [replace, setReplace] = useState('');
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [useRegex, setUseRegex] = useState(false);
  const [excludedPaths, setExcludedPaths] = useState<Set<string>>(() => new Set());
  const [expandedFiles, setExpandedFiles] = useState<Set<string>>(() => new Set());
  const [report, setReport] = useState<ReplaceReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const canPreview = find.trim() !== '' && (useRegex || find !== replace) && !busy;
  const selectedPaths = report
    ? report.files.map((file) => file.path).filter((path) => !excludedPaths.has(path))
    : [];

  const resetPreview = () => {
    setReport(null);
    setExcludedPaths(new Set());
    setExpandedFiles(new Set());
    setMessage(null);
  };

  const updateFind = (next: string) => {
    setFind(next);
    resetPreview();
  };

  const updateReplace = (next: string) => {
    setReplace(next);
    resetPreview();
  };

  const toggleFileIncluded = (path: string) => {
    setExcludedPaths((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  const toggleFileExpanded = (path: string) => {
    setExpandedFiles((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  const preview = async () => {
    setBusy(true);
    setMessage(null);
    const result = await replaceInDocuments(projectId, {
      find,
      replace,
      dryRun: true,
      ...(caseSensitive ? { caseSensitive: true } : {}),
      ...(useRegex ? { useRegex: true } : {}),
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setMessage(result.kind === 'failed' ? `预览失败：${authorErrorDetail(result.detail)}` : '需要登录。');
      return;
    }
    setExcludedPaths(new Set());
    setExpandedFiles(new Set());
    setReport(result.report);
    if (result.report.total_hits === 0) setMessage('没有找到匹配内容。');
  };

  const apply = async () => {
    setBusy(true);
    setMessage(null);
    const result = await replaceInDocuments(projectId, {
      find,
      replace,
      dryRun: false,
      ...(caseSensitive ? { caseSensitive: true } : {}),
      ...(useRegex ? { useRegex: true } : {}),
      ...(excludedPaths.size > 0 ? { includePaths: selectedPaths } : {}),
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setMessage(result.kind === 'failed' ? `替换失败：${authorErrorDetail(result.detail)}` : '需要登录。');
      return;
    }
    setReport(result.report);
    if (result.report.replaced_files > 0) {
      window.dispatchEvent(new Event('storyide:word-count-changed'));
    }
    if (result.report.status === 'partial') {
      const failure = result.report.failure;
      setMessage(
        `已替换 ${result.report.replaced_files} 篇，${failure?.path ?? '下一篇'} 失败：${failure?.detail ?? '未知原因'}。`
        + '已替换的内容无法从回收区恢复。请对照项目备份核对。',
      );
      if (result.report.replaced_files > 0) onReplaced?.(result.report);
    } else {
      setMessage(`已替换 ${result.report.replaced_files} 篇。`);
      onReplaced?.(result.report);
    }
  };

  return (
    <Modal.Backdrop isOpen onOpenChange={(open) => { if (!open) onClose(); }} isDismissable className="fixed inset-0 z-[70] bg-scrim p-4">
      <Modal.Container scroll="inside" size="md" className="max-h-[85vh] w-[92vw] max-w-xl">
        <Modal.Dialog aria-label="跨全书替换" data-testid="replace-dialog" className="flex flex-col gap-3 rounded-window bg-surface p-4 shadow-overlay">
          <h2 className="text-title font-semibold">跨全书替换</h2>
          <p className="text-ui text-ink-2">请先预览将要替换的文字。确认后会直接改动这些文稿，无法从回收区撤销。建议先备份项目。</p>

          <ProjectTextField label="查找" value={find} onChange={updateFind} />
          <ProjectTextField label="替换为" value={replace} onChange={updateReplace} />

          <div className="flex flex-wrap items-center gap-4 text-ui text-ink-2">
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={caseSensitive}
                onChange={(event) => {
                  setCaseSensitive(event.target.checked);
                  resetPreview();
                }}
                className="size-4 accent-accent"
              />
              <span>区分大小写</span>
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={useRegex}
                onChange={(event) => {
                  setUseRegex(event.target.checked);
                  resetPreview();
                }}
                className="size-4 accent-accent"
              />
              <span>正则模式</span>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="quiet" disabled={!canPreview} onClick={() => void preview()}>
              预览替换
            </Button>
            <Button
              size="sm"
              disabled={!canPreview || !report || report.total_hits === 0 || selectedPaths.length === 0}
              onClick={() => void apply()}
            >
              全部替换
            </Button>
            <Button size="sm" variant="ghost" onClick={onClose}>关闭</Button>
          </div>

          {message ? <p role="status" className="text-ui text-ink-2">{message}</p> : null}

          {report && report.files.length > 0 ? (
            <ul aria-label="找到的内容" className="max-h-64 overflow-auto text-ui">
              {report.files.map((file) => {
                const included = !excludedPaths.has(file.path);
                const isExpanded = expandedFiles.has(file.path);
                const visibleHits = isExpanded ? file.hits : file.hits.slice(0, 3);
                return (
                  <li key={file.path} className="border-t border-line-soft py-1">
                    <div className="flex items-center justify-between gap-2">
                      <label className="inline-flex min-w-0 cursor-pointer items-center gap-2 font-medium">
                        <input
                          type="checkbox"
                          checked={included}
                          onChange={() => toggleFileIncluded(file.path)}
                          className="size-4 shrink-0 accent-accent"
                        />
                        <span className="truncate">{file.path} · {file.hit_count} 处</span>
                      </label>
                      {file.hits.length > 3 ? (
                        <button
                          type="button"
                          onClick={() => toggleFileExpanded(file.path)}
                          className="shrink-0 rounded-control px-2 py-0.5 text-meta text-accent-ink hover:bg-hover"
                        >
                          {isExpanded ? '收起' : `展开全部 ${file.hits.length} 处`}
                        </button>
                      ) : null}
                    </div>
                    <ul className="mt-1 space-y-1 text-meta text-ink-3">
                      {visibleHits.map((hit) => (
                        <li key={hit.offset} className="break-words">第 {hit.line} 行：{hit.context}</li>
                      ))}
                    </ul>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
