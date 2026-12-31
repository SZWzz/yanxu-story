import { useEffect, useMemo, useState } from 'react';
import { Button as HeroButton } from '@heroui/react';

import { fetchStoryReceipt, type ReceiptResult } from '../../services/documents';
import { resolveDocumentSyncHold, type SyncHoldResolution } from '../../shell/useAutosave';
import type { ReceiptPhase } from '../../domain/storySyncReceipt';
import { useStorySyncNoticeStore } from '../../state/storySync';

/**
 * 规则同步通知（Plan B Task 5 Step 6 / Task 7 Step 4）。
 *
 * 这块界面只回答一个问题："正文我保存好了，但规则同步还没结算，你想做什么？"
 * 所以它**只**提供两件事：
 *
 * - **打开文稿**：让作者去看真正的正文，而不是在这块小面板里做判断；
 * - **重新查询**（只读）：问一次服务端持久化的回执，把答复原样显示出来。
 *
 * B02 起，重新查询多了一半：它经 `resolveDocumentSyncHold` 把**能证明**的回执交给同一个
 * promotion 规划器结算一次，结算不了就保持冻结。这条路径不发新写入；“修不修”仍然不是
 * 客户端在这里顺手做决定，而是回执本身够不够硬。
 *
 * 明确没有的东西：点选配对面板、自动修复按钮。修不修、怎么修是后端和作者的事，
 * 客户端在这里"顺手修一下"就等于绕过 CAS。
 *
 * 保存失败**不**走这块界面：那是保存状态机的事（`savePhaseText`），两者混在一起会让
 * 作者以为正文没保存。
 */

const CODE_WORDS: Record<string, string> = {
  duplicate_identity: '文稿中有多条内容对应同一份资料，请选择要保留的条目',
  blocked_dependency: '请先核对这些条目引用的资料',
  cas_conflict: '保存后文稿又有改动，未自动添加资料标记',
  invalid_plan: '无法确认资料标记的位置，未自动添加',
  receipt_too_large: '这次要添加的资料标记过多，未自动添加',
  source_mismatch: '故事资料已有变化，请核对最新版本',
  outcome_unknown: '上次同步的结果还不确定，请稍后重新查询',
  pending: '正在同步，请稍后重新查询',
  local_chain_unverified: '无法核对本机的修改记录，未自动合并资料标记',
  local_chain_mismatch: '本机修改与已保存的正文不同，未自动合并资料标记',
  target_line_changed: '需要添加资料标记的那一行已被修改，请核对原文',
  change_mapping_mismatch: '无法确定修改位置，请打开文稿核对',
  malformed_receipt: '无法确认同步结果，请重新查询',
  blocked: '请先核对相关资料',
  needs_decision: '需要你核对后才能继续同步',
  skipped: '这次跳过了部分或全部同步内容',
  refused: '未能同步，请检查文稿和相关资料',
};

const PHASE_WORDS: Record<ReceiptPhase, string> = {
  none: '未查到同步记录',
  synced: '已同步',
  pending: '同步处理中',
  held: '同步待处理',
  unknown: '同步结果未知',
  malformed: '无法确认同步结果',
};

export interface StorySyncNoticeProps {
  projectId: string;
  documentId: string | null;
  /** Where "打开文稿" goes; null hides the button rather than guessing a path. */
  documentPath: string | null;
  onOpenManuscript: (path: string) => void;
  /**
   * The read-only requery. Injected so the component's tests need no network, and so the
   * only thing this component can do with a server answer is display it.
   */
  requery?: (projectId: string, documentId: string, operationId: string) => Promise<ReceiptResult>;
  /**
   * B02：把可证明的回执交给唯一 executor 结算。注入以便组件测试不碰真执行器。
   */
  resolve?: (documentId: string) => Promise<SyncHoldResolution>;
}

