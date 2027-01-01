import { useEffect, useState } from 'react';
import { GitBranch } from 'iconoir-react';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { Button } from '../../components/ui/Button';
import { WorkspaceEmptyState } from '../../components/ui/WorkspaceEmptyState';
import { NewManuscriptChapter } from '../chapters/NewManuscriptChapter';
import { fetchChapters } from '../../services/story';
import { useAgentStore } from '../../state/agent';
import { useChapterReadVersions } from '../../state/chapterReadVersions';
import { useChapterActions } from '../chapters/ChapterActions';
import { useQuotedPassagesStore } from '../../state/quotedPassages';
import { useTreeStore } from '../../state/tree';
import { inviteBranchTeam, type CreativeGraphRef } from '../../state/creativeTeam';
import { workflowSourceFor } from '../../state/authorWorkflowSources';
import { triggerAgentStreamReconnect } from '../agent/useAgentStream';
import { usePlotNavigation } from '../plotNavigation';
import { PlotBatchPanel } from './PlotBatchPanel';
import { PlotWorkspace } from './PlotWorkspace';

interface Props {
  projectId: string;
  sessionId: string | null;
  onOpenChat?: () => void;
  onOpenDocuments?: () => void;
}

export function PlotModule(props: Props) {
  return <PlotPage key={JSON.stringify([props.projectId, props.sessionId])} {...props} />;
}

