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

/** 稳定 code → 作者看得懂的一句话。未知 code 原样显示，绝不吞掉。 */
const CODE_WORDS: Record<string, string> = {
  duplicate_identity: '同一份文稿里出现了指向同一条记录的多份手写条目，需要你决定保留哪一份',
  blocked_dependency: '有些条目依赖的资料还没就绪',
  cas_conflict: '这份文稿在你保存之后被改过，补 marker 没有写入',
  invalid_plan: '服务端算出的插入计划没有通过自检，没有写入',
  receipt_too_large: '插入清单超过了公开预算，整份没有写入',
  source_mismatch: '服务端看到的正史已经不是你保存的那一版，没有写入',
  outcome_unknown: '上一次补写的结果未知，正在等只读查询给出答案',
  pending: '服务端还在处理，稍后重查',
  local_chain_unverified: '本机这段编辑没有可验证的记录，不能自动合入 marker',
  local_chain_mismatch: '本机编辑链与当前正文对不上，不能自动合入 marker',
  target_line_changed: '你要补 marker 的那一行刚被改过，插入位置不再确定',
  change_mapping_mismatch: '两个方向的变更映射结果不一致，不能自动合入',
  malformed_receipt: '服务端回执的形状无法识别，已按"没有回执"处理',
};

const PHASE_WORDS: Record<ReceiptPhase, string> = {
  none: '没有回执',
  synced: '已同步',
  pending: '同步处理中',
  held: '同步待处理',
  unknown: '同步结果未知',
  malformed: '回执无法识别',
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
      setAnswer('这条回执没有可查询的操作号');
      return;
    }
    setAsking(true);
    try {
      const result = await requery(projectId, notice.documentId, notice.operationId);
      const resolution = await resolve(notice.documentId).catch(() => null);
      setAnswer(answerWords(result, resolution));
    } catch {
      setAnswer('查询没有到达服务端；没有改动任何东西');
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
        正文已保存，规则同步{PHASE_SUFFIX[notice.phase]}
      </h3>
      <span className="text-ink-2">同步待处理（{PHASE_WORDS[notice.phase]}）</span>
      {codes.length > 0 && (
        <ul aria-label="同步待处理的原因" className="flex flex-wrap gap-2 text-ink-2">
          {codes.map((code) => (
            <li key={code}>
              <code>{code}</code>
              {CODE_WORDS[code] ? `：${CODE_WORDS[code]}` : ''}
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
  if (resolution.kind === 'resolved') return `${server}；本机已结算并解除同步冻结`;
  if (resolution.kind === 'conflict') {
    return `${server}；本机无法自动合入，需要你决定保留哪一版`;
  }
  return `${server}；本机仍未结算，不会自动写入`;
}

function serverWords(result: ReceiptResult): string {
  switch (result.kind) {
    case 'ok':
      return `服务器回复：${result.receipt.status}（${PHASE_WORDS[result.phase]}）`;
    case 'none':
      return '服务端没有已持久化的回执；可以重新读盘再比对';
    case 'legacy':
      return '这次保存早于回执协议；没有历史补写记录可查';
    case 'unauthorized':
      return '需要登录后才能查询';
    default:
      return `查询失败：${result.detail}`;
  }
}