export function StorySyncNotice({
  projectId,
  documentId,
  documentPath,
  onOpenManuscript,
  requery = fetchStoryReceipt,
  resolve = resolveDocumentSyncHold,
}: StorySyncNoticeProps) {
  const notices = useStorySyncNoticeStore((state) => state.notices);
  const dismissStorySync = useStorySyncNoticeStore((state) => state.dismissStorySync);
  const [answer, setAnswer] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);

  const notice = useMemo(
    () =>
      documentId
        ? notices.find((entry) => entry.projectId === projectId && entry.documentId === documentId) ?? null
        : null,
    [notices, projectId, documentId],
  );

  // A new receipt for this document is a new question: the previous answer is stale.
  useEffect(() => {
    setAnswer(null);
  }, [notice?.updatedAt]);

  if (!notice) return null;

  const path = notice.path || documentPath;
  const codes = [
    ...notice.needsDecision,
    ...(notice.blockedDependency ? [notice.blockedDependency] : []),
    ...(notice.promotionStatus ? [notice.promotionStatus] : []),
    ...(notice.phase === 'unknown' ? ['outcome_unknown'] : []),
    ...notice.warnings,
    ...(notice.status && notice.status !== 'synced' ? [notice.status] : []),
  ].filter((code, index, all) => all.indexOf(code) === index);

  const ask = async () => {
    if (!notice.operationId) {
      setAnswer('无法查询这次同步，请打开文稿核对');
      return;
    }
    setAsking(true);
    try {
      const result = await requery(projectId, notice.documentId, notice.operationId);
      const resolution = await resolve(notice.documentId).catch(() => null);
      setAnswer(answerWords(result, resolution));
    } catch {
      setAnswer('暂时连不上写作服务，请稍后重新查询');
    } finally {
      setAsking(false);
    }
  };

  return (
    <section
      data-testid="story-sync-notice"
      role="status"
      aria-live="polite"
      aria-labelledby="story-sync-notice-heading"
      tabIndex={0}
      onKeyDown={(event) => {
        // A keyboard entry that does not depend on a pointer: the focused notice itself
        // answers Enter. The buttons below stay real buttons for native activation.
        if (event.key === 'Enter' && path) {
          event.preventDefault();
          onOpenManuscript(path);
        }
      }}
      className="flex flex-wrap items-center gap-2 rounded-control bg-inset px-3 py-2 text-ui"
    >
      <h3 id="story-sync-notice-heading" className="font-semibold">
        正文已保存，资料同步{PHASE_SUFFIX[notice.phase]}
      </h3>
      {codes.length > 0 && (
        <ul aria-label="同步待处理的原因" className="flex flex-wrap gap-2 text-ink-2">
          {codes.map((code) => (
            <li key={code}>
              {CODE_WORDS[code] ?? '请打开文稿核对，再重新查询同步结果'}
            </li>
          ))}
        </ul>
      )}
      {answer && <span role="note">{answer}</span>}
      <span className="ml-auto flex items-center gap-1">
        {path && (
          <HeroButton variant="tertiary" size="sm" onPress={() => onOpenManuscript(path)}>
            打开文稿
          </HeroButton>
        )}
        <HeroButton variant="tertiary" size="sm" onPress={() => void ask()} isDisabled={asking}>
          重新查询
        </HeroButton>
        <HeroButton
          variant="tertiary"
          size="sm"
          onPress={() => dismissStorySync(projectId, notice.documentId)}
        >
          收起提示
        </HeroButton>
      </span>
    </section>
  );
}

/** One word for the heading, so the sentence does not claim more than it knows. */
const PHASE_SUFFIX: Record<ReceiptPhase, string> = {
  none: '待确认',
  synced: '已完成',
  pending: '处理中',
  held: '待处理',
  unknown: '结果未知',
  malformed: '无法识别',
};

/** The server's answer, in the author's words — never a repair instruction. */
function answerWords(result: ReceiptResult, resolution: SyncHoldResolution | null): string {
  const server = serverWords(result);
  if (!resolution) return server;
  if (resolution.kind === 'resolved') return `${server}。已恢复自动保存`;
  if (resolution.kind === 'conflict') {
    return `${server}。无法自动合并，请选择要保留的版本`;
  }
  return `${server}。仍无法核实，自动保存继续暂停`;
}

function serverWords(result: ReceiptResult): string {
  switch (result.kind) {
    case 'ok':
      return `最新结果为${PHASE_WORDS[result.phase]}`;
    case 'none':
      return '查不到这次同步的记录，请打开文稿核对';
    case 'legacy':
      return '旧版文稿没有同步记录，请打开文稿核对';
    case 'unauthorized':
      return '需要登录后才能查询';
    default:
      return '查询失败，请检查连接后再试';
  }
}
