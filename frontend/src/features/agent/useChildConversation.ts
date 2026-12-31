import { useEffect, useMemo, useState } from 'react';
import { fetchChildTranscript, type ChildTranscriptResponse } from '../../services/agent';
import { useAgentStore } from '../../state/agent';
import { useChildInspectorStore, type SelectedChildRunTarget } from '../../state/childInspector';
import { childRunIsActive } from './ChildRuns';
import type { ChildExchange } from './ChildConversation';

/** The team popover can see runs outside the current page of the parent timeline. */
export function useChildConversation(target: SelectedChildRunTarget) {
  const { projectId, sessionId, turnId, childRunId } = target;
  const snapshot = useChildInspectorStore(state => state.snapshot);
  const turns = useAgentStore(state => state.streams[sessionId]?.projection.turns);
  const [transcript, setTranscript] = useState<ChildTranscriptResponse | null>(null);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const liveStatus = turns?.[turnId]?.childRuns.find(row => row.child_run_id === childRunId)?.status;
  useEffect(() => {
    let disposed = false;
    let timer: number | undefined;
    async function load() {
      const res = await fetchChildTranscript(projectId, sessionId, turnId, childRunId);
      if (disposed) return;
      if ('kind' in res || res.child_run_id !== childRunId) {
        setError('无法同步协作助手记录，请重试。');
        return;
      }
      setTranscript(res);
      setError('');
      // Also follow runs outside the bounded stream page. Never overlap requests.
      if (res.child && childRunIsActive(res.child.status)) {
        timer = window.setTimeout(load, 3000);
      }
    }
    void load();
    return () => { disposed = true; window.clearTimeout(timer); };
  }, [projectId, sessionId, turnId, childRunId, liveStatus, revision]);

  const siblings = useMemo(() => {
    const rows = new Map(snapshot.map(row => [row.child_run_id, row]));
    for (const live of turns?.[turnId]?.childRuns ?? []) {
      const saved = rows.get(live.child_run_id);
      if (!saved || !childRunIsActive(live.status)) {
        rows.set(live.child_run_id, live);
      } else if (childRunIsActive(saved.status)) {
        rows.set(live.child_run_id, { ...saved, status: live.status, progress: live.progress ?? saved.progress });
      }
    }
    const fresh = transcript?.child;
    if (fresh) {
      const current = rows.get(childRunId);
      if (!childRunIsActive(fresh.status) || !current) rows.set(childRunId, fresh);
      else if (childRunIsActive(current.status)) {
        rows.set(childRunId, { ...fresh, progress: current.progress });
      }
    }
    return Array.from(rows.values());
  }, [snapshot, turns, turnId, childRunId, transcript]);
  const history = useMemo(() => {
    const byId = new Map<string, ChildExchange>();
    for (const [id, turn] of Object.entries(turns ?? {})) {
      for (const child of turn.childRuns) byId.set(child.child_run_id, { child, turnId: id });
    }
    for (const child of siblings) byId.set(child.child_run_id, { child, turnId });
    const chain: ChildExchange[] = [];
    let id: string | undefined = childRunId;
    while (id) {
      const item = byId.get(id);
      if (!item) break;
      chain.push(item);
      byId.delete(id);
      id = item.child.continued_from_child_run_id;
    }
    return chain.reverse();
  }, [siblings, turns, childRunId, turnId]);

  return {
    child: history.at(-1)?.child,
    siblings, history, transcript, error,
    reload: () => setRevision(value => value + 1),
  };
}
