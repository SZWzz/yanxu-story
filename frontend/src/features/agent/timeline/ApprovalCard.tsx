import { useEffect, useId, useState } from 'react';

import { cn } from '../../../lib/utils';
import { approvalFieldLabel, formatHumanValue } from '../../../lib/authorLabels';
import { Button } from '../../../components/ui/Button';
import { InlineNotice } from '../../../components/ui/InlineNotice';
import { GlideMenu } from '../../../components/ui/GlideMenu';
import { useDocumentsStore } from '../../../state/documents';
import { useLayoutStore } from '../../../state/layout';
import { ApprovalChangePreview } from '../ApprovalChangePreview';
import { APPROVAL_ACTION_LABELS, ArgLine, isLongString, relativeFromNow } from './argLine';
import { toolDisplayLabel } from './toolLabels';

/**
 * 审批卡（2026-11-23 审计 P3-1）。
 *
 * 从 `Timeline.tsx` 搬出来：审批标题、参数预览、逐项确认。
 * 它只吃一个 `ApprovalItem` 的 props，不碰回合状态。
 */

function approvalTitle(toolName: string, path: string | null): string {
  const action = APPROVAL_ACTION_LABELS[toolName]
    ?? (toolName ? toolDisplayLabel(toolName) : '执行这项操作');
  const target = path?.split(/[\\/]/).filter(Boolean).at(-1);
  return `允许 AI 助手${action}${target ? `「${target}」` : ''}吗？`;
}

const APPROVAL_PREVIEW_FIELD_LABELS: Record<string, string> = {
  aliases: '别名',
  content: '正文',
  metadata: '补充资料',
  name: '名称',
  relation_type: '关系类型',
  status: '状态',
  summary: '简介',
  title: '标题',
};

export function approvalPreviewValue(value: unknown): string {
  return formatHumanValue(value);
}

/**
 * Pending approvals carry a bounded structured preview from the server. Keep the
 * card's existing string-preview contract, but render only author-relevant fields;
 * hashes, fingerprints, and the approval baseline must never become card copy.
 */
export function approvalPreviewText(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() || null;
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;

  const preview = value as Record<string, unknown>;
  const lines: string[] = [];
  if (typeof preview.summary === 'string' && preview.summary.trim()) lines.push(preview.summary.trim());
  if (typeof preview.target === 'string' && preview.target.trim()) lines.push(`目标：${preview.target.trim()}`);
  // 为什么现在提这个：技能沉淀的审批卡上只有一份 diff，作者看不出它是不是一时兴起。
  if (typeof preview.reason === 'string' && preview.reason.trim()) lines.push(`为什么：${preview.reason.trim()}`);

  const before = preview.before && typeof preview.before === 'object' && !Array.isArray(preview.before)
    ? preview.before as Record<string, unknown>
    : {};
  const after = preview.after && typeof preview.after === 'object' && !Array.isArray(preview.after)
    ? preview.after as Record<string, unknown>
    : {};
  const changedFields = Array.isArray(preview.changed_fields)
    ? preview.changed_fields.filter((field): field is string => typeof field === 'string')
    : [];
  const fields = changedFields.length > 0 ? changedFields : Object.keys(after);
  const changes = fields.flatMap((field) => {
    if (!(field in after) || Object.is(before[field], after[field])) return [];
    return [`${APPROVAL_PREVIEW_FIELD_LABELS[field] ?? field}：${approvalPreviewValue(before[field])} → ${approvalPreviewValue(after[field])}`];
  });
  if (changes.length > 0) lines.push('变更内容：', ...changes);

  const classification = preview.classification && typeof preview.classification === 'object' && !Array.isArray(preview.classification)
    ? preview.classification as Record<string, unknown>
    : null;
  if (classification) {
    if (typeof classification.category === 'string' && classification.category.trim()) {
      lines.push(`分类：${classification.category.trim()}`);
    }
    const when = Array.isArray(classification.when_to_use)
      ? classification.when_to_use.filter((cue): cue is string => typeof cue === 'string' && cue.trim().length > 0)
      : [];
    const avoid = Array.isArray(classification.avoid_when)
      ? classification.avoid_when.filter((cue): cue is string => typeof cue === 'string' && cue.trim().length > 0)
      : [];
    if (when.length > 0) lines.push(`什么时候使用：${when.join('；')}`);
    if (avoid.length > 0) lines.push(`什么时候不用：${avoid.join('；')}`);
  }

  const toolSummary = preview.tool_summary && typeof preview.tool_summary === 'object' && !Array.isArray(preview.tool_summary)
    ? preview.tool_summary as Record<string, unknown>
    : null;
  if (toolSummary) {
    const asTools = (val: unknown) => Array.isArray(val)
      ? val.filter((name): name is string => typeof name === 'string' && name.trim().length > 0)
        .map((name) => `${toolDisplayLabel(name)}（${name}）`)
      : [];
    const allowed = asTools(toolSummary.allowed_tools);
    const requires = asTools(toolSummary.requires_tools);
    const highRisk = asTools(toolSummary.high_risk_tools);
    if (allowed.length > 0) lines.push(`技能列出的可用工具：${allowed.join('、')}`);
    if (requires.length > 0) lines.push(`技能需要的工具：${requires.join('、')}`);
    if (highRisk.length > 0) lines.push(`技能列出的高风险工具：${highRisk.join('、')}（仅供参考，不会自动授权）`);
  }

  if (typeof preview.diff === 'string' && preview.diff.trim()) lines.push(preview.diff.trim());

  const text = lines.join('\n').trim();
  if (!text) return null;
  return text.length > 12_000 ? `${text.slice(0, 12_000)}\n…预览已截断` : text;
}

