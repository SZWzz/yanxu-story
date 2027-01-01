import { useCallback, useEffect, useRef, useState } from 'react';
import { Compass, LightBulb } from 'iconoir-react';
import { ComposerHint, HintAction, HintSummary } from '../agent/composer/ComposerHint';
import { fetchEntities } from '../../services/story';
import { isActiveCharacter, useCharacterRefresh, VoiceCharacterPicker } from '../blueprint/VoiceCharacters';
import { useAgentStore } from '../../state/agent';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { usePlotNavigation } from '../plotNavigation';
import { useChapterActions } from '../chapters/ChapterActions';
import { materialsRequest } from './materialReview';
import {
  CREATION_STEPS, CREATION_TRIAL_PROMPT, readCreationGuide, readGuideOperation, updateCreationGuide,
  type CreationGuide, type GuideAction, type GuideActionRequest, type GuideBlueprintTarget,
} from './service';

const PHASE_LABEL: Record<CreationGuide['phase'], string> = {
  exploring: '梳理全书蓝图', blueprint_review: '审阅蓝图草案', materials_discussion: '整理最小故事资料',
  chapter_planning: '规划首章蓝图', ready_to_write: '开篇准备就绪', existing_work: '从已有内容继续',
};
const DISCUSSION_PREFILLS: Partial<Record<keyof typeof CREATION_STEPS, string>> = {
  trial_excerpt: CREATION_TRIAL_PROMPT,
  choose_range: '请先核对目录中的章节顺序，和我讨论起止范围。只讨论，不建立连写队列或起草正文。',
  choose_chapter: '请先列出可选的目标章节，和我核对本章蓝图及写作目标。只讨论，暂不起草。',
  choose_plot: '请先核对目前待审的剧情图，和我讨论想改的节点。只讨论，不改图、不起草。',
};
interface GuideProps {
  replyTurnId?: string;
  projectId: string; sessionId: string | null; refreshKey?: string;
  currentChapterId?: string | null; onRequestDraft?: (chapterId: string, chapterTitle?: string) => void;
  onRequestReview?: (chapterId: string, chapterTitle?: string) => void;
  onOpenBlueprint?: (target: GuideBlueprintTarget) => void;
  onOpenMaterials?: () => void; onOpenDocuments?: () => void;
}

type ChapterAction = { label: string; run?: () => void; note?: string };
function chapterAction(chapter: CreationGuide['chapter'], props: GuideProps, actions: ReturnType<typeof useChapterActions>): ChapterAction | null {
  if (!chapter?.progress) return null;
  const { id, progress } = chapter;
  const { step, plot, body } = progress;
  const label = CREATION_STEPS[step];
  if (step === 'plan_chapter' || step === 'review_chapter') {
    const draftId = progress.pending_blueprint === 'editing' ? null : chapter.draft_id;
    return { label: step === 'plan_chapter' ? '查看本章蓝图' : label,
      run: props.onOpenBlueprint && (() => props.onOpenBlueprint?.({ scopeKey: 'chapter:' + id, ...(draftId ? { draftId } : {}) })) };
  }
  if (body.state === 'unavailable' && step === 'plan_plot') {
    return { label: '核对正文状态', note: '暂时无法读取本章正文，请先核对文稿。' };
  }
  if (step === 'plan_plot') {
    return { label, run: props.onRequestDraft && (() => props.onRequestDraft?.(id, chapter.title)), note: '先编排场景和因果，等你确认剧情图后再起草。' };
  }
  if (step === 'review_consistency' && plot?.status !== 'draft_ready' && body.state === 'present') {
    return { label, run: props.onRequestReview && (() => props.onRequestReview?.(id, chapter.title)), note: '核对已保存正文，只生成审校报告。' };
  }
  if (plot?.status === 'other_session') {
    return { label: '返回原对话核对剧情', note: '请回到原对话查看和确认这份剧情图。' };
  }
  if (!plot || !('graph_id' in plot)) {
    return { label: '核对剧情图状态', note: '暂时无法核对剧情图，请稍后重试。' };
  }
  const run = actions?.projectId === props.projectId && actions.sessionId === props.sessionId
    ? () => actions.open({ kind: 'plot', chapterId: id, graphId: plot.graph_id }) : undefined;
  if (step === 'review_consistency') {
    return progress.draft?.state === 'staged'
      ? { label: '审阅正文草稿', run, note: '在剧情图中点「查看草稿」审阅，草稿尚未写入正文。' }
      : { label: '核对草稿状态', run, note: '暂时无法核对草稿，请查看剧情图中的最新状态。' };
  }
  return { label, run };
}

