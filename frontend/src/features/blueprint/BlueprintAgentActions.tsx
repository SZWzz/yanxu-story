import { useState } from 'react';
import { Button } from '../../components/ui/Button';
import { ExploreWriting } from './ExploreWriting';
import { isBookScope, type BlueprintContent } from './types';

/**
 * 蓝图的 AI 协作入口（以助手为中心，作者保有最终发送权）。
 *
 * 所有动作都只做一件事：把**自然语言的、可编辑的**请求填入主对话输入区。发送权在作者手里 ——
 * 这里不调用任何发送接口，也不指定工具、Provider 或来源，更不直接修改正典或蓝图。
 *
 * 已有输入必须保留：作者正在写的别的请求不会被预填吃掉（追加，不替换）。
 */

const BOOK_BLUEPRINT_REQUEST =
  '请阅读当前全书蓝图，并拟定一份完整的全书蓝图提案供我审阅。提案只会作为待选版本保存，不要直接采用。';

const CHAPTER_BLUEPRINT_REQUEST_BASE =
  '请阅读当前章节蓝图，并拟定一份完整的章节蓝图提案供我审阅。提案只会作为待选版本保存，不要直接采用。';

export function blueprintRequestFor(scopeKey: string, chapterTitle?: string): string {
  if (isBookScope(scopeKey)) return BOOK_BLUEPRINT_REQUEST;
  const clean = (chapterTitle ?? '').trim();
  if (!clean) return CHAPTER_BLUEPRINT_REQUEST_BASE;
  return `请阅读当前章节蓝图（《${clean}》），并拟定一份完整的章节蓝图提案供我审阅。提案只会作为待选版本保存，不要直接采用。`;
}

/** 追加语义：已有文字原样保留，中间空一行。 */
export function mergeBlueprintRequest(currentDraft: string, request: string): string {
  const existing = (currentDraft ?? '').trimEnd();
  return existing ? `${existing}\n\n${request}` : request;
}

export function writingExcerpt(material: BlueprintContent) {
  const lines = material.kind === 'book'
    ? [material.premise, material.synopsis, material.themes, material.structure]
    : [material.direction, material.purpose, ...material.goals.map(goal => goal.text),
      ...material.outline.map(beat => beat.text),
      ...(material.scene_beats ?? []).map(scene => [scene.title, scene.action, scene.outcome,
        scene.emotion, scene.subtext].filter(Boolean).join(' '))];
  return lines.filter(Boolean).join('\n');
}

export function withMaterial(request: string, excerpt?: string) {
  return excerpt?.trim() ? request + '\n\n以下是我选的素材，保留原意。\n「' + excerpt.trim() + '」' : request;
}

export function OutlineProposalAction({ currentDraft = '', excerpt, onPrefill, disabled, chapterTitle }: {
  currentDraft?: string;
  excerpt?: string;
  onPrefill: (text: string) => void;
  disabled?: boolean;
  chapterTitle?: string;
}) {
  const book = chapterTitle === undefined;
  const title = chapterTitle?.trim() ? '（《' + chapterTitle.trim() + '》）' : '';
  const instruction = book
    ? '请阅读当前全书蓝图，只拟定全书大纲，作为全书蓝图提案暂存供我审阅。只更新整体结构，保留其他内容和原句，不要直接采用。'
    : '请阅读当前章节蓝图' + title + '，只拟定本章大纲，作为章节蓝图提案暂存供我审阅。只更新本章大纲，保留其他内容和原句，不要直接采用。';
  const prompt = mergeBlueprintRequest(currentDraft, withMaterial(instruction, excerpt));
  return (
    <>
      <Button size="sm" variant="quiet" disabled={disabled || prompt.length > 20_000}
        title="把请求填入对话，确认发送后生成待审提案" onClick={() => onPrefill(prompt)}>
        {book ? '拟定全书大纲' : '拟定本章大纲'}
      </Button>
      {prompt.length > 20_000 && <span role="status" className="text-meta text-orange">内容较长，可在对话中指定已采用的蓝图。</span>}
    </>
  );
}

export function BlueprintAgentActions({
  scopeKey,
  sessionId,
  allowHomeDraft,
  currentDraft,
  chapterTitle,
  chapterBeatsPrompt,
  onPlanChapter,
  onCompare,
  selected,
  excerpt,
  onExplore,
  onPrefill,
}: {
  scopeKey: string;
  allowHomeDraft?: boolean;
  sessionId: string | null;
  currentDraft: string;
  /** 当前章节标题，用于让预填请求自然指代本章。 */
  chapterTitle?: string;
  chapterBeatsPrompt?: string;
  excerpt?: string;
  onExplore?: (text: string) => void;
  onCompare?: (excerpt: string) => void;
  selected?: boolean;
  onPlanChapter?: (text: string) => void;
  /** 写入 Composer 草稿；调用方负责真正保存草稿，**不发送**。 */
  onPrefill: (text: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const book = isBookScope(scopeKey);
  const ready = Boolean(sessionId || allowHomeDraft);
  const request = blueprintRequestFor(scopeKey, chapterTitle);
  const proposed = mergeBlueprintRequest(currentDraft, withMaterial(request, excerpt));

  return (
    <section
      aria-label="蓝图 AI 动作"
      className="mt-2 border-t border-line-soft pt-3 pb-4"
      data-testid="blueprint-agent-actions"
    >
      {selected && onExplore && ready && <ExploreWriting text={excerpt ?? ''} title={chapterTitle} onCompare={onCompare} onExplore={onExplore} currentDraft={currentDraft} />}
      <Button size="sm" variant="quiet" className="text-accent-ink" aria-expanded={open} onClick={() => setOpen(!open)}>帮我构思</Button>
      {open && <>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h3 className="sr-only">交给助手</h3>
          <span className="text-meta text-ink-3">
            {ready ? (selected ? '只带选段' : excerpt?.trim() ? '带入当前构思' : book ? '全书' : '本章') + ' · 填入对话，由你确认后发送' : '先选择一个对话'}
          </span>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {ready && onExplore && <Button size="sm" variant="quiet" disabled={proposed.length > 20000}
            onClick={() => onExplore(mergeBlueprintRequest(currentDraft, withMaterial(
              '只讨论这个故事的方向，先和我一起想想。一次只问一个会改变方向的问题，不保存提案、资料或正文。', excerpt,
            )))}>一起想想</Button>}
          {ready && (
            <OutlineProposalAction currentDraft={currentDraft} excerpt={excerpt} chapterTitle={book ? undefined : chapterTitle ?? ''} onPrefill={onPrefill} />
          )}
          {!book && chapterBeatsPrompt && sessionId ? (
            <Button
              size="sm"
              variant="quiet"
              disabled={!sessionId}
              onClick={() => (onPlanChapter ?? onPrefill)(mergeBlueprintRequest(currentDraft, chapterBeatsPrompt))}
            >
              编排整章剧情
            </Button>
          ) : null}
          <Button
            size="sm"
            variant="secondary"
            disabled={!ready || proposed.length > 20_000}
            onClick={() => onPrefill(proposed)}
          >
            {book ? '拟定全书蓝图提案' : '拟定章节蓝图提案'}
          </Button>
        </div>
      </div>
      {!selected && onExplore && ready ? (
        <ExploreWriting onCompare={onCompare} text={excerpt ?? ''} title={chapterTitle} onExplore={onExplore} currentDraft={currentDraft} />
      ) : null}
      <p className="sr-only" data-testid="blueprint-request-text">
        {request}
      </p>
      </>}
    </section>
  );
}