export function ApprovalItem({
  item,
  waitingKind,
  queueIndex,
  queueTotal,
  expiresAt,
  onAction,
  resolvingInteractionId,
  interactionErrors,
  interactionResults,
}: {
  item: Record<string, unknown>;
  waitingKind: string;
  queueIndex: number;
  queueTotal: number;
  expiresAt: string | null;
  onAction: (item: Record<string, unknown>, action: { decision?: 'approve' | 'reject'; answer?: string }) => void;
  resolvingInteractionId: string | null;
  interactionErrors: Record<string, string>;
  interactionResults: Record<string, { message: string; answer?: string }>;
}) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const previewId = `approval-preview-${useId().replace(/:/g, '')}`;
  const [answer, setAnswer] = useState('');
  const [multipleAnswers, setMultipleAnswers] = useState(false);
  const [selectedOptions, setSelectedOptions] = useState<number[]>([]);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const answerInputId = useId();
  useEffect(() => {
    if (!expiresAt) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => setNowMs(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, [expiresAt]);
  const expiresMs = expiresAt ? Date.parse(expiresAt) : Number.NaN;
  const expired = Boolean(expiresAt && !Number.isNaN(expiresMs) && expiresMs <= nowMs);
  const args = item.args && typeof item.args === 'object' ? (item.args as Record<string, unknown>) : {};
  const toolName = String(item.tool_name ?? '');
  const itemKind = String(item.kind ?? waitingKind);
  const isQuestion =
    itemKind === 'question' || toolName === 'ask_user_question' || toolName === 'ask_story_direction';
  const question = typeof args.question === 'string'
    ? args.question
    : typeof item.question === 'string'
      ? item.question
      : '';
  const options = Array.isArray(args.options)
    ? args.options.filter((option): option is string => typeof option === 'string')
    : [];
  const chosenAnswers = options.filter((_option, index) => selectedOptions.includes(index)).join('\n');
  const submissionAnswer = multipleAnswers
    ? [chosenAnswers, answer.trim() ? `${chosenAnswers ? '补充：' : ''}${answer.trim()}` : ''].filter(Boolean).join('\n\n')
    : answer.trim();
  const toggleAnswerMode = () => {
    if (multipleAnswers) {
      setAnswer(submissionAnswer);
      setSelectedOptions([]);
    } else {
      const selectedIndex = options.indexOf(answer);
      if (selectedIndex >= 0) {
        setSelectedOptions([selectedIndex]);
        setAnswer('');
      }
    }
    setMultipleAnswers((multiple) => !multiple);
  };
  const interactionKey = String(item.interaction_id ?? item.tool_call_id ?? 'pending-item');
  const busy = resolvingInteractionId === interactionKey;
  const blocked = resolvingInteractionId !== null;
  const error = interactionErrors[interactionKey];
  const resolvedResult = interactionResults[interactionKey];
  const resolvedMessage = resolvedResult?.message;
  const path = typeof args.path === 'string' ? args.path : null;
  const previewTarget = item.preview && typeof item.preview === 'object' && typeof (item.preview as Record<string, unknown>).target === 'string'
    ? (item.preview as Record<string, unknown>).target as string : null;
  const authorTarget = path ?? previewTarget;
  const navigableTarget = authorTarget && /\.md$/i.test(authorTarget) && !/^(?:[a-z]+:|\/)|(?:^|\/)\.\.(?:\/|$)/i.test(authorTarget) ? authorTarget : null;
  const boundVersion =
    typeof args.expected_hash === 'string'
      ? args.expected_hash
      : typeof item.version === 'number'
        ? String(item.version)
        : null;
  const preview = approvalPreviewText(item.preview);
  const requiresRevalidation = item.revalidation_code === 'approval_revalidation_required';
  const questionFields = isQuestion ? ['question', 'options'] : [];
  const otherArgs = Object.entries(args).filter(
    ([key]) => key !== 'path' && key !== 'expected_hash' && !questionFields.includes(key),
  );
  // 长的那一类（写文件的正文）单独成行并可展开：把它们挤进一个 `truncate` 的行，
  // 作者批准的就是自己没读到的东西 —— 这一格是真后端量出来的（见进度记录 card 那一档）。
  const stringArgs = otherArgs.filter(([, value]) => isLongString(value));
  const restArgs = otherArgs.filter(([, value]) => !isLongString(value));
  const operationLabel = toolName || String(item.kind ?? '未知操作');

  return (
    <div
      role="group"
      aria-label={`${resolvedMessage ? '已处理' : isQuestion ? '待回答' : '待确认'}：${APPROVAL_ACTION_LABELS[operationLabel] ?? (isQuestion ? '回答问题' : '执行操作')}`}
      className="flex min-h-0 flex-1 flex-col"
      data-testid="approval-item"
    >
      <div data-testid="approval-item-body" className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3">
        <header className="flex min-w-0 items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="break-words pr-1 text-body font-medium leading-5 text-ink">
              {isQuestion ? question || 'AI 助手需要你补充信息。' : approvalTitle(toolName, path)}
            </h3>
          </div>
          {!isQuestion ? (
            <span className="shrink-0 rounded-full bg-orange-tint px-2 py-1 text-meta font-medium text-orange">
              需要批准
            </span>
          ) : null}
        </header>
        {isQuestion ? (
          <>
            {resolvedResult?.answer !== undefined ? (
              <p className="whitespace-pre-wrap text-ink-2">你的回答：{resolvedResult.answer}</p>
            ) : null}
            {!resolvedMessage ? (
              <>
                {options.length > 0 ? (
                  <>
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-meta text-ink-3">{multipleAnswers ? '可选择多项' : '选择一项，或输入回答'}</p>
                      <Button size="xs" variant="quiet" disabled={blocked} aria-pressed={multipleAnswers} onClick={toggleAnswerMode}>
                        {multipleAnswers ? '改为单选' : '改为多选'}
                      </Button>
                    </div>
                    <GlideMenu
                      role="group"
                      aria-label={multipleAnswers ? '选择回答（可多选）' : '选择回答'}
                      className="mt-1 flex min-w-0 flex-col gap-1"
                    >
                      {options.map((option, index) => {
                        const selected = multipleAnswers
                          ? selectedOptions.includes(index)
                          : answer === option;
                        return (
                          <button
                            key={`${index}:${option}`}
                            type="button"
                            data-menu-row
                            aria-pressed={selected}
                            disabled={blocked}
                            onClick={() => {
                              if (multipleAnswers) {
                                setSelectedOptions((current) => selected
                                  ? current.filter((value) => value !== index)
                                  : [...current, index]);
                              } else {
                                setAnswer(option);
                              }
                            }}
                            className={cn(
                              'relative z-10 flex min-h-8 items-center gap-2 rounded-control px-2 py-1 text-left transition-colors duration-100 disabled:pointer-events-none disabled:opacity-50',
                              selected && 'bg-accent-tint/60',
                            )}
                          >
                            <span className={cn(
                              'grid size-4 shrink-0 place-items-center transition-colors duration-150',
                              multipleAnswers ? 'rounded-chip' : 'rounded-full',
                              selected
                                ? 'bg-ink text-canvas'
                                : 'text-transparent shadow-[inset_0_0_0_1.5px_var(--line-strong)]',
                            )}>
                              {multipleAnswers ? (
                                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                  <path d="M20 6L9 17l-5-5" />
                                </svg>
                              ) : (
                                <span className={cn('size-1.5 rounded-full bg-canvas transition-transform duration-150', selected ? 'scale-100' : 'scale-0')} />
                              )}
                            </span>
                            <span className={cn('min-w-0 break-words text-ui', selected ? 'font-medium text-ink' : 'text-ink-2')}>
                              {option}
                            </span>
                          </button>
                        );
                      })}
                      <label
                        data-menu-row
                        htmlFor={answerInputId}
                        className="relative z-10 flex min-h-8 items-center rounded-control px-1.5 py-1 transition-colors duration-100"
                      >
                        <span className="sr-only">
                          {multipleAnswers ? '补充说明（可选）' : '也可以补充说明'}
                        </span>
                        <textarea
                          id={answerInputId}
                          aria-label={multipleAnswers ? '补充说明（可选）' : '也可以补充说明'}
                          value={answer}
                          disabled={blocked}
                          onChange={(event) => setAnswer(event.currentTarget.value)}
                          placeholder={multipleAnswers ? '补充其他要求…' : '也可以补充说明…'}
                          rows={Math.min(3, Math.max(1, answer.split('\n').length))}
                          className="max-h-20 min-h-6 min-w-0 flex-1 resize-none overflow-y-auto bg-transparent pl-1.5 py-1 text-ui text-ink outline-none placeholder:text-ink-3"
                        />
                      </label>
                    </GlideMenu>
                  </>
                ) : null}
                {options.length === 0 ? (
                  <>
                    <label htmlFor={answerInputId} className="text-meta text-ink-3">回答问题</label>
                    <textarea
                      id={answerInputId}
                      value={answer}
                      disabled={blocked}
                      onChange={(event) => setAnswer(event.currentTarget.value)}
                      placeholder="写下你的回答"
                      rows={2}
                      className="w-full resize-y rounded-control border border-line bg-field px-3 py-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    />
                  </>
                ) : null}
              </>
            ) : null}
          </>
        ) : null}
        {!isQuestion && requiresRevalidation ? (
          <InlineNotice tone="warning" role="note" compact>
            无法确认这次操作与上次批准的内容一致。请重新检查下方预览，再决定是否批准。
          </InlineNotice>
        ) : null}
        {!isQuestion ? <ApprovalChangePreview preview={item.preview} target={authorTarget} onOpenTarget={navigableTarget ? () => {
          useDocumentsStore.getState().requestOpenPath(navigableTarget);
          useLayoutStore.getState().openDock();
        } : undefined} /> : null}
        {!isQuestion ? otherArgs.filter(([key, value]) => (key === 'content' || key === 'command') && typeof value === 'string' && !isLongString(value)).map(([key, value]) => <div key={key} className="text-ui"><p className="mb-1 text-meta text-ink-3">{key === 'content' ? '待写入正文' : '将运行的命令'}</p><p className="whitespace-pre-wrap break-words text-ink-2">{String(value)}</p></div>) : null}
        {!isQuestion ? <details className="rounded-control border border-line-soft bg-inset/50 px-2.5 py-1.5 text-ui text-ink-2">
          <summary className="cursor-pointer rounded-control py-1 text-meta font-medium text-ink-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">技术详情</summary>
          <p data-testid="approval-status" className="mt-1 break-all font-mono text-meta">{operationLabel}</p>
        {/* The binding remains inspectable; collapsing presentation never changes approval args. */}
        {!isQuestion && (path || boundVersion) ? (
          <dl className="grid min-w-0 gap-x-2 gap-y-1 border-t border-line pt-2 text-ui sm:grid-cols-[3.5rem_minmax(0,1fr)]">
            {path ? <>
              <dt className="text-ink-3">目标</dt>
              <dd className="min-w-0 break-all font-mono text-ink-2">{path}</dd>
            </> : null}
            {boundVersion ? <>
              <dt className="text-ink-3">版本</dt>
              <dd className="min-w-0 break-all font-mono text-ink-2">{boundVersion}</dd>
            </> : null}
          </dl>
        ) : null}
        {!isQuestion && restArgs.length > 0 ? (
          <span className="break-words text-ui text-ink-2">
            {restArgs.map(([key, value]) => `${approvalFieldLabel(key)}：${formatHumanValue(value)}`).join(' · ')}
          </span>
        ) : null}
        </details> : null}
        {!isQuestion ? stringArgs.map(([key, value]) => (
          <ArgLine key={key} label={key} value={String(value)} />
        )) : null}
        {!isQuestion && preview ? (
          <>
            <button
              type="button"
              onClick={() => setPreviewOpen((open) => !open)}
              aria-expanded={previewOpen}
              aria-controls={previewId}
              className="self-start text-meta font-medium text-accent-ink underline underline-offset-2"
            >
              {previewOpen ? '收起完整预览' : `展开完整预览（${preview.length} 字）`}
            </button>
            {previewOpen ? (
              <span id={previewId} data-testid="approval-preview" className="max-h-56 overflow-auto whitespace-pre-wrap rounded-control bg-field p-3 text-ui leading-5 text-ink-2">
                {preview}
              </span>
            ) : null}
          </>
        ) : null}
        {resolvedMessage ? (
          <InlineNotice tone="success" role="status" compact>
            {resolvedMessage}
          </InlineNotice>
        ) : null}
        {error ? (
          <InlineNotice tone="error" role="alert" compact>
            {error}
          </InlineNotice>
        ) : null}
      </div>

      {!resolvedMessage ? (
        <footer data-testid="approval-submit-footer" className="flex shrink-0 items-center justify-between gap-3 border-t border-line px-3 py-2.5">
          <div className="flex min-w-0 items-center gap-2 text-ui font-medium tabular-nums text-ink-3" aria-live="polite">
            <span
              data-testid="approval-step-counter"
              aria-label={`第 ${queueIndex} 项，共 ${queueTotal} 项`}
              className="inline-flex overflow-hidden"
            >
              <span className="approval-step-roll" aria-hidden="true">{queueIndex} / {queueTotal}</span>
            </span>
            {expiresAt ? (
              <>
                <span aria-hidden="true">·</span>
                <span data-testid="interaction-expires" className={cn('truncate', expired && 'text-red')}>
                  {expired ? '确认请求已过期' : relativeFromNow(expiresAt, nowMs)}
                </span>
                <span data-testid="interaction-expires-raw" className="sr-only">{expiresAt}</span>
              </>
            ) : null}
          </div>
          {isQuestion ? (
            <Button
              size="sm"
              variant="primary"
              disabled={blocked || expired || !submissionAnswer}
              onClick={() => onAction(item, { answer: submissionAnswer })}
            >
              {busy ? '正在提交…' : '提交回答'}
            </Button>
          ) : (
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="quiet"
                disabled={blocked || expired}
                onClick={() => onAction(item, { decision: 'reject' })}
              >
                拒绝
              </Button>
              <Button
                size="sm"
                variant="accent"
                disabled={blocked || expired}
                onClick={() => onAction(item, { decision: 'approve' })}
              >
                {busy ? '正在提交…' : '批准'}
              </Button>
            </div>
          )}
        </footer>
      ) : null}
    </div>
  );
}

/** 作者带走的一串事实：只有定位用的 id、码与次数，不含模型原文。 */
