import { useMemo, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { ChapterResult } from '../blueprint/ChapterResult';
import { useChapterActions } from '../chapters/ChapterActions';
import { focusPlotDraft } from '../agent/plotDraftFocus';
import type { PlotGraph } from './types';

type Origin = Pick<PlotGraph, 'project_id' | 'chapter_id' | 'session_id' | 'turn_id' | 'artifact_id' | 'id' | 'revision' | 'status'>;

export function PlotDraftLink({ graph }: { graph: Origin }) {
  const [opened, setOpened] = useState(false);
  const actions = useChapterActions();
  const trigger = useRef<HTMLButtonElement>(null);
  const { id, revision, project_id, session_id, turn_id, artifact_id, chapter_id } = graph;
  const item = useMemo(() => turn_id && artifact_id && session_id ? ({
    locator: { kind: 'agent_artifact' as const, session_id, turn_id, artifact_id },
    source_hash: null, plot: { id, revision },
  }) : null, [session_id, turn_id, artifact_id, id, revision]);
  if (actions?.projectId !== project_id) return null;
  if (graph.status === 'applied') return <Button size="xs" variant="quiet"
    onClick={() => actions.workflow(chapter_id, 'continuity')}>本章回顾</Button>;
  if (graph.status !== 'draft_ready') return null;
  const close = () => { setOpened(false); trigger.current?.focus(); };
  return <>
    <Button ref={trigger} size="xs" variant="secondary" aria-label={`查看剧情图 V${revision} 的草稿`} aria-expanded={opened} onClick={() => {
      if (opened) return close();
      if (!focusPlotDraft(project_id, session_id, id, revision, graph)) setOpened(true);
    }}>查看草稿</Button>
    {opened && <section aria-label="剧情图对应的草稿" onKeyDown={event => {
      if (event.key === 'Escape') { event.stopPropagation(); close(); }
    }} className="absolute inset-x-0 top-full z-40 max-h-[60dvh] overflow-y-auto rounded-card border border-line bg-surface p-2 text-ui shadow-raised">
      <h3 className="font-semibold">剧情图 V{revision} 的草稿</h3>
      {item ? <ChapterResult projectId={project_id} chapterId={chapter_id} item={item} onClose={close} /> : (
        <p role="alert">这版图缺少草稿记录。<Button size="sm" variant="quiet" onClick={() => actions.workflow(chapter_id, 'drafting')}>查看本章成果</Button></p>
      )}
    </section>}
  </>;
}