function VoiceCardShortcut({ projectId, disabled, open }: { projectId: string; disabled: boolean; open: (id: string) => void }) {
  const [choosing, setChoosing] = useState(false);
  const version = useCharacterRefresh(projectId);
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<'checking' | 'ready' | 'empty' | 'failed'>('checking');
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setStatus('checking');
    void fetchEntities(projectId, { kind: 'character', status: 'active', limit: 1 }, signal).then(result => {
      if (signal.aborted) return;
      if (result.kind !== 'ok') setStatus('failed');
      else if (!result.entities.length && !result.hasMore) setStatus('empty');
      else setStatus(result.entities.some(row => isActiveCharacter(projectId, row)) ? 'ready' : 'failed');
    }).catch(() => { if (!signal.aborted) setStatus('failed'); });
    return () => controller.abort();
  }, [projectId, version, attempt]);
  if (status === 'failed') return <HintAction disabled={disabled}
    onClick={() => setAttempt(n => n + 1)}>重新核对角色</HintAction>;
  return status === 'ready' ? <>
    <HintAction disabled={disabled} aria-expanded={choosing}
      onClick={() => setChoosing(!choosing)}>为角色拟声音卡</HintAction>
    {choosing && <VoiceCharacterPicker projectId={projectId} disabled={disabled} open={open} />}
  </> : null;
}

