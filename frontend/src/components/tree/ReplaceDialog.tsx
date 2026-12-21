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
  onReplaced?: () => void;
}) {
  const [find, setFind] = useState('');
  const [replace, setReplace] = useState('');
  const [report, setReport] = useState<ReplaceReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const canPreview = find.trim() !== '' && find !== replace && !busy;

  const preview = async () => {
    setBusy(true);
    setMessage(null);
    const result = await replaceInDocuments(projectId, { find, replace, dryRun: true });
    setBusy(false);
    if (result.kind !== 'ok') {
      setMessage(result.kind === 'failed' ? `预览失败：${result.detail}` : '需要登录。');
      return;
    }
    setReport(result.report);
    if (result.report.total_hits === 0) setMessage('没有找到匹配内容。');
  };

  const apply = async () => {
    setBusy(true);
    setMessage(null);
    const result = await replaceInDocuments(projectId, { find, replace, dryRun: false });
    setBusy(false);
    if (result.kind !== 'ok') {
      setMessage(result.kind === 'failed' ? `替换失败：${result.detail}` : '需要登录。');
      return;
    }
    setReport(result.report);
    if (result.report.status === 'partial') {
      const failure = result.report.failure;
      setMessage(
        `已替换 ${result.report.replaced_files} 篇，${failure?.path ?? '下一篇'} 失败：${failure?.detail ?? '未知原因'}。`
        + '已写入的部分可以在文稿回收区撤销。',
      );
    } else {
      setMessage(`已替换 ${result.report.replaced_files} 篇。`);
      onReplaced?.();
    }
  };

  return (
    <Modal.Backdrop isOpen onOpenChange={(open) => { if (!open) onClose(); }} isDismissable className="fixed inset-0 z-[70] bg-scrim p-4">
      <Modal.Container scroll="inside" size="md" className="max-h-[85vh] w-[92vw] max-w-xl">
        <Modal.Dialog aria-label="跨全书替换" data-testid="replace-dialog" className="flex flex-col gap-3 rounded-window bg-surface p-4 shadow-overlay">
          <h2 className="text-title font-semibold">跨全书替换</h2>
          <p className="text-ui text-ink-2">先预览命中，再决定是否写入。写入走既有保存路径，可在回收区撤销。</p>

          <ProjectTextField label="查找" value={find} onChange={setFind} />
          <ProjectTextField label="替换为" value={replace} onChange={setReplace} />

          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="quiet" disabled={!canPreview} onClick={() => void preview()}>
              预览命中
            </Button>
            <Button
              size="sm"
              disabled={!canPreview || !report || report.total_hits === 0}
              onClick={() => void apply()}
            >
              全部替换
            </Button>
            <Button size="sm" variant="ghost" onClick={onClose}>关闭</Button>
          </div>

          {message ? <p role="status" className="text-ui text-ink-2">{message}</p> : null}

          {report && report.files.length > 0 ? (
            <ul aria-label="命中列表" className="max-h-64 overflow-auto text-ui">
              {report.files.map((file) => (
                <li key={file.path} className="border-t border-line-soft py-1">
                  <p className="font-medium">{file.path} · {file.hit_count} 处</p>
                  <ul className="mt-1 space-y-1 text-meta text-ink-3">
                    {file.hits.slice(0, 3).map((hit) => (
                      <li key={hit.offset} className="break-words">第 {hit.line} 行：{hit.context}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          ) : null}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
