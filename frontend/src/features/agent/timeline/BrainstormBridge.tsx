import { useState } from 'react';
import { Button } from '../../../components/ui/Button';
import type { AppLinkTarget } from '../../../domain/appLinks';
import { useAgentStore } from '../../../state/agent';
import { openCreativeHandoff } from '../../../state/creativeHandoff';
import { usePlotNavigation } from '../../plotNavigation';
import { IdeaStarter } from '../../creation-guidance/IdeaStarter';
import { blueprintRequestFor, OutlineProposalAction, withMaterial } from '../../blueprint/BlueprintAgentActions';

function selectedAnswer(trigger: HTMLElement) {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed) return '';
  const block = selection.anchorNode?.parentElement?.closest('[data-testid="answer-body"]');
  return block && block.closest('[data-turn]') === trigger.closest('[data-turn]') && block.contains(selection.focusNode)
    ? selection.toString() : '';
}

export function BrainstormBridge({ projectId, sessionId, text, onOpenAppLink }: {
  projectId: string; sessionId: string; text: string; onOpenAppLink: (target: AppLinkTarget) => void;
}) {
  const [excerpt, setExcerpt] = useState<string | null>(null);
  const [scope, setScope] = useState('book');
  const chapterId = useAgentStore(s => s.sessions.find(row => row.id === sessionId)?.chapter_id);
  const chapter = chapterId && scope === chapterId ? { id: chapterId, title: '本章' } : null;
  const material = excerpt ?? '';
  const full = withMaterial(blueprintRequestFor(chapter ? 'chapter:' + chapter.id : 'book'), material);

  function prefill(request: string) {
    const agent = useAgentStore.getState();
    const preserveDraft = Boolean(agent.drafts[sessionId]?.trim());
    if (!preserveDraft) agent.setDraft(sessionId, request);
    agent.setWorkflow('');
    agent.setAuthorWorkflowSource(null, projectId, sessionId);
    const plot = usePlotNavigation.getState();
    if (plot.attachment?.sessionId === sessionId && plot.attachment.projectId === projectId) plot.attach(null);
    agent.prefillComposer(request, { targetSessionId: sessionId, blueprintTarget: { projectId, chapter }, preserveDraft });
    setExcerpt(null);
  }

  return <>
    <Button size="xs" variant="quiet" className="min-h-7 px-1 text-meta" aria-expanded={excerpt !== null}
      onMouseDown={e => e.preventDefault()}
      onClick={e => setExcerpt(excerpt === null ? selectedAnswer(e.currentTarget) || text : null)}>带到蓝图</Button>
    {excerpt !== null && <section aria-label="整理这次讨论" className="grid min-w-0 basis-full gap-2 py-2 text-ui">
      <textarea aria-label="带入的原句" className="w-full min-w-0 rounded-control border border-line bg-surface p-3 leading-7 text-ink"
        rows={4} value={excerpt} onChange={e => setExcerpt(e.currentTarget.value)} />
      <div className="flex flex-wrap items-center gap-1">
        <Button variant="quiet" size="sm" disabled={!excerpt.trim()} onClick={() => {
          openCreativeHandoff({ projectId, sessionId, kind: 'idea', text: excerpt }, onOpenAppLink);
          setExcerpt(null);
        }}>记作灵感</Button>
        <IdeaStarter projectId={projectId} source={{ kind: 'answer', sessionId, text: material }} />
        {chapterId && <select className="bg-surface text-ink" aria-label="这次构思的范围" value={chapter?.id ?? 'book'}
          onChange={e => setScope(e.target.value)}><option value="book">全书</option><option value={chapterId}>本章</option></select>}
        <OutlineProposalAction excerpt={material} disabled={!excerpt.trim()} chapterTitle={chapter ? '' : undefined} onPrefill={prefill} />
        <Button size="sm" variant="quiet" disabled={!excerpt.trim() || full.length > 20000}
          onClick={() => prefill(full)}>{chapter ? '拟定章节蓝图' : '拟定全书蓝图'}</Button>
        <Button size="sm" variant="quiet" onClick={() => setExcerpt(null)}>取消</Button>
      </div>
      <p className="text-meta">灵感在大纲里核对。拟定请求填入对话，发送后才生成待审建议。</p>
    </section>}
  </>;
}
