import { useEffect, useId, useMemo, useRef, useState } from 'react';

import { cn } from '../../../lib/utils';
import { Button } from '../../../components/ui/Button';
import { InlineNotice } from '../../../components/ui/InlineNotice';
import { renderPreview } from '../../../domain/preview';
import { BrainstormBridge } from './BrainstormBridge';
import { MaterialChecklist } from '../../creation-guidance/MaterialChecklist';
import { parseAppLink, type AppLinkTarget } from '../../../domain/appLinks';
import { saveAnswerFeedback } from '../../../services/agent';
import type { AgentAnswerFeedbackRating } from '../../../domain/agentStream';
import { useAgentStore } from '../../../state/agent';
import { useDocumentsStore } from '../../../state/documents';
import type { SearchSource } from './eventProjection';

/**
 * 回答正文与页脚（2026-11-23 审计 P3-1）。
 *
 * 从 `Timeline.tsx` 搬出来：正文排版、流式光标、追问建议、反馈按钮。
 * 流式时的 `aria-live` 也在这里（2026-11-23 审计 P2-5）。
 */

const ANSWER_CLASS = cn(
  'answer-body max-w-[var(--answer-max)] px-1 py-1 text-body leading-relaxed break-words [overflow-wrap:anywhere]',
  '[&>span>:first-child]:mt-0 [&>span>:last-child]:mb-0',
  '[&_h1]:mt-3 [&_h1]:mb-1 [&_h1]:text-display [&_h1]:font-semibold',
  '[&_h2]:mt-3 [&_h2]:mb-1 [&_h2]:text-title [&_h2]:font-semibold',
  '[&_h3]:mt-3 [&_h3]:mb-1 [&_h3]:text-body [&_h3]:font-semibold',
  '[&_h4]:mt-2 [&_h4]:mb-1 [&_h4]:text-body [&_h4]:font-semibold [&_h4]:text-ink',
  '[&_h5]:mt-2 [&_h5]:mb-1 [&_h5]:text-ui [&_h5]:font-semibold [&_h5]:text-ink-2',
  '[&_h6]:mt-2 [&_h6]:mb-1 [&_h6]:text-meta [&_h6]:font-semibold [&_h6]:text-ink-3',
  '[&_p]:my-2 [&_strong]:font-semibold [&_b]:font-semibold',
  '[&_ul]:my-2 [&_ol]:my-2 [&_ul]:list-disc [&_ol]:list-decimal [&_ul]:pl-5 [&_ol]:pl-5 [&_li]:my-1',
  '[&_ul_ul]:my-1 [&_ul_ul]:list-[circle] [&_ul_ul_ul]:list-[square] [&_ol_ul]:my-1 [&_ul_ol]:my-1 [&_ol_ol]:my-1',
  '[&_li:has(>input[type=checkbox])]:-ml-4 [&_li:has(>input[type=checkbox])]:list-none [&_li_input[type=checkbox]]:mr-2 [&_li_input[type=checkbox]]:align-middle [&_li_input[type=checkbox]]:accent-[var(--accent)]',
  '[&_code]:rounded-chip [&_code]:bg-field [&_code]:px-1 [&_code]:font-mono [&_code]:text-ui',
  '[&_pre]:my-2 [&_pre]:overflow-x-auto [&_pre]:rounded-control [&_pre]:border [&_pre]:border-line-soft [&_pre]:bg-field [&_pre]:p-3 [&_pre]:text-ui [&_pre]:leading-relaxed [&_pre_code]:bg-transparent [&_pre_code]:p-0',
  '[&_blockquote]:my-2 [&_blockquote]:border-l-2 [&_blockquote]:border-line-strong [&_blockquote]:pl-3 [&_blockquote]:text-ink-2 [&_blockquote>:first-child]:mt-0 [&_blockquote>:last-child]:mb-0',
  '[&_a]:text-accent [&_a]:underline [&_a]:decoration-accent/50 [&_a]:underline-offset-2 [&_a:hover]:decoration-accent [&_a:focus-visible]:rounded-chip [&_a:focus-visible]:outline-none [&_a:focus-visible]:ring-2 [&_a:focus-visible]:ring-accent',
  '[&_a[data-preview-link=app]]:font-medium',
  '[&_img]:my-2 [&_img]:h-auto [&_img]:max-w-full [&_img]:rounded-control [&_img]:border [&_img]:border-line-soft',
  '[&_.preview-blocked]:cursor-help [&_.preview-blocked]:rounded-chip [&_.preview-blocked]:bg-red-tint [&_.preview-blocked]:px-1 [&_.preview-blocked]:text-red [&_.preview-blocked]:line-through',
  '[&_.preview-table-wrap]:my-3 [&_.preview-table-wrap]:max-w-full [&_.preview-table-wrap]:overflow-x-auto [&_.preview-table-wrap]:rounded-control [&_.preview-table-wrap]:border [&_.preview-table-wrap]:border-line-soft [&_.preview-table-wrap]:bg-surface',
  '[&_table]:w-full [&_table]:border-collapse [&_table]:text-left [&_table]:text-ui [&_table]:leading-snug [&_table]:tabular-nums',
  '[&_thead]:bg-field',
  '[&_th]:whitespace-nowrap [&_th]:border-b [&_th]:border-line [&_th]:px-3 [&_th]:py-2 [&_th]:font-semibold [&_th]:text-ink',
  '[&_td]:border-b [&_td]:border-line-soft [&_td]:px-3 [&_td]:py-2 [&_td]:align-top [&_td]:text-ink-2',
  '[&_th[align=left]]:text-left [&_th[align=center]]:text-center [&_th[align=right]]:text-right',
  '[&_td[align=left]]:text-left [&_td[align=center]]:text-center [&_td[align=right]]:text-right',
  '[&_tbody_tr:last-child_td]:border-b-0 [&_tbody_tr:hover]:bg-hover/40',
  '[&_hr]:my-3 [&_hr]:border-0 [&_hr]:border-t [&_hr]:border-line-soft',
  '[&_del]:text-ink-3 [&_del]:line-through [&_s]:text-ink-3 [&_s]:line-through',
  '[&_u]:underline [&_u]:underline-offset-2 [&_mark]:rounded-chip [&_mark]:bg-orange-tint [&_mark]:px-1 [&_mark]:text-ink',
  '[&_ins]:underline [&_ins]:decoration-green [&_ins]:underline-offset-2',
  '[&_sup]:align-super [&_sup]:text-[0.75em] [&_sub]:align-sub [&_sub]:text-[0.75em]',
);