function PlotPage({ projectId, sessionId, onOpenChat, onOpenDocuments }: Props) {
  const navigation = useChapterActions();
  const actions = navigation?.projectId === projectId ? navigation : null;
  const [directory, setDirectory] = useState<{
    rows: { id: string; title: string; path: string }[];
    initial?: string;
    version: number;
  }>();
  const chapters = directory?.rows;
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState(false);
  const [batchOpen, setBatchOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [blocked, setBlocked] = useState(false);
  const sessionChapter = useAgentStore(s => s.sessions.find(row => row.id === sessionId)?.chapter_id);
  const target = usePlotNavigation(s => s.target);
  const focus = target?.projectId === projectId && target.sessionId === sessionId ? target : null;
  useEffect(() => {
    if (focus?.batch) setBatchOpen(true);
  }, [focus]);
  const refresh = usePlotNavigation(s => s.refresh);
  const chapterId = focus?.chapterId || chapters?.find(row => row.id === sessionChapter)?.id || directory?.initial;
  const missing = chapterId && chapters && !chapters.some(row => row.id === chapterId);

  useEffect(() => useTreeStore.subscribe((state, before) => {
    if (state.projectId === projectId && state.mutationEpoch !== before.mutationEpoch) setAttempt(n => n + 1);
  }), [projectId]);

  useEffect(() => {
    let active = true;
    setError(false);
    void fetchChapters(projectId).then(result => {
      if (!active) return;
      if (result.kind !== 'ok') { setError(true); return; }
      const rows = result.chapters.filter(row => row.project_id === projectId)
        .map(row => ({ id: row.id, title: row.title || row.note_path || row.id, path: row.note_path }));
      useChapterReadVersions.getState().registerChapterPaths(
        projectId, rows.map(row => ({ chapterId: row.id, path: row.path })),
      );
      setDirectory(before => {
        // Ordinary file moves share this signal. Keep the open chapter when its neighbours change.
        if (before && before.rows.length === rows.length && rows.every(({id, title, path}, i) =>
          before.rows[i].id === id && before.rows[i].title === title && before.rows[i].path === path)) return before;
        const initial = rows.find(row => row.id === before?.initial)?.id ?? rows[0]?.id;
        return { rows, initial, version: before ? before.version + 1 : 0 };
      });
    }).catch(() => { if (active) setError(true); });
    return () => { active = false; };
  }, [projectId, focus?.chapterId, attempt]);

  function prefill(text: string) {
    if (!sessionId) return;
    const agent = useAgentStore.getState();
    const before = agent.drafts[sessionId]?.trimEnd() ?? '';
    agent.setDraft(sessionId, before ? before + '\n\n' + text : text);
    onOpenChat?.();
  }

  const chapterTitle = chapters?.find(row => row.id === chapterId)?.title;
  function explore(text: string, team = false, graphRef?: CreativeGraphRef) {
    if (!chapterId || !canPrefill(chapterId)) return;
    const agent = useAgentStore.getState();
    const previous = (sessionId ? agent.drafts[sessionId] : agent.homeDrafts[projectId]) ?? '';
    const nav = usePlotNavigation.getState();
    if (nav.attachment?.projectId === projectId && nav.attachment.sessionId === sessionId) nav.attach(null);
    agent.setWorkflow('');
    agent.setAuthorWorkflowSource(null, projectId, sessionId);
    if (!previous.trim()) {
      if (sessionId) agent.setDraft(sessionId, text);
      else useAgentStore.setState({ homeDrafts: { ...agent.homeDrafts, [projectId]: text } });
    }
    agent.prefillComposer(text, {
      preserveDraft: Boolean(previous.trim()), targetSessionId: sessionId,
      blueprintTarget: { projectId, chapter: { id: chapterId, title: chapterTitle || '本章' } },
    });
    if (team) inviteBranchTeam(projectId, sessionId, chapterId, graphRef);
    onOpenChat?.();
  }
  function canPrefill(id: string) {
    const attached = usePlotNavigation.getState().attachment;
    const agent = useAgentStore.getState();
    const source = workflowSourceFor(agent, projectId, sessionId);
    const selection = sessionId && agent.composerTargets[sessionId];
    const draft = selection && selection.projectId === projectId ? selection : null;
    const linked = typeof source?.chapter_id === 'string' ? source.chapter_id
      : attached?.projectId === projectId && attached.sessionId === sessionId ? attached.chapterId : null;
    const conflict = (!!linked && linked !== id) || Boolean(sessionId && (
      agent.pending[sessionId] || agent.submitting[sessionId] ||
      (draft?.target && (draft.target.kind !== 'chapter' || draft.target.id !== id)
        && (agent.drafts[sessionId]?.trim() || draft.references?.length || useQuotedPassagesStore.getState().hasQuotes(projectId, sessionId)))
    ));
    setBlocked(conflict);
    return !conflict;
  }
  function plan(id: string, title: string) {
    const text = '请根据《' + title + '》的章节蓝图编排剧情图，等我确认后再起草正文。';
    if (!sessionId || (actions && !focus?.batch)) {
      actions?.task({ chapterId: id, title, text, planPlot: true });
      return;
    }
    if (!canPrefill(id)) return;
    usePlotNavigation.getState().attach({ projectId, sessionId, chapterId: id, chapterTitle: title });
    useAgentStore.getState().setAuthorWorkflowSource(null, projectId, sessionId);
    useAgentStore.getState().setWorkflow('continue_chapter');
    prefill(text);
  }

  const switcher = <div className="flex min-w-0 items-center rounded-control bg-surface p-1 shadow-card">
      <ProjectSelect
        className="w-auto min-w-0 max-w-28 @xl:max-w-48" label="章节" labelClassName="sr-only"
        triggerClassName="h-6 min-h-6 gap-1 border-none bg-transparent pr-7 pl-1.5 shadow-none hover:bg-hover [&>span]:truncate [&>svg]:right-1"
        placeholder="读取章节…" value={chapterId ?? null}
        options={[
          ...(missing ? [{ id: chapterId, label: chapterId }] : []),
          ...(chapters ?? []).map(row => ({ id: row.id, label: row.title })),
        ]}
        onChange={id => {
          if (id && id !== chapterId) usePlotNavigation.getState().focus({ projectId, sessionId, chapterId: id, graphId: '' });
        }}
      />
      {sessionId && <Button size="xs" variant="quiet" className="shrink-0 text-ink-2" aria-expanded={batchOpen}
        onClick={() => setBatchOpen(open => !open)}>连写</Button>}
  </div>;
  return <section aria-label="剧情图" data-testid="plot-module" className="flex h-full min-h-0 min-w-0 flex-col bg-surface">
    {creating && actions && <NewManuscriptChapter projectId={projectId} onClose={() => setCreating(false)}
      onCreated={path => {
        setCreating(false);
        setAttempt(n => n + 1);
        actions.document(path);
      }} />}
    {batchOpen && sessionId && <PlotBatchPanel projectId={projectId} sessionId={sessionId} chapters={chapters ?? []}
      onSelectChapter={() => setBatchOpen(false)} canPrefill={canPrefill} onPrefill={prefill} />}
    {blocked && <div role="alert" className="flex flex-wrap items-center gap-1 px-3 py-1 text-meta text-orange">
      对话中有未发送的章节引用，请先发送或移除，再编排其他章节。
      {onOpenChat && <Button size="xs" onClick={onOpenChat}>查看对话</Button>}
      <Button size="xs" variant="quiet" onClick={() => setBlocked(false)}>收起</Button>
    </div>}
    <div className="min-h-0 flex-1 overflow-auto">
      {error && <p role="alert" className="text-ui text-orange">章节列表读取失败。<Button size="xs" onClick={() => setAttempt(n => n + 1)}>重试</Button></p>}
      {chapterId ? <PlotWorkspace
        projectId={projectId} chapterId={chapterId} chapterTitle={chapterTitle} sessionId={sessionId} chapterControls={switcher}
        target={focus?.graphId ? focus : null} refreshToken={refresh + (directory?.version ?? 0)}
        onPlan={(sessionId || actions) && chapterTitle ? () => plan(chapterId, chapterTitle) : undefined}
        onTrial={text => explore(text)}
        onPrefillTeam={(text, graphRef) => explore(text, true, graphRef)}
        onOpenDocuments={onOpenDocuments}
        onNavigate={({ chapterId: id, graphId, nodeId, plan: prepare, title }) => {
          const name = title || chapters?.find(row => row.id === id)?.title;
          usePlotNavigation.getState().focus({ projectId, sessionId, chapterId: id, graphId, nodeId });
          setBatchOpen(false);
          if (prepare && !graphId && name) plan(id, name);
        }}
        onPrompt={(prompt, ref) => {
          if (!sessionId || !canPrefill(chapterId)) return;
          usePlotNavigation.getState().attach({ projectId, sessionId, chapterId, chapterTitle, ref });
          useAgentStore.getState().setWorkflow('');
          useAgentStore.getState().setAuthorWorkflowSource(null, projectId, sessionId);
          prefill(prompt);
        }}
        onConfirmed={() => {
          if (!sessionId) return;
          usePlotNavigation.getState().reload();
          triggerAgentStreamReconnect(projectId, sessionId);
        }}
      /> : !error && (chapters ? <WorkspaceEmptyState
        className="min-h-full"
        label="剧情图起步提示"
        title="先建一章，再编排剧情"
        icon={<GitBranch className="size-8" />}
        description="有了章节，就可以安排场景、推演不同走向。"
      >
        <div className="flex flex-wrap justify-center gap-2">
          {actions && <Button size="sm" className="min-h-11 sm:min-h-8" variant="accent" onClick={() => setCreating(true)}>新建章节</Button>}
          {!actions && onOpenDocuments && <Button size="sm" className="min-h-11 sm:min-h-8" variant="accent" onClick={onOpenDocuments}>打开文稿</Button>}
          <Button size="sm" className="min-h-11 sm:min-h-8" variant="quiet" onClick={() => setAttempt(n => n + 1)}>刷新章节</Button>
        </div>
      </WorkspaceEmptyState> : <p role="status" className="p-4 text-ui text-ink-2">读取章节…</p>)}
    </div>
  </section>;
}
