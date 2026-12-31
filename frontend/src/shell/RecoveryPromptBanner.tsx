import { useState } from 'react';
import { Button as HeroButton } from '@heroui/react';

import { DraftDiffViewer } from '../components/editor/DraftDiffViewer';
import type { RecoveryRecord } from '../domain/recovery';

export function RecoveryPromptBanner({
  prompt,
  serverContent,
  onAccept,
  onDismiss,
}: {
  prompt: { documentId: string; draft: string; savedAt: string };
  serverContent: string | null;
  onAccept: () => void;
  onDismiss: () => void;
}) {
  const [comparing, setComparing] = useState(false);
  const when = new Date(prompt.savedAt);
  return (
    <div
      role="alertdialog"
      aria-label="本机草稿恢复"
      className="flex flex-col gap-2 rounded-control border border-orange/40 bg-inset px-3 py-2 text-ui"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span>
          本机还有一份 {Number.isFinite(when.getTime()) ? when.toLocaleString('zh-CN') : '更早'} 保存的未保存的草稿，
          而已保存版本已经变化。要先看本机版本吗？
        </span>
        <span className="ml-auto flex flex-wrap items-center gap-1">
          {serverContent !== null ? (
            <HeroButton
              variant="tertiary"
              size="sm"
              aria-expanded={comparing}
              onPress={() => setComparing((value) => !value)}
            >
              {comparing ? '收起对比' : '比较差异'}
            </HeroButton>
          ) : null}
          <HeroButton variant="tertiary" size="sm" onPress={onAccept}>
            用本机草稿
          </HeroButton>
          <HeroButton variant="tertiary" size="sm" onPress={onDismiss}>
            保留已保存版本
          </HeroButton>
        </span>
      </div>
      {comparing && serverContent !== null ? (
        <DraftDiffViewer
          beforeLabel="已保存版本"
          afterLabel="本机草稿"
          before={serverContent}
          after={prompt.draft}
        />
      ) : null}
    </div>
  );
}

export function RecoverableDraftsBanner({
  records,
  unavailable,
  onOpenRecord,
  onDismissAll,
}: {
  records: RecoveryRecord[];
  unavailable: boolean;
  onOpenRecord: (record: RecoveryRecord) => void;
  onDismissAll: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  if (unavailable && records.length === 0) {
    return (
      <p
        role="status"
        data-testid="recovery-unavailable-banner"
        className="shrink-0 rounded-control border border-orange/40 bg-orange-tint/40 px-3 py-1.5 text-meta text-ink"
      >
        本机草稿恢复暂不可用（浏览器存储被拒绝或受限），请及时手动保存。
      </p>
    );
  }
  if (!records.length) return null;
  return (
    <div
      role="status"
      data-testid="recoverable-drafts-banner"
      className="flex shrink-0 flex-col gap-2 rounded-control border border-accent/40 bg-accent-tint/50 px-3 py-1.5 text-meta text-ink"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span>有 {records.length} 篇未恢复的本机草稿，点击查看。</span>
        <span className="ml-auto flex items-center gap-1">
          <HeroButton variant="tertiary" size="sm" onPress={() => setExpanded((value) => !value)}>
            {expanded ? '收起列表' : '查看草稿'}
          </HeroButton>
          <HeroButton variant="ghost" size="sm" onPress={onDismissAll}>
            暂不提示
          </HeroButton>
        </span>
      </div>
      {expanded ? (
        <ul className="flex flex-col gap-1 border-t border-line-soft pt-1">
          {records.map((record) => (
            <li key={record.documentId} className="flex items-center justify-between gap-2">
              <span className="min-w-0 truncate">{record.path}</span>
              <HeroButton variant="tertiary" size="sm" onPress={() => onOpenRecord(record)}>
                打开对比
              </HeroButton>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
