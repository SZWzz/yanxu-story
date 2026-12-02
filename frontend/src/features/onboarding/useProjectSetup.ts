import { useCallback, useEffect, useRef, useState } from 'react';
import type { ProjectSummary } from '../../services/projects';
import { DEFAULT_SETUP, readSetup, shouldOpenSetup, writeSetup, type SetupProgress, type SetupStep } from '../../state/projectSetup';
import { fetchReadiness, type ProjectReadiness } from './service';
import { desktopBridge } from '../../services/desktop';

export function useProjectSetup(projectId: string, workspaceRoot: string, autoStart = true) {
  const key = `${workspaceRoot}\u0000${projectId}`;
  const [state, setState] = useState<{ key: string; facts: ProjectReadiness; progress: SetupProgress } | null>(null);
  const [problem, setProblem] = useState<{ key: string; message: string } | null>(null);
  const [override, setOverride] = useState<{ key: string; open: boolean } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [confirmedKey, setConfirmedKey] = useState<string | null>(null);
  const liveKey = useRef(key);
  liveKey.current = key;
  const current = state?.key === key ? state : null;
  const currentRef = useRef(current);
  currentRef.current = current;
  useEffect(() => {
    let live = true;
    const bridge = desktopBridge();
    if (bridge) {
      try {
        void bridge.getStatus().then(status => {
          if (live && status.phase === 'ready' && status.workspaceRoot === workspaceRoot && status.serverOrigin === location.origin) setConfirmedKey(key);
        }).catch(() => {});
      } catch { /* Unknown desktop state leaves the directory step available. */ }
    }
    return () => { live = false; };
  }, [key, workspaceRoot]);
  useEffect(() => {
    if (confirmedKey !== key || (override?.key === key && override.open)) return;
    setState(previous => previous?.key === key && previous.progress.status === 'idle' && previous.progress.step === 'workspace'
      ? { ...previous, progress: { ...previous.progress, step: 'project' } } : previous);
  }, [confirmedKey, key, current?.facts.scope, override]);
  useEffect(() => {
    const controller = new AbortController();
    setProblem(null);
    void fetchReadiness(projectId, controller.signal).then(facts => {
      if (controller.signal.aborted || liveKey.current !== key) return;
      setState(previous => ({ key, facts, progress: previous?.key === key && previous.facts.scope === facts.scope ? previous.progress : readSetup(facts.scope) }));
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted && liveKey.current === key) setProblem({ key, message: reason instanceof Error ? reason.message : '作品状态暂时无法确认，请重试。' });
    });
    return () => controller.abort();
  }, [projectId, key, attempt]);
  useEffect(() => () => { currentRef.current = null; }, []);
  const update = useCallback((progress: SetupProgress, project?: ProjectSummary) => {
    const value = currentRef.current;
    if (!value || value.key !== liveKey.current || (project && project.id !== value.facts.project_id)) return;
    const facts = project ? { ...value.facts, exists: true, is_implicit: project.isImplicit, name: project.name } : value.facts;
    writeSetup(facts.scope, progress);
    const next = { ...value, facts, progress };
    currentRef.current = next;
    setState(next);
  }, []);
  const open = useCallback(() => {
    setOverride({ key: liveKey.current, open: true });
    update({ status: 'active', step: 'workspace' });
  }, [update]);
  const dismiss = useCallback(() => {
    setOverride({ key: liveKey.current, open: false });
    const value = currentRef.current;
    if (value) update({ ...value.progress, status: 'dismissed' });
  }, [update]);
  const complete = useCallback(() => {
    const value = currentRef.current;
    if (!value?.facts.exists || value.facts.is_implicit) return;
    update({ status: 'completed', step: 'model' });
    setOverride({ key: liveKey.current, open: false });
  }, [update]);
  return {
    facts: current?.facts ?? null,
    progress: current?.progress ?? DEFAULT_SETUP,
    visible: override?.key === key ? override.open : current ? (autoStart || current.progress.status === 'active') && shouldOpenSetup(current.facts, current.progress) : false,
    error: problem?.key === key ? problem.message : null,
    retry: () => setAttempt(value => value + 1),
    open,
    dismiss,
    complete,
    setStep: (step: SetupStep) => update({ status: 'active', step }),
    projectCreated: (project: ProjectSummary) => update({ status: 'active', step: 'model' }, project),
  };
}

export type ProjectSetupController = ReturnType<typeof useProjectSetup>;
