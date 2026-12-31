import { useCallback, useEffect, useRef, useState } from 'react';
import { NavArrowDown } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { useAgentStore } from '../../state/agent';
import { useChapterActions } from '../chapters/ChapterActions';
import { materialsRequest } from './materialReview';
import {
  CREATION_TRIAL_PROMPT, readCreationGuide, readGuideOperation, updateCreationGuide,
  type CreationGuide, type GuideAction, type GuideActionRequest, type GuideBlueprintTarget,
} from './service';

const PHASE_LABEL: Record<CreationGuide['phase'], string> = {
  exploring: '梳理全书蓝图', blueprint_review: '审阅蓝图草案', materials_discussion: '整理最小故事资料',
  chapter_planning: '规划首章蓝图', ready_to_write: '开篇准备就绪', existing_work: '从已有内容继续',
};
export function CreationGuidance({ projectId, sessionId, refreshKey = '', currentChapterId, onRequestDraft, onOpenBlueprint, onOpenMaterials, onOpenDocuments }: {
  projectId: string; sessionId: string | null; refreshKey?: string;
  currentChapterId?: string | null; onRequestDraft?: (chapterId: string) => void;
  onOpenBlueprint?: (target: GuideBlueprintTarget) => void;
  onOpenMaterials?: () => void; onOpenDocuments?: () => void;
}) {
  const key = projectId + ':' + (sessionId ?? '');
  const actions = useChapterActions();
  const liveKey = useRef(key); liveKey.current = key;
  const [state, setState] = useState<{ key: string; value: CreationGuide | null; failed: boolean; participating: boolean } | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<GuideActionRequest | null>(null);
  const epoch = useRef(0);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    if (!sessionId) return;
    const expected = key;
    const request = ++epoch.current;
    try {
      const result = await readCreationGuide(projectId, sessionId, signal);
      if (liveKey.current !== expected || request !== epoch.current) return;
      setState(previous => ({ key: expected, value: result.kind === 'ok' ? result.value : null, failed: result.kind === 'failed',
        participating: result.kind === 'ok' ? result.value.control?.status === 'active' : previous?.key === expected && previous.participating === true,
      }));
    } catch { /* Abort belongs to the project/session that was left. */ }
  }, [key, projectId, sessionId]);
  useEffect(() => {
    setMessage(''); setPending(null); setBusy(false);
    const controller = new AbortController();
    void refresh(controller.signal);
    const focused = () => { if (document.visibilityState !== 'hidden') void refresh(controller.signal); };
    window.addEventListener('focus', focused);
    document.addEventListener('visibilitychange', focused);
    return () => { controller.abort(); epoch.current += 1; window.removeEventListener('focus', focused); document.removeEventListener('visibilitychange', focused); };
  }, [refresh]);
  useEffect(() => { if (refreshKey) void refresh(); }, [refresh, refreshKey]);

  const value = state?.key === key ? state.value : null;
  const prefill = (text: string) => useAgentStore.getState().prefillComposer(text, true);
  const runAction = async (action: GuideAction, after?: () => void, extra: Partial<GuideActionRequest> = {}) => {
    if (!sessionId || !value?.control || busy || pending) return;
    const expected = key;
    const body: GuideActionRequest = {
      ...extra, session_id: sessionId, action, expected_version: value.control.version,
      operation_id: crypto.randomUUID(),
    };
    setBusy(true); setMessage('');
    const result = await updateCreationGuide(projectId, body);
    if (liveKey.current !== expected) return;
    setBusy(false);
    if (result.kind === 'unknown') { setPending(body); setMessage('暂时无法确认引导操作，请先核对。'); return; }
    if (result.kind !== 'ok') {
      setMessage(result.kind === 'conflict' ? '引导或蓝图已有变化，已重新核对，请再选择下一步。' : '引导操作未完成，可以继续自由聊天。');
      await refresh(); return;
    }
    await refresh();
    if (liveKey.current === expected) after?.();
  };
  const verify = async () => {
    if (!pending || !sessionId || busy) return;
    const expected = key;
    setBusy(true);
    const result = await readGuideOperation(projectId, sessionId, pending.operation_id);
    if (liveKey.current !== expected) return;
    setBusy(false);
    if (result.kind !== 'ok') { setMessage('仍无法确认引导操作，可以继续自由聊天。'); return; }
    if (!result.applied) { setMessage('未查到原引导操作，可重试同一操作。'); return; }
    setPending(null); setMessage('引导状态已核对。'); await refresh();
  };
  const operationFeedback = <>
    {message ? <p role="status" className="text-meta text-ink-2">{message}</p> : null}
    {pending ? <div className="flex flex-wrap gap-1">
      <Button size="sm" variant="quiet" disabled={busy} onClick={() => { void verify(); }}>核对引导操作</Button>
      {message.includes('未查到') ? <Button size="sm" variant="quiet" disabled={busy} onClick={async () => {
        const expected = key; setBusy(true);
        const result = await updateCreationGuide(projectId, pending);
        if (liveKey.current !== expected) return;
        setBusy(false);
        if (result.kind === 'ok') { setPending(null); setMessage('原操作已确认。'); await refresh(); }
        else setMessage('原操作仍未确认，请继续核对。');
      }}>重试原引导操作</Button> : null}
    </div> : null}
  </>;
  if (!sessionId) return null;
  if (state?.key === key && state.failed) return !pending && !state.participating ? null : <section aria-label="作品起步状态" className="flex flex-wrap items-center gap-2 text-meta text-ink-2">
    <span>暂时无法确认作品已有内容，可以继续聊。</span>
    <Button size="xs" variant="quiet" onClick={() => { void refresh(); }}>重新核对起步状态</Button>
    {operationFeedback}
  </section>;
  if (!value?.control || value.control.status !== 'active') return pending ? <section aria-label="引导操作核对">{operationFeedback}</section> : null;
  const disabled = busy || pending !== null;
  const discussMaterials = () => {
    if (!value.blueprint.adopted_revision_id) return;
    const text = materialsRequest(value.blueprint.adopted_revision_id);
    if (actions?.projectId === projectId && actions.sessionId === sessionId && actions.openBookTask) {
      actions.openBookTask({ title: '整理开篇资料', text, readOnly: true });
    } else prefill(text);
  };
  return <section aria-label="新作品起步" className="min-w-0 text-ui">
    <details data-testid="creation-guide-details" className="group min-w-0">
      <summary data-testid="creation-guide-toggle" className="flex min-h-8 pointer-coarse:min-h-11 cursor-pointer list-none items-center gap-2 rounded-control text-meta text-ink-2 hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
        <span>创作起步</span>
        <span className="min-w-0 truncate">· {PHASE_LABEL[value.phase]}</span>
        <NavArrowDown aria-hidden className="size-4 shrink-0 transition-transform group-open:rotate-180 motion-reduce:transition-none" />
      </summary>
      <div className="flex min-w-0 flex-col gap-2 pb-2 pt-1">
        <Button className="self-start" size="xs" variant="quiet" disabled={disabled} onClick={() => { void runAction('pause'); }}>暂停起步引导</Button>
      {value.blueprint.source_changed ? <p className="text-meta text-orange">全书蓝图已有新版本，先核对旧资料建议；已保存资料保持原样。</p> : null}
      <div className="flex flex-wrap gap-1">
        {value.control.target_chapter_id && !value.chapter ? <p className="text-meta text-orange">原目标章节不可见或已归档，请重新选择。</p> : null}
        {currentChapterId && currentChapterId !== value.chapter?.id ? <Button size="sm" variant="quiet" disabled={disabled} onClick={() => { void runAction('select_chapter', undefined, { chapter_id: currentChapterId }); }}>选用当前目标章</Button> : null}
        {value.phase === 'exploring' ? <>
          {onOpenBlueprint ? <Button size="sm" variant="quiet" onClick={() => onOpenBlueprint({ scopeKey: 'book' })}>写全书大纲</Button> : null}
          <Button size="sm" variant="quiet" disabled={disabled} onClick={() => prefill('沿用我们已聊清的方向，整理一份简短全书蓝图草案，复用我已回答的信息；只讨论，暂不保存或建资料。')}>梳理蓝图</Button>
          <Button size="sm" variant="quiet" disabled={disabled} onClick={() => prefill('请将本对话当前讨论的全书蓝图草案保存为可审阅的蓝图提案，先核对当前版本。不要采用，也不要创建资料或正文。')}>保存为蓝图草案</Button>
          <Button size="xs" variant="quiet" disabled={disabled} onClick={() => { void runAction('skip_blueprint', () => prefill(CREATION_TRIAL_PROMPT)); }}>先试写</Button>
        </> : null}
        {value.phase === 'blueprint_review' || value.phase === 'existing_work' ? <Button size="sm" variant="quiet" disabled={!onOpenBlueprint} onClick={() => onOpenBlueprint?.({ scopeKey: 'book', ...(value.blueprint.draft_id ? { draftId: value.blueprint.draft_id } : {}) })}>{value.blueprint.draft_id ? '查看蓝图草案' : '查看全书大纲'}</Button> : null}
        {value.phase === 'materials_discussion' ? <>
          {value.blueprint.source_changed ? <Button size="sm" variant="quiet" onClick={() => onOpenBlueprint?.({ scopeKey: 'book' })}>核对蓝图版本</Button> : null}
          <Button size="sm" variant="quiet" disabled={disabled || !value.blueprint.adopted_revision_id} onClick={() => { void runAction('use_current_blueprint', discussMaterials, { book_revision_id: value.blueprint.adopted_revision_id ?? undefined }); }}>整理资料清单</Button>
          {onOpenMaterials ? <Button size="sm" variant="quiet" onClick={onOpenMaterials}>查看已有资料</Button> : null}
          <Button size="xs" variant="quiet" disabled={disabled} onClick={() => { void runAction('skip_materials', undefined, { book_revision_id: value.blueprint.adopted_revision_id ?? undefined }); }}>暂不建档，先规划首章</Button>
        </> : null}
        {value.phase === 'chapter_planning' && value.chapter ? <Button size="sm" variant="quiet" disabled={!onOpenBlueprint} onClick={() => onOpenBlueprint?.({
          scopeKey: 'chapter:' + value.chapter!.id, ...(value.chapter?.draft_id ? { draftId: value.chapter.draft_id } : {}),
        })}>{value.chapter.draft_id ? '查看首章蓝图草案' : '查看本章蓝图'}</Button> : null}
        {value.phase === 'chapter_planning' ? <Button size="sm" variant="quiet" disabled={disabled} onClick={() => prefill(value.chapter
          ? '请为目标章节 ' + value.chapter.id + ' 规划蓝图，依据当前采用的全书蓝图和已有资料；先形成可审阅方案，不起草或保存正文。'
          : '请先查看本作品章节目录，让我选定要规划的章节；如果尚无章节，先和我确定首章标题与目标，再由我明确新建。只规划蓝图，暂不起草正文。')}>规划首章蓝图</Button> : null}
        {value.phase === 'ready_to_write' ? <>
          <Button size="sm" variant="quiet" disabled={disabled} onClick={() => value.chapter && onRequestDraft ? onRequestDraft(value.chapter.id) : prefill(value.chapter
            ? '根据目标章节 ' + value.chapter.id + ' 已采用的蓝图和相关资料起草正文，交付可审阅草稿，不直接保存正文。'
            : CREATION_TRIAL_PROMPT)}>起草正文草稿</Button>
          {onOpenDocuments ? <Button size="sm" variant="quiet" onClick={onOpenDocuments}>先自己写</Button> : null}
          <Button size="xs" variant="quiet" disabled={disabled} onClick={() => { void runAction('dismiss'); }}>结束起步提示</Button>
        </> : null}
      </div>
      </div>
    </details>
    {operationFeedback}
  </section>;
}
