import { useId, useState } from 'react';

import { cn } from '../../../lib/utils';
import type { AgentChildRunView } from '../../../domain/agentStream';
import type { AppLinkTarget } from '../../../domain/appLinks';
import { childRunStatusLabel } from '../ChildRuns';

import {
  isSearchCall,
  recordValue,
  searchQuery,
  searchSources,
  toolChipSummary,
  toolDisplayLabel,
  type ExecutionCall,
  type ToolChipIconKind,
} from './eventProjection';
import { extractProposalLinkFromResult, PROPOSAL_STAGE_TOOLS } from './proposalLinks';

/**
 * 工具调用的渲染（2026-11-23 审计 P3-1）。
 *
 * 从 `Timeline.tsx` 搬出来：工具芯片、调用详情、子任务关联。
 * 它们只吃 `ExecutionCall[]`，不碰回合状态。
 */

export function ToolChipIcon({ kind, className }: { kind: ToolChipIconKind; className?: string }) {
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={cn('shrink-0', className)}
    >
      {kind === 'search' ? <><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></> : null}
      {kind === 'write' ? <path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z" /> : null}
      {kind === 'run' ? <><path d="m4 17 6-5-6-5" /><path d="M12 19h8" /></> : null}
      {kind === 'read' ? <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" /></> : null}
      {kind === 'tool' ? <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-1.8 3.1-.2-.1a1.7 1.7 0 0 0-1.8.1l-.2.1h-3.6l-.1-.2a1.7 1.7 0 0 0-1.5-1.1 1.7 1.7 0 0 0-1.2.4l-.2.1-3.1-1.8.1-.2a1.7 1.7 0 0 0-.1-1.8l-.1-.2v-3.6l.2-.1a1.7 1.7 0 0 0 1.1-1.5 1.7 1.7 0 0 0-.4-1.2l-.1-.2 1.8-3.1.2.1a1.7 1.7 0 0 0 1.8-.1l.2-.1h3.6l.1.2a1.7 1.7 0 0 0 1.5 1.1 1.7 1.7 0 0 0 1.2-.4l.2-.1 3.1 1.8-.1.2a1.7 1.7 0 0 0 .1 1.8l.1.2v3.6l-.2.1a1.7 1.7 0 0 0-1.1 1.5Z" /></> : null}
    </svg>
  );
}

export function ToolCallRow({
  call,
  childRuns,
  detailId,
  open,
  onToggle,
  onOpenVersion,
  onOpenNarrativeTarget,
  onOpenAppLink,
}: {
  call: ExecutionCall;
  childRuns: AgentChildRunView[];
  detailId: string;
  open: boolean;
  onToggle: (key: string) => void;
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows', proposalId?: string | null) => void;
  onOpenNarrativeTarget?: (target: 'threads' | 'book-blueprint') => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  const summary = toolChipSummary(call);
  return (
    <li key={call.key} style={{ animation: 'fade-up 240ms cubic-bezier(0.23,1,0.32,1) both' }}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={detailId}
        aria-label={summary.detail.includes(call.toolName) ? undefined : `${summary.label} ${summary.detail} ${call.toolName}`}
        onClick={() => onToggle(call.key)}
        className="group/row -mx-[3px] flex h-7 w-[calc(100%+6px)] min-w-0 items-center gap-2 rounded-control px-[3px] text-left transition-colors duration-100 hover:bg-hover-2"
      >
        <span className="relative flex size-4 shrink-0 items-center justify-center text-ink-3">
          <ToolChipIcon
            kind={summary.icon}
            className={cn('transition-opacity duration-100 group-hover/row:opacity-0', open && 'opacity-0')}
          />
          <svg
            width="12"
            height="12"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
            className={cn(
              'absolute transition-[opacity,transform] duration-150 group-hover/row:opacity-100',
              open ? 'rotate-0 opacity-100' : '-rotate-90 opacity-0',
            )}
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
        </span>
        <span className="shrink-0 text-meta font-medium text-ink">{summary.label}</span>
        <span
          title={summary.detail}
          className={cn(
            'inline-flex h-5.5 min-w-0 flex-1 items-center truncate rounded-chip bg-field px-1.5 text-meta text-ink-2 shadow-hairline transition-colors duration-100 group-hover/row:bg-hover-2',
            summary.mono && 'font-mono',
          )}
        >
          {summary.detail}
        </span>
        {call.status ? (
          <span
            className={cn(
              'shrink-0 text-meta',
              call.status === '失败'
                ? 'rounded-chip bg-red-tint px-1.5 py-0.5 font-medium text-red'
                : call.status === '等待确认' || call.status === '状态未知'
                  ? 'rounded-chip bg-orange-tint px-1.5 py-0.5 font-medium text-orange'
                  : call.status === '执行中'
                    ? 'rounded-chip bg-accent-tint px-1.5 py-0.5 font-medium text-accent-ink'
                    : 'text-ink-3',
            )}
          >
            {call.status}
          </span>
        ) : null}
      </button>

      <div
        id={detailId}
        aria-hidden={!open}
        inert={!open}
        className="grid transition-[grid-template-rows,opacity] duration-300 motion-reduce:transition-none"
        style={{
          display: open ? 'grid' : 'none',
          gridTemplateRows: open ? '1fr' : '0fr',
          opacity: open ? 1 : 0,
          transitionTimingFunction: 'cubic-bezier(0.23, 1, 0.32, 1)',
        }}
      >
        <div className="min-h-0 overflow-hidden">
          <div className="mt-1 mb-1 ml-2 flex flex-col gap-1 border-l border-line py-0.5 pl-3.5">
            <div data-testid={`tool-call-detail-${call.key}`}>
              <ToolCallDetails
                call={call}
                onOpenVersion={onOpenVersion}
                onOpenNarrativeTarget={onOpenNarrativeTarget}
                onOpenAppLink={onOpenAppLink}
              />
              <ChildAgentAssociations
                children={childRuns.filter((child) => child.tool_call_id === call.key)}
              />
            </div>
          </div>
        </div>
      </div>
    </li>
  );
}

export function ToolCallChips({ calls, childRuns, onOpenVersion, onOpenNarrativeTarget, onOpenAppLink }: {
  calls: ExecutionCall[];
  childRuns: AgentChildRunView[];
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows', proposalId?: string | null) => void;
  onOpenNarrativeTarget?: (target: 'threads' | 'book-blueprint') => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  const [open, setOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [openRows, setOpenRows] = useState<Set<string>>(() => new Set());
  const groupId = `agent-tool-calls-${useId().replace(/:/g, '')}`;
  const recentCalls = showAll ? calls : calls.slice(-4);
  const earlierCount = calls.length - recentCalls.length;
  if (calls.length === 0) return null;

  function toggleRow(key: string) {
    setOpenRows((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  return (
    <section data-testid="tool-call-chips" className="w-full max-w-[var(--answer-max)] pb-1 px-1 text-ink-2" aria-label="工具调用">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={groupId}
        onClick={() => setOpen((current) => !current)}
        className="-mx-2 flex w-fit items-center gap-2 rounded-control px-1.5 py-1 text-meta transition-colors duration-100 hover:bg-hover-2"
      >
        <svg
          width="12"
          height="12"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
          className={cn('shrink-0 transition-transform duration-200', !open && '-rotate-90')}
        >
          <path d="M6 9l6 6 6-6" />
        </svg>
        <span className="tabular-nums">工具调用 · {calls.length}</span>
      </button>

      <div
        id={groupId}
        aria-hidden={!open}
        inert={!open}
        className="grid transition-[grid-template-rows,opacity] duration-300 motion-reduce:transition-none"
        style={{ display: open ? 'grid' : 'none', gridTemplateRows: open ? '1fr' : '0fr', opacity: open ? 1 : 0 }}
      >
        <div className="-mx-1 overflow-hidden px-1.5 pb-1">
          <ol className="mt-2 flex flex-col gap-1" aria-label="工具步骤">
            {recentCalls.map((call, index) => (
              <ToolCallRow
                key={call.key}
                call={call}
                childRuns={childRuns}
                detailId={`${groupId}-step-${index}`}
                open={openRows.has(call.key)}
                onToggle={toggleRow}
                onOpenVersion={onOpenVersion}
                onOpenNarrativeTarget={onOpenNarrativeTarget}
                onOpenAppLink={onOpenAppLink}
              />
            ))}
          </ol>
          {earlierCount > 0 || showAll && calls.length > 4 ? (
            <button
              type="button"
              onClick={() => setShowAll((current) => !current)}
              className="mt-1 inline-flex h-7 items-center rounded-chip px-1.5 text-meta text-ink-3 underline decoration-transparent underline-offset-2 transition-colors hover:text-ink-2 hover:decoration-current"
            >
              {showAll ? '收起较早调用' : `+${earlierCount} 个较早调用`}
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}

export function ToolCallDetails({ call, onOpenVersion, onOpenNarrativeTarget, onOpenAppLink }: {
  call: ExecutionCall;
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows', proposalId?: string | null) => void;
  onOpenNarrativeTarget?: (target: 'threads' | 'book-blueprint') => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  if (isSearchCall(call)) {
    const sources = searchSources(call.result);
    if (sources.length > 0) return <SearchTrace calls={[call]} />;
  }

  const extractedLink = call.status === '已完成'
    ? extractProposalLinkFromResult(call.toolName, call.result)
    : null;
  const showProposalJump = call.status === '已完成' && (
    PROPOSAL_STAGE_TOOLS.has(call.toolName) || extractedLink !== null
  );
  const canJumpProposal = showProposalJump && Boolean((extractedLink && onOpenAppLink) || onOpenVersion);
  const directTarget = call.status === '已完成'
    ? call.toolName === 'stage_thread_change'
      ? 'threads'
      : call.toolName === 'stage_blueprint_proposal'
        ? 'book-blueprint'
        : null
    : null;

  return (
    <>
      <ol className="flex flex-col gap-1" aria-label={`${toolDisplayLabel(call.toolName)} 状态记录`}>
        {call.steps.map((step) => {
          const timeLabel = stepTimeLabel(step.createdAt);
          return (
            <li key={step.sequence} className="flex min-w-0 items-center justify-between gap-3">
              <span className="min-w-0 text-meta leading-[1.6] text-ink-2">{step.label}</span>
              {timeLabel ? <time dateTime={step.createdAt ?? undefined} className="shrink-0 font-mono text-meta text-ink-3 tabular-nums">{timeLabel}</time> : null}
            </li>
          );
        })}
        {call.steps.length === 0 ? <li className="text-meta text-ink-3">暂无状态记录</li> : null}
      </ol>
      {canJumpProposal || (directTarget && onOpenNarrativeTarget) ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {canJumpProposal ? (
            <button
              type="button"
              onClick={() => {
                if (onOpenAppLink && extractedLink) onOpenAppLink(extractedLink.target);
                else onOpenVersion?.('proposals');
              }}
              className="rounded-control border border-line bg-surface px-2 py-1 text-meta text-accent-ink hover:bg-hover"
            >
              前往版本管理采用
            </button>
          ) : null}
          {directTarget && onOpenNarrativeTarget ? (
            <button
              type="button"
              onClick={() => onOpenNarrativeTarget(directTarget)}
              className="rounded-control border border-line bg-surface px-2 py-1 text-meta text-ink-2 hover:bg-hover hover:text-ink"
            >
              {directTarget === 'threads' ? '在故事线查看' : '查看全书蓝图'}
            </button>
          ) : null}
        </div>
      ) : null}
      {call.toolName === 'apply_story_proposals' ? <StoryApplyBusinessSummary result={call.result} /> : null}
    </>
  );
}

export function childAgentProfileLabel(profile: string): string {
  if (profile === 'staged-collaboration') return '协作子代理（草案/提案）';
  if (profile === 'readonly-analysis') return '分析子代理';
  return '子代理';
}

export function ChildAgentAssociations({ children }: { children: AgentChildRunView[] }) {
  if (children.length === 0) return null;
  return (
    <ul
      aria-label="调用的子 Agent"
      className="mt-2 flex flex-col gap-1 border-t border-line/70 pt-1.5"
      data-testid="child-agent-association"
    >
      {children.map((child) => (
        <li key={child.child_run_id} className="min-w-0 text-meta leading-[1.6]">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-medium text-ink-2">{childAgentProfileLabel(child.profile)}</span>
            <span className="text-ink-3">{childRunStatusLabel(child.status)}</span>
          </p>
          {child.instruction ? (
            <p className="mt-1 whitespace-pre-wrap break-words text-ink-3">{child.instruction}</p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function stepTimeLabel(createdAt: string | null): string | null {
  if (!createdAt) return null;
  const timestamp = Date.parse(createdAt);
  if (!Number.isFinite(timestamp)) return null;
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(timestamp);
}

export function ExecutionStepIcon({ status }: { status: string }) {
  if (status === '执行中') {
    return (
      <span
        aria-hidden="true"
        className="size-3 shrink-0 rounded-full border-[1.5px] border-line-strong"
        style={{ animation: 'spin 700ms linear infinite', borderTopColor: 'var(--ink-2)' }}
      />
    );
  }
  if (status === '已完成') {
    return (
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0 text-ink-3">
        <path d="M20 6L9 17l-5-5" />
      </svg>
    );
  }
  if (status === '失败') {
    return (
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" aria-hidden="true" className="shrink-0 text-red">
        <path d="M18 6 6 18M6 6l12 12" />
      </svg>
    );
  }
  return <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-ink-3" />;
}

export function SearchTrace({ calls }: { calls: ExecutionCall[] }) {
  return (
    <div className="flex flex-col gap-1" aria-label="搜索轨迹">
      {calls.map((call) => {
        const query = searchQuery(call);
        const sources = searchSources(call.result);
        return (
          <div key={call.key} className="flex flex-col gap-1">
            {query ? (
              <div className="flex min-h-6 items-center gap-2 rounded-control px-1.5" style={{ animation: 'fade-in 300ms ease-out both' }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--ink-3)" strokeWidth="2" strokeLinecap="round" aria-hidden="true" className="shrink-0">
                  <circle cx="11" cy="11" r="7" />
                  <path d="M21 21l-4.3-4.3" />
                </svg>
                <span className="min-w-0 text-meta text-ink-2">{query}</span>
              </div>
            ) : null}
            {sources.map((source, index) => {
              const row = (
                <>
                  <span className={cn('flex size-3.5 shrink-0 items-center justify-center rounded-full text-white', ['bg-accent', 'bg-orange', 'bg-green'][index % 3])} aria-hidden="true">
                    <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" className="shrink-0">
                      <circle cx="12" cy="12" r="9" />
                      <path d="M3.5 12h17M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" />
                    </svg>
                  </span>
                  <span className="min-w-0 truncate text-meta text-ink">{source.label}</span>
                  {source.detail ? <span className="shrink-0 text-meta text-ink-3">{source.detail}</span> : null}
                </>
              );
              const className = 'flex min-h-7 w-full items-center gap-2 rounded-control px-1.5 py-0.5 text-left transition-colors duration-150 hover:bg-hover';
              return (
                <div key={`${call.key}:${source.label}`} className="flex flex-col">
                  {source.href ? <a href={source.href} target="_blank" rel="noreferrer" className={className}>{row}</a> : <div className={className}>{row}</div>}
                </div>
              );
            })}
            {!query && sources.length === 0 ? (
              <div className="flex min-h-7 items-center gap-2 rounded-control px-1.5 py-0.5 text-meta text-ink-2">
                <ExecutionStepIcon status={call.status} />
                <span>{toolDisplayLabel(call.toolName)}</span>
                <span className="ml-auto text-meta text-ink-3">{call.status}</span>
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function nonNegativeCount(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 64 ? value : null;
}

function businessId(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const candidate = value.trim();
  return candidate && candidate.length <= 240 && !/[\u0000-\u001f\u007f]/.test(candidate) ? candidate : null;
}

export function StoryApplyBusinessSummary({ result }: { result: unknown }) {
  const business = recordValue(recordValue(result).business_result);
  if (business.schema_version !== 1 || business.kind !== 'story_proposal_apply') return null;

  const state = business.state === 'complete' || business.state === 'partial' ? business.state : 'unknown';
  const requested = nonNegativeCount(business.requested_count);
  const committed = nonNegativeCount(business.committed_count);
  const already = nonNegativeCount(business.already_committed_count);
  const failed = nonNegativeCount(business.failed_count);
  const notAttempted = nonNegativeCount(business.not_attempted_count);
  const verifiedCounts = [requested, committed, already, failed, notAttempted].every((value) => value !== null);
  const complete = state === 'complete' && business.complete === true && verifiedCounts;
  const partial = state === 'partial' && business.complete === false && verifiedCounts;
  const applied = Array.isArray(business.applied) ? business.applied.slice(0, 64) : [];
  const failedItems = Array.isArray(business.failed) ? business.failed.slice(0, 64) : [];
  const notAttemptedIds = Array.isArray(business.not_attempted_proposal_ids)
    ? business.not_attempted_proposal_ids.slice(0, 64)
    : [];

  return (
    <section data-testid="story-apply-business-result" aria-label="资料采用结果" className="mt-2 rounded-control border border-line bg-inset px-2.5 py-2 text-ui text-ink-2">
      <p className="font-medium text-ink">
        {complete ? '采用完成' : partial ? '部分采用' : '采用结果暂无法确认'}
      </p>
      {complete ? (
        <p className="mt-1 text-ink-2">新写入 {committed} 项，之前已采用 {already} 项。</p>
      ) : null}
      {partial ? (
        <p className="mt-1 text-ink-2">新写入 {committed} 项，之前已采用 {already} 项，{failed} 项失败，{notAttempted} 项未尝试。</p>
      ) : null}
      {!complete && !partial ? <p className="mt-1 text-ink-2">请核对故事资料与提交记录后再继续。</p> : null}
      {applied.length > 0 || failedItems.length > 0 || notAttemptedIds.length > 0 ? (
        <ul className="mt-1 flex flex-col gap-1 text-ink-3">
          {applied.map((item, index) => {
            const row = recordValue(item);
            const proposalId = businessId(row.proposal_id);
            if (!proposalId) return null;
            if (row.status === 'committed') {
              const commitId = businessId(row.commit_id);
              return commitId ? <li key={`committed:${proposalId}:${index}`}>已提交：Story Commit {commitId}</li> : null;
            }
            return row.status === 'already_committed'
              ? <li key={`existing:${proposalId}:${index}`}>之前已采用：{proposalId}</li>
              : null;
          })}
          {failedItems.map((item, index) => {
            const proposalId = businessId(recordValue(item).proposal_id);
            return proposalId ? <li key={`failed:${proposalId}:${index}`}>采用失败：{proposalId}</li> : null;
          })}
          {notAttemptedIds.map((value, index) => {
            const proposalId = businessId(value);
            return proposalId ? <li key={`not-attempted:${proposalId}:${index}`}>未尝试：{proposalId}</li> : null;
          })}
        </ul>
      ) : null}
    </section>
  );
}
