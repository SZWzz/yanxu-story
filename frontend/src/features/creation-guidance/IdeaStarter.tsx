import { useState } from 'react';
import { LightBulb } from 'iconoir-react';
import { ComposerHint, HintAction, HintSummary } from '../agent/composer/ComposerHint';
import { Button } from '../../components/ui/Button';
import { useAgentStore } from '../../state/agent';
import { openCreativeHandoff } from '../../state/creativeHandoff';
import type { IdeaOrigin } from '../agent/chapterTask';
import { withMaterial } from '../blueprint/BlueprintAgentActions';
import { useChapterActions } from '../chapters/ChapterActions';
import { CREATION_START_PROMPT } from './service';

export function IdeaStarter({ projectId, source, disabled }: {
  projectId: string; source?: IdeaOrigin; disabled?: boolean;
}) {
  const actions = useChapterActions();
  const [input, setInput] = useState<string | null>(null);
  if (!actions?.openBookTask || actions.projectId !== projectId) return null;
  const origin = source ?? { kind: 'home', text: input ?? '' };
  const text = withMaterial(CREATION_START_PROMPT, origin.text);
  const tooLong = text.length > 20000;
  const start = () => {
    if (!origin.text.trim() || tooLong) return;
    actions.openBookTask?.({ title: '从点子梳理全书蓝图', text, origin, readOnly: true });
  };
  if (source) return <Button size="sm" variant="quiet" disabled={disabled || tooLong || !origin.text.trim()}
    title={tooLong ? '请缩短原句再试' : '带到全书对话，确认发送后再讨论'} onClick={start}>从这个点子开始</Button>;
  if (input === null) return <button type="button" disabled={disabled}
    className="inline-flex h-8 items-center rounded-full border border-line bg-inset px-3 text-meta font-medium text-ink-2 hover:bg-hover"
    onClick={() => setInput(useAgentStore.getState().homeDrafts[projectId] ?? '')}>从这个点子开始</button>;
  return <section aria-label="从点子开始" className="grid min-w-0 basis-full gap-2 text-ui">
    <textarea aria-label="灵感原句" rows={3} autoFocus placeholder="一句对白、一个画面，或一个想追问的问题"
      className="w-full min-w-0 rounded-control border border-line bg-surface p-3 text-ink"
      value={input} onChange={event => setInput(event.target.value)} />
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="secondary" disabled={disabled || tooLong || !input.trim()} onClick={start}>带到起步对话</Button>
      <Button size="sm" variant="quiet" onClick={() => setInput(null)}>取消</Button>
      <span className="text-meta text-ink-3">{tooLong ? '请缩短原句再试。' : '保留首页输入，先讨论全书方向。'}</span>
    </div>
  </section>;
}

export function IdeaReturn({ origin, projectId, sessionId }: { origin: IdeaOrigin; projectId: string; sessionId: string }) {
  const actions = useChapterActions();
  if (actions?.projectId !== projectId || actions.sessionId !== sessionId) return null;
  return <ComposerHint icon={LightBulb} actions={<>
    {origin.kind === 'home' && actions.home && <HintAction onClick={actions.home}>返回首页</HintAction>}
    {origin.kind === 'answer' && <HintAction onClick={() =>
      actions.open({ kind: 'conversation', sessionId: origin.sessionId })}>返回原对话</HintAction>}
    {origin.kind === 'idea' && <HintAction onClick={() =>
      openCreativeHandoff({ kind: 'idea', locateOnly: true, projectId, sessionId, text: origin.text }, actions.open)}>返回灵感原句</HintAction>}
  </>}>
    <details className="group min-w-0">
      <HintSummary><span>全书起步 · 查看灵感原句</span></HintSummary>
      <p className="max-h-32 overflow-y-auto whitespace-pre-wrap">{origin.text}</p>
    </details>
  </ComposerHint>;
}