export function CreationGuidance(props: GuideProps) {
  const { projectId, sessionId, refreshKey = '', replyTurnId, currentChapterId, onRequestDraft, onOpenBlueprint, onOpenMaterials, onOpenDocuments } = props;
  const key = projectId + ':' + (sessionId ?? '');
  const actions = useChapterActions();
  const liveKey = useRef(key); liveKey.current = key;
  const liveReply = useRef(replyTurnId); liveReply.current = replyTurnId;
  const liveChapter = useRef(currentChapterId); liveChapter.current = currentChapterId;
  const plotVersion = usePlotNavigation(s => s.refresh);
  const [chapterVersion] = useChapterWorkflowChanges(projectId, 'plot');
  const [state, setState] = useState<{ key: string; value: CreationGuide | null; failed: boolean; participating: boolean } | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);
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
    liveKey.current = key;
    setMessage(''); setPending(null); setBusy(false);
    const controller = new AbortController();
    const focused = () => { if (document.visibilityState !== 'hidden') void refresh(controller.signal); };
    window.addEventListener('focus', focused);
    document.addEventListener('visibilitychange', focused);
    return () => {
      liveKey.current = '';
      controller.abort(); epoch.current += 1;
      window.removeEventListener('focus', focused); document.removeEventListener('visibilitychange', focused);
    };
  }, [key, refresh]);
  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh, refreshKey, replyTurnId, chapterVersion, plotVersion]);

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
    if (liveKey.current === expected && (!body.suggestion_turn_id || liveReply.current === body.suggestion_turn_id)) after?.();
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
  const operationFeedback = (pending || message) && (
    <ComposerHint role="status" tone={pending ? 'warning' : 'neutral'} wrapActions actions={pending && <>
        <HintAction disabled={busy} onClick={() => { void verify(); }}>核对引导操作</HintAction>
        {message.includes('未查到') ? <HintAction disabled={busy} onClick={async () => {
          const expected = key; setBusy(true);
          const result = await updateCreationGuide(projectId, pending);
          if (liveKey.current !== expected) return;
          setBusy(false);
          if (result.kind === 'ok') { setPending(null); setMessage('原操作已确认。'); await refresh(); }
          else setMessage('原操作仍未确认，请继续核对。');
        }}>重试原引导操作</HintAction> : null}
    </>}>
      {message}
    </ComposerHint>
  );
  if (!sessionId) return null;
  if (state?.key === key && state.failed) return !pending && !state.participating ? null : <section aria-label="作品起步状态">
    <ComposerHint tone="warning" wrapActions actions={
      <HintAction onClick={() => { void refresh(); }}>重新核对起步状态</HintAction>
    }>暂时无法确认作品已有内容，可以继续聊。</ComposerHint>
    {operationFeedback}
  </section>;
  const offer = value?.suggestion;
  const chapter = value?.chapter;
  const progress = chapter?.progress;
  const next = chapterAction(chapter ?? null, props, actions);
  const recheck = async (run: () => void) => {
    if (!value || busy || pending) return;
    const request = epoch.current;
    setBusy(true); setMessage('');
    const latest = await readCreationGuide(projectId, sessionId);
    if (liveKey.current !== key) return;
    setBusy(false);
    if (liveReply.current !== replyTurnId || liveChapter.current !== currentChapterId) return;
    if (latest.kind !== 'ok' || request !== epoch.current || latest.value.instance !== value.instance
      || latest.value.book_settings_available !== value.book_settings_available
      || latest.value.fingerprint !== value.fingerprint || latest.value.control?.status !== value.control?.status
      || latest.value.control?.version !== value.control?.version || latest.value.chapter?.id !== chapter?.id
      || latest.value.chapter?.progress?.fingerprint !== progress?.fingerprint || latest.value.chapter?.progress?.step !== progress?.step
      || (offer && (latest.value.suggestion?.turn_id !== offer.turn_id || latest.value.suggestion?.step !== offer.step))) {
      setMessage('建议已过期，请核对最新进度。'); await refresh(); return;
    }
    run();
  };
  if (value?.control?.status === 'idle' && offer && replyTurnId === offer.turn_id) {
    const evidence = { instance: value.instance, expected_fingerprint: value.fingerprint, suggestion_turn_id: offer.turn_id };
    const offeredChapter = offer.step === progress?.step ? next : null;
    const choose = async () => {
      if (offeredChapter) {
        if (offeredChapter.run) await recheck(offeredChapter.run);
        return;
      }
      const prompt = DISCUSSION_PREFILLS[offer.step];
      if (offer.step === 'review_book' || prompt) {
        await recheck(() => {
          if (prompt) prefill(prompt);
          else onOpenBlueprint?.({ scopeKey: 'book', ...(value.blueprint.draft_id ? { draftId: value.blueprint.draft_id } : {}) });
        });
        return;
      }
      await runAction('start', () => {
        if (offer.step === 'discuss_book') prefill('请沿用我们已聊清的方向，梳理全书蓝图。先给简短骨架，标明已定与待定，只讨论，暂不保存或建档。');
        if (offer.step === 'discuss_materials' && value.blueprint.adopted_revision_id) prefill(materialsRequest(value.blueprint.adopted_revision_id));
        if (offer.step === 'plan_chapter') prefill('请先和我核对首章目标，讨论本章蓝图，不建章、不写正文。');
        if (offer.step === 'review_plot') prefill('请核对当前目标章节和待审剧情图，告诉我下一步需要确认什么。只讨论，不起草正文。');
      }, evidence);
    };
    return <section aria-label="本轮创作建议">
      <ComposerHint icon={LightBulb} actions={
        <HintAction disabled={busy || !!pending}
          onClick={() => { void runAction('dismiss', undefined, evidence); }}>暂不引导</HintAction>
      }>
        <div className="flex flex-wrap items-center gap-x-2">
          <span>建议下一步</span>
          {offeredChapter && !offeredChapter.run ? <span>{offeredChapter.note || offeredChapter.label}</span>
            : <HintAction className="px-0 text-accent-ink" disabled={busy || !!pending || (offer.step === 'review_book' && !onOpenBlueprint)}
              onClick={() => { void choose(); }}>{offeredChapter?.label ?? (offer.step === 'review_book' && value.blueprint.draft_id ? '查看蓝图草案' : CREATION_STEPS[offer.step])}</HintAction>}
        </div>
      </ComposerHint>
      {operationFeedback}
    </section>;
  }
  if (!value?.control || value.control.status !== 'active') return pending || message ? <section aria-label="引导操作核对">{operationFeedback}</section> : null;
  const disabled = busy || pending !== null;
  const activeChapter = !value.blueprint.source_changed && (progress?.step === 'review_consistency'
    || ['chapter_planning', 'ready_to_write', 'existing_work'].includes(value.phase)) ? next : null;
  const planChapter = () => prefill(chapter
    ? '请为目标章节 ' + chapter.id + ' 规划蓝图，依据当前采用的全书蓝图和已有资料；先形成可审阅方案，不起草或保存正文。'
    : '请先查看本作品章节目录，让我选定要规划的章节；如果尚无章节，先和我确定首章标题与目标，再由我明确新建。只规划蓝图，暂不起草正文。');
  const discussMaterials = () => {
    if (!value.blueprint.adopted_revision_id) return;
    const text = materialsRequest(value.blueprint.adopted_revision_id);
    if (actions?.projectId === projectId && actions.sessionId === sessionId && actions.openBookTask) {
      actions.openBookTask({ title: '整理开篇资料', text, readOnly: true });
    } else prefill(text);
  };
  return <section aria-label="新作品起步">
    <ComposerHint icon={Compass}>
      <details key={key} data-testid="creation-guide-details" className="group min-w-0"
        onToggle={event => setExpanded(event.currentTarget.open)}>
        <HintSummary data-testid="creation-guide-toggle">
          <span className="shrink-0 font-medium text-ink">创作起步</span>
          <span className="min-w-0 truncate">{activeChapter ? [chapter?.title, activeChapter.label].filter(Boolean).join(' · ') : PHASE_LABEL[value.phase]}</span>
        </HintSummary>
        <div className="flex flex-wrap items-center gap-1 pb-1">
          {value.blueprint.source_changed ? <p className="text-meta text-orange">全书蓝图已有新版本，先核对旧资料建议；已保存资料保持原样。</p> : null}
          {value.control.target_chapter_id && !value.chapter ? <p className="text-meta text-orange">原目标章节不可见或已归档，请重新选择。</p> : null}
          {currentChapterId && currentChapterId !== value.chapter?.id ? <HintAction disabled={disabled} onClick={() => { void runAction('select_chapter', undefined, { chapter_id: currentChapterId }); }}>选用当前目标章</HintAction> : null}
          {activeChapter?.note ? <p className="w-full text-meta text-ink-2">{activeChapter.note}</p> : null}
          {activeChapter?.run ? <HintAction disabled={disabled}
            onClick={() => { if (activeChapter.run) void recheck(activeChapter.run); }}>{activeChapter.label}</HintAction> : null}
          {value.phase === 'exploring' ? <>
            {onOpenBlueprint ? <HintAction onClick={() => onOpenBlueprint({ scopeKey: 'book' })}>写全书大纲</HintAction> : null}
            <HintAction disabled={disabled} onClick={() => prefill('沿用我们已聊清的方向，整理一份简短全书蓝图草案，复用我已回答的信息；只讨论，暂不保存或建资料。')}>梳理蓝图</HintAction>
            <HintAction disabled={disabled} onClick={() => prefill('请将本对话当前讨论的全书蓝图草案保存为可审阅的蓝图提案，先核对当前版本。不要采用，也不要创建资料或正文。')}>保存为蓝图草案</HintAction>
            <HintAction disabled={disabled} onClick={() => { void runAction('skip_blueprint', () => prefill(CREATION_TRIAL_PROMPT)); }}>先试写</HintAction>
          </> : null}
          {value.phase === 'blueprint_review' || value.phase === 'existing_work' ? <HintAction disabled={!onOpenBlueprint} onClick={() => onOpenBlueprint?.({ scopeKey: 'book', ...(value.blueprint.draft_id ? { draftId: value.blueprint.draft_id } : {}) })}>{value.blueprint.draft_id ? '查看蓝图草案' : '查看全书大纲'}</HintAction> : null}
          {value.phase === 'materials_discussion' ? <>
            {value.blueprint.source_changed ? <HintAction onClick={() => onOpenBlueprint?.({ scopeKey: 'book' })}>核对蓝图版本</HintAction> : null}
            {value.blueprint.source_changed && value.facts.materials && value.blueprint.adopted_revision_id &&
              <HintAction disabled={disabled} onClick={() => {
                void runAction('use_current_blueprint', undefined, { book_revision_id: value.blueprint.adopted_revision_id ?? undefined });
              }}>已核对，沿用已有资料</HintAction>}
            <HintAction disabled={disabled || !value.blueprint.adopted_revision_id} onClick={() => { void runAction('use_current_blueprint', discussMaterials, { book_revision_id: value.blueprint.adopted_revision_id ?? undefined }); }}>整理资料清单</HintAction>
            {onOpenMaterials ? <HintAction onClick={onOpenMaterials}>查看已有资料</HintAction> : null}
            <HintAction disabled={disabled} onClick={() => { void runAction('skip_materials', undefined, { book_revision_id: value.blueprint.adopted_revision_id ?? undefined }); }}>暂不建档，先规划首章</HintAction>
          </> : null}
          {!activeChapter && value.phase === 'chapter_planning' && value.chapter ? <HintAction disabled={!onOpenBlueprint} onClick={() => onOpenBlueprint?.({
            scopeKey: 'chapter:' + value.chapter!.id, ...(value.chapter?.draft_id ? { draftId: value.chapter.draft_id } : {}),
          })}>{value.chapter.draft_id ? '查看首章蓝图草案' : '查看本章蓝图'}</HintAction> : null}
          {(activeChapter ? progress?.step === 'plan_chapter' : value.phase === 'chapter_planning') ? <HintAction disabled={disabled}
            onClick={() => activeChapter ? void recheck(planChapter) : planChapter()}>{activeChapter ? '规划本章蓝图' : '规划首章蓝图'}</HintAction> : null}
          {expanded && actions?.projectId === projectId && actions.sessionId === sessionId && value.facts.materials
            && !value.blueprint.source_changed && !value.blueprint.draft_id && value.phase !== 'blueprint_review' &&
            <VoiceCardShortcut key={JSON.stringify([key, value.instance, refreshKey, replyTurnId])}
              projectId={projectId} disabled={disabled} open={entityId => {
                void recheck(() => actions.open({ kind: 'story-entity', entityId }));
              }}/>}
          {value.phase === 'ready_to_write' ? <>
            {!activeChapter ? <HintAction disabled={disabled} onClick={() => value.chapter && onRequestDraft ? onRequestDraft(value.chapter.id) : prefill(value.chapter
              ? '根据目标章节 ' + value.chapter.id + ' 已采用的蓝图和相关资料起草正文，交付可审阅草稿，不直接保存正文。'
              : CREATION_TRIAL_PROMPT)}>起草正文草稿</HintAction> : null}
            {onOpenDocuments ? <HintAction onClick={onOpenDocuments}>先自己写</HintAction> : null}
            <HintAction disabled={disabled} onClick={() => { void runAction('dismiss'); }}>结束起步提示</HintAction>
          </> : null}
          <HintAction className="ml-auto text-ink-3" disabled={disabled} onClick={() => { void runAction('pause'); }}>暂停起步引导</HintAction>
        </div>
      </details>
    </ComposerHint>
    {operationFeedback}
  </section>;
}
