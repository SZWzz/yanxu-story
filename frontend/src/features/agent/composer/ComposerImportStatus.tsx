import { Page, Upload } from 'iconoir-react';
import { ComposerHint, HintDismiss } from './ComposerHint';
import { cn } from '../../../lib/utils';
import { IMPORT_STATUS_LABELS, type ComposerImportFeedback } from '../composerSupport';

export function ComposerImportStatus({
  importingDocuments, uploadingSkillArchive, importError, importResults, onDismissError, onDismissResults,
}: {
  importingDocuments: boolean;
  uploadingSkillArchive: boolean;
  importError: string | null;
  importResults: readonly ComposerImportFeedback[];
  onDismissError: () => void;
  onDismissResults: () => void;
}) {
  return (
    <>
      {importingDocuments && (
        <ComposerHint role="status" icon={Upload} tone="active">正在导入文档到资料库…</ComposerHint>
      )}
      {uploadingSkillArchive && (
        <ComposerHint role="status" icon={Upload} tone="active">正在上传并解析技能包…</ComposerHint>
      )}
      {importError && (
        <ComposerHint tone="error" role="alert" actions={
          <HintDismiss label="关闭导入错误" onClick={onDismissError} />
        }>{importError}</ComposerHint>
      )}
      {importResults.length > 0 && (
        <ComposerHint icon={Page} actions={<HintDismiss label="关闭导入结果" onClick={onDismissResults} />}>
          {importResults.length > 1 && <div className="py-1 font-medium text-ink">导入反馈（{importResults.length} 项）</div>}
          <ul aria-label="文档导入结果" className="max-h-28 overflow-y-auto">
            {importResults.map((item, index) => (
              <li key={index + ':' + item.path} className="flex min-h-7 items-center gap-2">
                <span className="min-w-0 flex-1 truncate" title={item.path}>{item.path}</span>
                <span className={cn(
                  'max-w-[65%] text-right',
                  item.status === 'imported' ? 'text-green'
                    : item.status === 'skipped' ? 'text-ink-3'
                      : item.status === 'conflict' ? 'text-orange' : 'text-red',
                )}>
                  {item.status === 'unknown' ? '结果未确认' : IMPORT_STATUS_LABELS[item.status]}
                  {item.error_code ? `（${item.error_code}）` : ''}
                </span>
              </li>
            ))}
          </ul>
        </ComposerHint>
      )}
    </>
  );
}