/**
 * The assistant's own words, typeset instead of dumped.
 *
 * The renderer is the document preview's: marked → an inert <template> → the project's
 * link/asset policy → DOMPurify, so a model answer cannot smuggle a script or a live
 * `javascript:` link into the reading column, and a `storyide:` link stays inert the same
 * way it does in a document. A chat answer is anchored to no file, so relative targets
 * resolve against nothing and get blocked — that is the safe direction for a mistake.
 * If the pipeline itself throws, the author's text still has to reach the screen: the
 * fallback is the plain string, never an error box and never the HTML source.
 */
const STREAM_RENDER_INTERVAL_MS = 80;

export function AnswerBody({
  projectId,
  text,
  streaming = false,
  onOpenDocument,
  onOpenAppLink,
}: {
  projectId: string;
  text: string;
  streaming?: boolean;
  onOpenDocument?: (path: string) => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  const [streamedText, setStreamedText] = useState(text);
  const lastRenderedAt = useRef(0);
  const contentRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!streaming || streamedText === text) return;
    const elapsed = Date.now() - lastRenderedAt.current;
    const wait = elapsed >= STREAM_RENDER_INTERVAL_MS ? 0 : STREAM_RENDER_INTERVAL_MS - elapsed;
    const timer = window.setTimeout(() => {
      lastRenderedAt.current = Date.now();
      setStreamedText(text);
    }, wait);
    return () => {
      window.clearTimeout(timer);
    };
  }, [streaming, streamedText, text]);

  const renderedSource = streaming ? streamedText : text;

  const html = useMemo(() => {
    try {
      return renderPreview(renderedSource, { currentPath: '', projectId }, { allowAppLinks: true });
    } catch {
      return null;
    }
  }, [renderedSource, projectId]);

  useEffect(() => {
    if (streaming || !contentRef.current || html === null) return;
    let cancelled = false;
    const timers: number[] = [];
    const disposers: Array<() => void> = [];
    for (const wrap of contentRef.current.querySelectorAll<HTMLElement>('.preview-code-wrap')) {
      const pre = wrap.querySelector('pre');
      if (!pre || wrap.querySelector('.preview-code-copy')) continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'preview-code-copy';
      button.setAttribute('aria-label', '复制代码');
      button.textContent = '复制';
      const handleCopy = () => {
        const value = pre.querySelector('code')?.textContent ?? pre.textContent ?? '';
        const clipboard = typeof navigator === 'undefined' ? undefined : navigator.clipboard;
        if (!clipboard?.writeText) {
          button.textContent = '复制失败';
          return;
        }
        void clipboard.writeText(value).then(
          () => {
            if (cancelled) return;
            button.textContent = '已复制';
            timers.push(window.setTimeout(() => { button.textContent = '复制'; }, 1600));
          },
          () => {
            if (cancelled) return;
            button.textContent = '复制失败';
            timers.push(window.setTimeout(() => { button.textContent = '复制'; }, 1600));
          },
        );
      };
      button.addEventListener('click', handleCopy);
      wrap.appendChild(button);
      disposers.push(() => {
        button.removeEventListener('click', handleCopy);
        button.remove();
      });
    }
    return () => {
      cancelled = true;
      for (const timer of timers) window.clearTimeout(timer);
      for (const dispose of disposers) dispose();
    };
  }, [html, streaming]);

  const handleLinkClick = (event: React.MouseEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement | null;
    const anchor = target?.closest?.('[data-preview-link]') as HTMLElement | null;
    if (!anchor) return;
    const kind = anchor.getAttribute('data-preview-link');
    if (kind === 'internal' && anchor.tagName === 'A') {
      event.preventDefault();
      const path = anchor.getAttribute('data-preview-target');
      if (path && onOpenDocument) onOpenDocument(path);
    } else if (kind === 'app' && anchor.tagName === 'A') {
      event.preventDefault();
      if (streaming) return;
      const raw = anchor.getAttribute('data-preview-target');
      const target = raw ? parseAppLink(raw) : null;
      if (target) onOpenAppLink?.(target);
    } else if (kind === 'attachment' && anchor.tagName === 'A') {
      event.preventDefault();
    }
  };

  const cursor = streaming ? (
    <span
      aria-hidden="true"
      data-testid="answer-streaming-cursor"
      className="ml-1 inline-block h-3 w-0.5 translate-y-0.5 rounded-full bg-ink"
    />
  ) : null;

  /**
   * 流式时挂 `aria-live`（2026-11-23 审计 P2-5）：读屏用户原本听不到回答在增长。
   * 完成后**必须摘掉** —— 否则每次重渲染都会整段重读。
   * 不用 `role="status"`：那个语义是"一条状态"，会把整段当新消息播报。
   */
  const live = streaming ? { 'aria-live': 'polite' as const, 'aria-atomic': false } : {};
  if (html === null) {
    return (
      <p data-testid="answer-body" className={cn(ANSWER_CLASS, 'whitespace-pre-wrap')} {...live}>
        {text}{cursor}
      </p>
    );
  }
  return (
    <div
      data-testid="answer-body"
      className={cn(
        ANSWER_CLASS,
        streaming && '[&_a[data-preview-link=app]]:pointer-events-none [&_a[data-preview-link=app]]:opacity-70',
      )}
      onClick={handleLinkClick}
      {...live}
    >
      <span ref={contentRef} dangerouslySetInnerHTML={{ __html: html }} />
      {cursor}
    </div>
  );
}

