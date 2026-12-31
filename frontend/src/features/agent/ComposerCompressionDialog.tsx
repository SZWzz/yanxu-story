import type { RefObject } from 'react';
import { Button } from '../../components/ui/Button';
import type { AgentContextCompressionOperation } from '../../services/agent';

export interface ComposerCompressionDialogProps {
  open: boolean;
  dialogRef: RefObject<HTMLDivElement | null>;
  onClose: () => void;
  compressionBusy: 'generate' | 'check' | 'confirm' | 'cancel' | null;
  compressionUnknown: boolean;
  compressionOperation: AgentContextCompressionOperation | null;
  compressionOperationId: string | null;
  compressionError: string | null;
  onCheck: () => Promise<void> | void;
  onCancel: () => Promise<void> | void;
  onConfirm: () => Promise<void> | void;
  onBegin: (retryOperationId?: string) => Promise<void> | void;
}

/** Modal preview dialog for reviewing and confirming context compression checkpoints. */
export function ComposerCompressionDialog({
  open,
  dialogRef,
  onClose,
  compressionBusy,
  compressionUnknown,
  compressionOperation,
  compressionOperationId,
  compressionError,
  onCheck,
  onCancel,
  onConfirm,
  onBegin,
}: ComposerCompressionDialogProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-canvas/80 p-4 backdrop-blur-xs">
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="context-compression-title"
        className="flex max-h-[88vh] w-[min(42rem,100%)] flex-col overflow-hidden rounded-window bg-surface shadow-overlay outline-none focus-visible:ring-2 focus-visible:ring-accent"
        data-testid="context-compression-dialog"
      >
        <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2 id="context-compression-title" className="text-title font-semibold text-ink">
              对话摘要预览
            </h2>
            <p className="mt-1 text-ui text-ink-3">
              先看看有没有漏掉重要情节或设定。你确认后，助手才会使用这份摘要。
            </p>
          </div>
          <Button
            size="xs"
            variant="quiet"
            aria-label="关闭摘要预览"
            onClick={onClose}
          >
            关闭
          </Button>
        </header>

        <div className="min-h-0 space-y-3 overflow-y-auto px-4 py-3">
          <p role="status" aria-live="polite" className="text-ui text-ink-2">
            {compressionBusy === 'generate' ? '正在生成摘要预览…'
              : compressionBusy === 'check' ? '正在检查摘要进度…'
                : compressionBusy === 'confirm' ? '正在保存你确认的摘要…'
                  : compressionBusy === 'cancel' ? '正在取消整理…'
                    : compressionUnknown || compressionOperation?.status === 'outcome_unknown'
                      ? '结果尚未确认，原有对话摘要没有改变。'
                      : compressionOperation?.status === 'running' ? '摘要正在生成…'
                        : compressionOperation?.status === 'preview_ready' ? '摘要已生成，等待你确认。'
                          : compressionOperation?.status === 'confirmed'
                            ? `接下来的对话将使用第 ${compressionOperation.expected_checkpoint_version + 1} 版摘要。`
                            : compressionOperation?.status === 'canceled' ? '已取消预览，原有对话摘要没有改变。'
                              : compressionOperation?.status === 'failed' ? '摘要生成失败，原有对话摘要没有改变。'
                                : '准备生成摘要预览…'}
          </p>

          {compressionOperation && ['preview_ready', 'confirmed'].includes(compressionOperation.status) ? (
            <section aria-label="摘要内容" className="rounded-control border border-line bg-inset p-3">
              <h3 className="text-ui font-medium text-ink-2">摘要草案</h3>
              <div className="mt-2 max-h-[48vh] overflow-auto whitespace-pre-wrap break-words text-ui leading-relaxed text-ink">
                {compressionOperation.summary}
              </div>
            </section>
          ) : null}

          {compressionOperation?.status === 'preview_ready' ? (
            <div className="space-y-1 text-ui text-ink-2">
              <p>这份摘要整理了 {compressionOperation.covered_message_count} 条历史消息。</p>
              <p>继续对话时，助手会参考摘要和新消息，不再逐条读取这段历史。</p>
              <p>完整对话历史仍保留，可继续在时间线中查看。</p>
            </div>
          ) : compressionOperation?.status === 'confirmed' ? (
            <p className="text-ui text-ink-2">你仍可查看完整对话。摘要只会影响助手接下来参考的内容。</p>
          ) : compressionOperation?.status === 'outcome_unknown' ? (
            <p className="text-ui text-ink-2">
              上一次整理结果仍然未知。重试会根据原对话重新生成摘要，可能再次消耗模型额度。原有摘要和记录都会保留。
            </p>
          ) : null}

          {compressionOperation?.status === 'failed' && compressionOperation.error_message ? (
            <p role="alert" className="text-ui text-red">{compressionOperation.error_message}</p>
          ) : null}
          {compressionError ? <p role="alert" className="text-ui text-red">{compressionError}</p> : null}

          <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
            {(compressionUnknown || compressionOperation?.status === 'outcome_unknown' ||
              compressionOperation?.status === 'running' ||
              (!compressionOperation && compressionOperationId)) ? (
              <Button size="sm" variant="quiet" disabled={compressionBusy !== null} onClick={() => void onCheck()}>
                {compressionBusy === 'check' ? '检查中…' : '检查摘要进度'}
              </Button>
            ) : null}
            {compressionOperation?.status === 'preview_ready' ? (
              <>
                <Button
                  size="sm"
                  variant="quiet"
                  disabled={compressionBusy === 'cancel' || compressionBusy === 'confirm'}
                  onClick={() => void onCancel()}
                >
                  放弃这份预览
                </Button>
                <Button
                  size="sm"
                  variant="accent"
                  disabled={compressionBusy !== null}
                  onClick={() => void onConfirm()}
                >
                  确认使用这份摘要
                </Button>
              </>
            ) : null}
            {compressionOperation?.status === 'outcome_unknown' ? (
              <Button
                size="sm"
                variant="accent"
                disabled={compressionBusy !== null}
                onClick={() => void onBegin(compressionOperation.operation_id)}
              >
                用原对话重试
              </Button>
            ) : null}
            {(compressionOperation?.status === 'running' || compressionUnknown) && compressionOperationId ? (
              <Button
                size="sm"
                variant="quiet"
                disabled={compressionBusy !== null}
                onClick={() => void onCancel()}
              >
                取消整理
              </Button>
            ) : null}
            {(compressionOperation?.status === 'failed' || compressionOperation?.status === 'canceled') ? (
              <Button size="sm" variant="quiet" disabled={compressionBusy !== null} onClick={() => void onBegin()}>
                重新生成预览
              </Button>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