interface AnswerFollowUp {
  label: string;
  prompt: string;
}

const ANSWER_FOLLOW_UP_LIMIT = 2;
const GENERIC_FOLLOW_UP_TOPICS = new Set(['总结', '结论', '小结', '概述', '整体', '如下', '其他']);

function cleanFollowUpTopic(value: string): string {
  return value
    .replace(/^\s*(?:[-*+]\s+|\d+[.)、]\s*)/u, '')
    .replace(/^#{1,6}\s*/u, '')
    .replace(/\*\*|__|~~|`/gu, '')
    .replace(/^[一二三四五六七八九十0-9]+、\s*/u, '')
    .replace(/\s+/gu, ' ')
    .replace(/[。！？!?；;，,：:]+$/u, '')
    .trim()
    .slice(0, 48);
}

function followUpTerms(value: string): Set<string> {
  const terms = new Set<string>();
  const chunks = value.toLocaleLowerCase().match(/[\u3400-\u9fff]{2,}|[a-z0-9][a-z0-9._/-]*/giu) ?? [];
  for (const chunk of chunks) {
    if (/^[\u3400-\u9fff]+$/u.test(chunk)) {
      for (let index = 0; index < chunk.length - 1; index += 1) {
        terms.add(chunk.slice(index, index + 2));
      }
    } else {
      terms.add(chunk);
    }
  }
  return terms;
}

/**
 * Build suggestions from this turn's own prompt and answer. We use answer
 * headings, labeled bullets, quoted phrases, and code terms as topic candidates;
 * a suggestion is omitted when the answer provides no concrete topic to follow.
 */
function answerFollowUps(prompt: string, answer: string): AnswerFollowUp[] {
  const candidates: string[] = [];
  const boundedAnswer = answer
    .replace(/\[([^\]\n]+)\]\(yanxu:\/\/[^)\s]+\)/gu, '$1')
    .slice(0, 80_000);
  const headings = boundedAnswer.matchAll(/^#{1,6}\s+(.+?)\s*#*\s*$/gmu);
  for (const match of headings) candidates.push(match[1]);

  const labeledBullets = boundedAnswer.matchAll(/^\s*(?:[-*+]\s+|\d+[.)、]\s+)\*\*([^*\n]{2,48})\*\*/gmu);
  for (const match of labeledBullets) candidates.push(match[1]);

  const quotedPhrases = boundedAnswer.matchAll(/[“「『]([^”」』\n]{2,32})[”」』]/gu);
  for (const match of quotedPhrases) candidates.push(match[1]);

  const codeTerms = boundedAnswer.matchAll(/`([^`\n]{2,32})`/gu);
  for (const match of codeTerms) candidates.push(match[1]);

  const seen = new Set<string>();
  const topics = candidates.flatMap((candidate) => {
    const topic = cleanFollowUpTopic(candidate);
    if (
      topic.length < 2 || GENERIC_FOLLOW_UP_TOPICS.has(topic) || seen.has(topic.toLocaleLowerCase())
    ) return [];
    seen.add(topic.toLocaleLowerCase());
    return [topic];
  }).slice(0, 40);

  const promptTerms = followUpTerms(prompt.slice(0, 4_000));
  return topics
    .map((topic, order) => {
      const topicTerms = followUpTerms(topic);
      let relevance = 0;
      for (const term of topicTerms) {
        if (promptTerms.has(term)) relevance += term.length > 2 ? 2 : 1;
      }
      return { topic, order, relevance };
    })
    .sort((left, right) => right.relevance - left.relevance || left.order - right.order)
    .slice(0, ANSWER_FOLLOW_UP_LIMIT)
    .map(({ topic }) => ({
      label: `展开「${topic}」`,
      prompt: `请结合本轮对话，进一步展开「${topic}」，并说明它与我刚才问题的关系。`,
    }));
}

export function AnswerFooter({
  onOpenAppLink,
  prompt,
  text,
  projectId,
  sessionId,
  turnId,
  attemptId,
  initialFeedback,
  sources,
  canFollowUp,
  canRegenerate,
  onRegenerate,
}: {
  prompt: string;
  text: string;
  projectId: string;
  sessionId: string;
  turnId: string;
  attemptId: string | null;
  initialFeedback: AgentAnswerFeedbackRating;
  sources: SearchSource[];
  onOpenAppLink?: (target: AppLinkTarget) => void;
  canFollowUp: boolean;
  canRegenerate: boolean;
  onRegenerate: () => Promise<'ok' | 'failed' | 'unauthorized' | 'not-found'>;
}) {
  const prefillComposer = useAgentStore((state) => state.prefillComposer);
  const canInsertToDoc = useDocumentsStore((state) => {
    const id = state.activeDocumentId;
    if (!id) return false;
    const doc = state.openDocuments.find((item) => item.documentId === id);
    return Boolean(doc && !doc.truncated);
  });
  const sourceListId = useId();
  const followUps = useMemo(() => answerFollowUps(prompt, text), [prompt, text]);
  const [copyOutcome, setCopyOutcome] = useState<'idle' | 'copied' | 'failed'>('idle');
  const [insertOutcome, setInsertOutcome] = useState<'idle' | 'inserted' | 'blocked'>('idle');
  const copyTimerRef = useRef<number | null>(null);
  const insertTimerRef = useRef<number | null>(null);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [feedback, setFeedback] = useState<AgentAnswerFeedbackRating>(initialFeedback);
  const [savingFeedback, setSavingFeedback] = useState(false);
  const [feedbackNotice, setFeedbackNotice] = useState('');
  const [feedbackError, setFeedbackError] = useState('');
  const [regenerating, setRegenerating] = useState(false);
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      if (insertTimerRef.current !== null) window.clearTimeout(insertTimerRef.current);
    };
  }, []);

  function insertIntoActiveDoc() {
    if (insertTimerRef.current !== null) {
      window.clearTimeout(insertTimerRef.current);
      insertTimerRef.current = null;
    }
    const result = useDocumentsStore.getState().insertTextIntoActiveDocument(text);
    setInsertOutcome(result.kind === 'inserted' ? 'inserted' : 'blocked');
    insertTimerRef.current = window.setTimeout(() => { setInsertOutcome('idle'); }, 2400);
  }

  useEffect(() => {
    setFeedback(initialFeedback);
    setFeedbackNotice('');
    setFeedbackError('');
  }, [attemptId, initialFeedback]);

  async function copyAnswer() {
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
    const clipboard = typeof navigator === 'undefined' ? undefined : navigator.clipboard;
    if (!clipboard?.writeText) {
      setCopyOutcome('failed');
      copyTimerRef.current = window.setTimeout(() => { setCopyOutcome('idle'); }, 1600);
      return;
    }
    try {
      await clipboard.writeText(text);
      setCopyOutcome('copied');
      copyTimerRef.current = window.setTimeout(() => { setCopyOutcome('idle'); }, 1600);
    } catch {
      setCopyOutcome('failed');
      copyTimerRef.current = window.setTimeout(() => { setCopyOutcome('idle'); }, 1600);
    }
  }

  async function saveFeedback(rating: Exclude<AgentAnswerFeedbackRating, null>) {
    if (!attemptId || savingFeedback) return;
    const previous = feedback;
    const next = previous === rating ? null : rating;
    setFeedback(next);
    setFeedbackNotice('');
    setFeedbackError('');
    setSavingFeedback(true);
    try {
      const result = await saveAnswerFeedback(projectId, sessionId, turnId, attemptId, next);
      if (result.kind === 'ok') {
        setFeedback(result.rating);
        setFeedbackNotice(result.rating ? '反馈已记录' : '反馈已撤销');
        return;
      }
      setFeedback(previous);
      setFeedbackError(
        result.kind === 'not-found'
          ? '这条回答已不存在，请刷新后再试。'
          : result.kind === 'unauthorized'
            ? '登录状态已失效，请重新登录后再试。'
            : result.detail || '反馈没有保存，请重试。',
      );
    } catch (error) {
      setFeedback(previous);
      setFeedbackError(error instanceof Error ? `反馈没有保存：${error.message}` : '反馈没有保存，请重试。');
    } finally {
      setSavingFeedback(false);
    }
  }

  async function regenerateAnswer() {
    if (regenerating) return;
    setRegenerating(true);
    setActionError('');
    try {
      const result = await onRegenerate();
      if (result !== 'ok') {
        setActionError(
          result === 'not-found'
            ? '这条回答已不存在，请刷新后再试。'
            : result === 'unauthorized'
              ? '登录状态已失效，请重新登录后再试。'
              : useAgentStore.getState().detail || '重生成没有完成，请重试。',
        );
      }
    } catch (error) {
      setActionError(error instanceof Error ? `重生成失败：${error.message}` : '重生成没有完成，请重试。');
    } finally {
      setRegenerating(false);
    }
  }

  function addFollowUp(prompt: string) {
    if (!sessionId) return;
    const currentDraft = useAgentStore.getState().drafts[sessionId] ?? '';
    prefillComposer(currentDraft.trim() ? `${currentDraft}\n\n${prompt}` : prompt, {
      targetSessionId: sessionId,
    });
  }

  return (
    <div className="mt-2 flex flex-col gap-2 px-1" data-testid="answer-footer">
      <div className="flex min-h-8 flex-wrap items-center gap-2 border-t border-line-soft pt-2 text-meta text-ink-3">
        <Button
          size="xs"
          variant="quiet"
          className="size-7 px-0"
          aria-label={copyOutcome === 'copied' ? '回答已复制' : '复制回答'}
          title={copyOutcome === 'copied' ? '回答已复制' : '复制回答'}
          onClick={() => void copyAnswer()}
        >
          {copyOutcome === 'copied' ? (
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="m5 12 4 4L19 6" />
            </svg>
          ) : (
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <rect x="8" y="8" width="13" height="13" rx="2" />
              <path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3" />
            </svg>
          )}
        </Button>
        {canRegenerate ? (
          <Button
            size="xs"
            variant="quiet"
            className="size-7 px-0"
            aria-label="重新生成回答"
            title="重新生成回答"
            disabled={regenerating}
            onClick={() => void regenerateAnswer()}
          >
            <svg className={cn(regenerating && 'animate-spin')} width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M20 11a8.1 8.1 0 0 0-15.5-3.5L3 10" />
              <path d="M3 4v6h6" />
              <path d="M4 13a8.1 8.1 0 0 0 15.5 3.5L21 14" />
              <path d="M21 20v-6h-6" />
            </svg>
          </Button>
        ) : canFollowUp && prompt.trim() ? (
          <Button
            size="xs"
            variant="quiet"
            className="h-7 px-2 text-meta text-ink-3 hover:text-ink"
            aria-label="将本轮要求填入输入框重问"
            title="填入输入框以便微调重发"
            onClick={() => {
              if (!sessionId) return;
              prefillComposer(prompt, { targetSessionId: sessionId });
            }}
          >
            填入重问
          </Button>
        ) : null}
        {canFollowUp && attemptId ? (
          <>
            <Button
              size="xs"
              variant="quiet"
              className={cn('size-7 px-0', feedback === 'up' && 'text-accent')}
              aria-label="喜欢这个回答"
              aria-pressed={feedback === 'up'}
              title="喜欢这个回答"
              disabled={savingFeedback}
              onClick={() => void saveFeedback('up')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M7 10v11" />
                <path d="M14 5.5 13 10h5.8a2 2 0 0 1 2 2.3l-1.1 6.8a2 2 0 0 1-2 1.9H7V10l4.3-6a1.8 1.8 0 0 1 2.7 1.5Z" />
                <path d="M4 10H2v11h2" />
              </svg>
            </Button>
            <Button
              size="xs"
              variant="quiet"
              className={cn('size-7 px-0', feedback === 'down' && 'text-accent')}
              aria-label="不喜欢这个回答"
              aria-pressed={feedback === 'down'}
              title="不喜欢这个回答"
              disabled={savingFeedback}
              onClick={() => void saveFeedback('down')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <g transform="rotate(180 12 12)">
                  <path d="M7 10v11" />
                  <path d="M14 5.5 13 10h5.8a2 2 0 0 1 2 2.3l-1.1 6.8a2 2 0 0 1-2 1.9H7V10l4.3-6a1.8 1.8 0 0 1 2.7 1.5Z" />
                  <path d="M4 10H2v11h2" />
                </g>
              </svg>
            </Button>
          </>
        ) : null}
        {canInsertToDoc && text.trim() ? (
          <Button
            size="xs"
            variant="quiet"
            className="h-7 px-2 text-meta text-ink-3 hover:text-ink"
            aria-label="插入到当前文稿"
            title="插入到当前文稿草稿（不会自动保存）"
            onClick={insertIntoActiveDoc}
          >
            插入到文稿
          </Button>
        ) : null}
        {canFollowUp && onOpenAppLink && text.trim() && <BrainstormBridge key={sessionId + turnId + attemptId}
          projectId={projectId} sessionId={sessionId} text={text} onOpenAppLink={onOpenAppLink} />}
        {feedbackNotice ? <span role="status">{feedbackNotice}</span> : null}
        {insertOutcome === 'inserted' ? <span role="status">已插入到当前文稿草稿</span> : null}
        {insertOutcome === 'blocked' ? <span role="status">当前文稿不可写</span> : null}
        {copyOutcome === 'failed' ? <span role="status">复制失败</span> : null}
        {copyOutcome === 'copied' ? <span role="status">已复制</span> : null}

        {sources.length > 0 ? (
          <button
            type="button"
            data-testid="answer-sources"
            className="ml-1 inline-flex min-h-7 items-center gap-2 rounded-full px-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            aria-expanded={sourcesOpen}
            aria-controls={sourceListId}
            aria-label={`${sources.length} 个回答来源`}
            onClick={() => setSourcesOpen((open) => !open)}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
              <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
            </svg>
            <span>{sources.length} 个来源</span>
            <svg className={cn('transition-transform', sourcesOpen && 'rotate-180')} width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="m6 9 6 6 6-6" />
            </svg>
          </button>
        ) : null}
      </div>

      {canFollowUp && prompt.includes('最小资料清单') && text.trim() && <MaterialChecklist
        key={JSON.stringify([projectId, sessionId, turnId, attemptId])} projectId={projectId} sessionId={sessionId} prompt={prompt} text={text} />}
      {feedbackError || actionError ? (
        <InlineNotice tone="error" role="alert" compact>
          {feedbackError || actionError}
        </InlineNotice>
      ) : null}

      {sources.length > 0 ? (
        <ul
          id={sourceListId}
          hidden={!sourcesOpen}
          className="flex flex-col border-t border-line pt-1"
          aria-label="回答来源"
        >
          {sources.map((source, index) => (
            <li key={`${source.href ?? source.label}:${index}`}>
              {source.href ? (
                <a
                  href={source.href}
                  target="_blank"
                  rel="noreferrer"
                  className="flex min-h-8 items-center gap-2 rounded-control px-2 text-ui text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <span className="min-w-0 truncate">{source.label}</span>
                  {source.detail ? <span className="ml-auto shrink-0 text-meta text-ink-3">{source.detail}</span> : null}
                </a>
              ) : (
                <span className="flex min-h-8 items-center gap-2 rounded-control px-2 text-ui text-ink-2">
                  <span className="min-w-0 truncate">{source.label}</span>
                  {source.detail ? <span className="ml-auto shrink-0 text-meta text-ink-3">{source.detail}</span> : null}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : null}

      {canFollowUp && followUps.length > 0 ? (
        <div className="flex flex-col gap-1 pt-1" aria-label="继续追问">
          <span className="px-1 text-meta font-medium text-ink-3">继续追问</span>
          {followUps.map((followUp) => (
            <button
              key={followUp.label}
              type="button"
              className="group/followup flex min-h-9 items-center gap-2 rounded-control border border-line-soft bg-inset/60 px-3 py-2 text-left text-ui text-ink transition-colors hover:border-line hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              onClick={() => addFollowUp(followUp.prompt)}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0 text-ink-3">
                <path d="m9 14-5 5 5 5" />
                <path d="M20 4v7a6 6 0 0 1-6 6H4" />
              </svg>
              <span className="min-w-0 flex-1">{followUp.label}</span>
              <span aria-hidden="true" className="shrink-0 text-ink-3 transition-transform duration-150 group-hover/followup:translate-x-0.5 group-hover/followup:text-ink">
                →
              </span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
