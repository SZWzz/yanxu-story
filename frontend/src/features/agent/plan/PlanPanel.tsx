import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import { reasonCodeLabel, runStatusLabel } from '../../../lib/authorLabels';
import { handleFocusTrapKey } from '../../../lib/focusTrap';
import { sendJson } from '../../../services/httpClient';
import { useAgentStore } from '../../../state/agent';
import { planControlFailure, planRefreshCursor } from './planRefresh';
import { usePlanDraftRequest } from './planDraftRequest';
import {
  controlPlan,
  createPlan,
  draftPlan,
  enablePlanCapability,
  decidePlan,
  executePlan,
  getPlanCapability,
  listPlans,
  publishPlanRevision,
  readPlan,
  readPlanBudget,
  readPlanSteps,
  retryPlanStep,
  revokePlan,
  type PlanBudgetView,
  type PlanCapability,
  type PlanDefinitionInput,
  type PlanStepView,
  type PlanView,
} from '../../../services/plans';

/**
 * HUP-09/10/11：当前会话里的执行计划卡。
 *
 * 所有状态与可用动作都来自服务端 DTO；界面不根据模型正文推断"做到了哪一步"，也不把
 * 计划批准、文稿写入批准、工具批准混成一个按钮。未知/证据不足只提供"核对/等待"，
 * 没有普通重试。
 */

const PLAN_STATUS_TEXT: Record<string, string> = {
  draft: '草案',
  reviewing: '待你确认',
  approved: '已批准，等待执行',
  executing: '执行中',
  paused: '已暂停',
  replanning: '正在重新规划',
  cancelling: '取消中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

const STEP_STATE_TEXT: Record<string, string> = {
  pending: '等待前面的步骤完成',
  ready: '待执行',
  claimed: '执行中',
  accepted: '检查通过',
  rejected: '被拒绝',
  inconclusive: '结果待核对',
};

const ACTIVE_STATUSES = new Set(['approved', 'executing', 'cancelling', 'replanning']);
const TERMINAL_STATUSES = new Set(['completed', 'cancelled', 'failed']);

function statusText(status: string): string {
  return PLAN_STATUS_TEXT[status] ?? `状态待核对`;
}

function stepText(state: string): string {
  return STEP_STATE_TEXT[state] ?? `步骤状态待核对`;
}

function requestId(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

interface DraftStep {
  key: string;
  title: string;
  instruction: string;
  dependsOn: string[];
}

function emptyStep(index: number): DraftStep {
  return { key: `draft-step-${index}-${Date.now().toString(36)}`, title: '', instruction: '', dependsOn: [] };
}

function definitionFromView(plan: PlanView): { title: string; goal: string; steps: DraftStep[] } {
  return {
    title: plan.title,
    goal: plan.goal,
    steps: plan.steps.map((step, index) => ({
      key: step.step_id || `step-${index + 1}`,
      title: step.title,
      instruction: step.instruction ?? '',
      dependsOn: [...(step.depends_on ?? [])],
    })),
  };
}

function PlanDraftDialog({
  initial,
  mode,
  busy,
  generating,
  error,
  onCancel,
  onSubmit,
  onGenerate,
}: {
  initial?: { title: string; goal: string; steps: DraftStep[] };
  mode: 'create' | 'edit';
  busy: boolean;
  generating: boolean;
  error: string | null;
  onCancel: () => void;
  onSubmit: (definition: PlanDefinitionInput) => void;
  onGenerate?: (goal: string) => void;
}) {
  const [title, setTitle] = useState(initial?.title ?? '');
  const [goal, setGoal] = useState(initial?.goal ?? '');
  const [steps, setSteps] = useState<DraftStep[]>(
    initial?.steps?.length ? initial.steps : [emptyStep(1)],
  );

  const update = (index: number, patch: Partial<DraftStep>) => {
    setSteps((rows) => rows.map((row, rowIndex) => (rowIndex === index ? { ...row, ...patch } : row)));
  };

  const submit = () => {
    const cleaned = steps
      .map((step) => ({
        title: step.title.trim(),
        instruction: step.instruction.trim(),
        depends_on: step.dependsOn,
      }))
      .filter((step) => step.title && step.instruction);
    onSubmit({
      title: title.trim(),
      goal: goal.trim(),
      steps: cleaned.map((step) => ({ title: step.title, instruction: step.instruction, depends_on: step.depends_on })),
    });
  };

  const dialogRef = useRef<HTMLElement>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    titleInputRef.current?.focus();
  }, []);

  const ready =
    title.trim().length > 0 &&
    goal.trim().length > 0 &&
    steps.some((step) => step.title.trim() && step.instruction.trim());

  return (
    <section
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-label={mode === 'create' ? '拟定执行计划' : '编辑执行计划'}
      data-testid="plan-draft-dialog"
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !busy) {
          event.stopPropagation();
          onCancel();
          return;
        }
        if (handleFocusTrapKey(event, dialogRef.current)) {
          event.preventDefault();
        }
      }}
      className="rounded-card border border-line bg-surface p-3 text-ui text-ink shadow-card"
    >
      <h3 className="text-ui font-semibold">
        {mode === 'create' ? '拟定执行计划' : '编辑计划（保存为新版本）'}
      </h3>
      <p className="mt-1 text-meta text-ink-3">
        批准后只执行这里列出的步骤。修改文稿或使用外部工具（MCP）仍需单独确认。
      </p>
      <label className="mt-3 block text-meta text-ink-2">
        标题
        <input
          ref={titleInputRef}
          aria-label="计划标题"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          className="mt-1 w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
        />
      </label>
      <label className="mt-2 block text-meta text-ink-2">
        目标
        <textarea
          aria-label="计划目标"
          value={goal}
          rows={2}
          onChange={(event) => setGoal(event.target.value)}
          className="mt-1 w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
        />
      </label>
      <ol className="mt-3 flex flex-col gap-2" aria-label="计划步骤">
        {steps.map((step, index) => (
          <li key={step.key} className="rounded-control border border-line bg-inset p-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-meta text-ink-3">第 {index + 1} 步</span>
              {steps.length > 1 ? (
                <Button
                  size="xs"
                  variant="quiet"
                  onClick={() => setSteps((rows) => rows.filter((_, rowIndex) => rowIndex !== index))}
                >
                  删除这一步
                </Button>
              ) : null}
            </div>
            <input
              aria-label={`第 ${index + 1} 步标题`}
              placeholder="这一步做什么"
              value={step.title}
              onChange={(event) => update(index, { title: event.target.value })}
              className="mt-1 w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
            />
            <textarea
              aria-label={`第 ${index + 1} 步说明`}
              placeholder="给执行者的具体说明"
              rows={2}
              value={step.instruction}
              onChange={(event) => update(index, { instruction: event.target.value })}
              className="mt-1 w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
            />
            {index > 0 ? (
              <label className="mt-1 flex flex-wrap items-center gap-1 text-meta text-ink-3">
                先完成哪些步骤
                <select
                  aria-label={`第 ${index + 1} 步开始前要完成的步骤`}
                  multiple
                  value={step.dependsOn}
                  onChange={(event) =>
                    update(index, {
                      dependsOn: Array.from(event.target.selectedOptions, (option) => option.value),
                    })
                  }
                  className="rounded-control border border-line bg-surface px-1 py-0.5 text-meta"
                >
                  {steps.slice(0, index).map((candidate, candidateIndex) => (
                    <option key={candidate.key} value={`step-${candidateIndex + 1}`}>
                      第 {candidateIndex + 1} 步：{candidate.title || '未命名'}
                    </option>
                  ))}
                </select>
                <span>所选步骤完成并通过检查后，才会开始这一步。</span>
              </label>
            ) : null}
          </li>
        ))}
      </ol>
      <Button
        className="mt-2"
        size="xs"
        variant="quiet"
        onClick={() => setSteps((rows) => [...rows, emptyStep(rows.length + 1)])}
      >
        再加一步
      </Button>
      {error ? (
        <p role="alert" className="mt-2 text-ui text-red">
          {error}
        </p>
      ) : null}
      {generating ? (
        <p role="status" className="mt-2 text-meta text-ink-3">
          助手只会拟一份计划草案，不会自动提交或执行。拟定草案会使用本次对话的模型额度。
        </p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="primary" size="sm" disabled={!ready || busy || generating} onClick={submit}>
          {busy ? '正在保存…' : mode === 'create' ? '提交计划草案' : '保存为新版本'}
        </Button>
        {onGenerate ? (
          <Button
            size="sm"
            variant="secondary"
            disabled={busy || generating || !goal.trim()}
            onClick={() => onGenerate(goal.trim())}
          >
            {generating ? '正在请助手拟定…' : '让助手拟定'}
          </Button>
        ) : null}
        <Button size="sm" variant="quiet" onClick={onCancel} disabled={busy}>
          取消
        </Button>
      </div>
    </section>
  );
}

function ArtifactViewer({
  projectId,
  sessionId,
  artifactId,
}: {
  projectId: string;
  sessionId: string;
  artifactId: string;
}) {
  const [state, setState] = useState<{ kind: 'idle' | 'loading' | 'ready' | 'failed'; content?: string; error?: string }>({
    kind: 'idle',
  });

  const toggle = async () => {
    if (state.kind === 'ready') {
      setState({ kind: 'idle' });
      return;
    }
    setState({ kind: 'loading' });
    try {
      const query = new URLSearchParams({ project_id: projectId });
      const result = await sendJson(
        'GET',
        `/api/agent/sessions/${encodeURIComponent(sessionId)}/artifacts/${encodeURIComponent(artifactId)}?${query}`,
      );
      if ('kind' in result) {
        setState({ kind: 'failed', error: result.kind === 'unauthorized' ? '登录状态已失效' : result.detail });
        return;
      }
      if (!result.response.ok) throw new Error(`HTTP ${result.response.status}`);
      const body = result.payload as { content?: unknown; artifact?: { content?: unknown } } | null;
      const content = String(body?.content ?? body?.artifact?.content ?? '');
      setState({ kind: 'ready', content });
    } catch (error) {
      setState({ kind: 'failed', error: error instanceof Error ? error.message : '读取失败' });
    }
  };

  return (
    <div className="mt-1">
      <Button size="xs" variant="quiet" onClick={() => void toggle()}>
        {state.kind === 'ready' ? '收起成果' : '查看待审成果'}
      </Button>
      {state.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">正在读取成果…</p> : null}
      {state.kind === 'failed' ? (
        <p role="alert" className="text-meta text-red">
          成果暂时读不到：{state.error}
        </p>
      ) : null}
      {state.kind === 'ready' ? (
        <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap rounded-control border border-line bg-inset p-2 text-meta text-ink-2">
          {state.content}
        </pre>
      ) : null}
    </div>
  );
}

export function PlanPanel({
  projectId,
  sessionId,
}: {
  projectId: string;
  sessionId: string | null;
}) {
  return <SessionPlanPanel key={`${projectId}:${sessionId}`} projectId={projectId} sessionId={sessionId} />;
}

function SessionPlanPanel({ projectId, sessionId }: { projectId: string; sessionId: string | null }) {
  const [capability, setCapability] = useState<PlanCapability | null>(null);
  const [plans, setPlans] = useState<PlanView[]>([]);
  const [steps, setSteps] = useState<Record<string, PlanStepView[]>>({});
  const [budget, setBudget] = useState<Record<string, PlanBudgetView[]>>({});
  const [draft, setDraft] = useState<{ mode: 'create' | 'edit'; plan: PlanView | null; initial?: { title: string; goal: string; steps: DraftStep[] } } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [dialogKey, setDialogKey] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expandedHistory, setExpandedHistory] = useState<Record<string, boolean>>({});
  const mounted = useRef(true);
  const refreshSeqRef = useRef(0);
  const refreshTimerRef = useRef<number | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (refreshTimerRef.current !== null) {
        window.clearTimeout(refreshTimerRef.current);
        refreshTimerRef.current = null;
      }
    };
  }, []);

  const refresh = useCallback(async () => {
    if (!sessionId) return;
    const seq = ++refreshSeqRef.current;
    try {
      const capabilityBody = await getPlanCapability(projectId);
      if (!mounted.current || seq !== refreshSeqRef.current) return;
      setCapability(capabilityBody);
      if (!capabilityBody.available) {
        setPlans([]);
        return;
      }
      const summaries = await listPlans(projectId, sessionId);
      const snapshots = await Promise.all(
        summaries.map(async (summary) => {
          const [view, planSteps, planBudget] = await Promise.all([
            readPlan(projectId, summary.plan_id),
            readPlanSteps(projectId, summary.plan_id),
            readPlanBudget(projectId, summary.plan_id),
          ]);
          return { view, planSteps, planBudget };
        }),
      );
      if (!mounted.current || seq !== refreshSeqRef.current) return;
      setPlans(snapshots.map((item) => item.view));
      setSteps(Object.fromEntries(snapshots.map((item) => [item.view.plan_id, item.planSteps])));
      setBudget(Object.fromEntries(snapshots.map((item) => [item.view.plan_id, item.planBudget])));
      setError(null);
    } catch (failure) {
      if (mounted.current && seq === refreshSeqRef.current) {
        setError(failure instanceof Error ? failure.message : '计划读取失败');
      }
    }
  }, [projectId, sessionId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const open = () => {
      setDraft({ mode: 'create', plan: null });
      setError(null);
    };
    window.addEventListener('yanxu:plan-draft', open);
    return () => window.removeEventListener('yanxu:plan-draft', open);
  }, []);

  const requestedDraft = usePlanDraftRequest((state) => state.target);
  useEffect(() => {
    if (requestedDraft?.projectId !== projectId || requestedDraft.sessionId !== sessionId) return;
    setDraft({ mode: 'create', plan: null });
    setError(null);
    usePlanDraftRequest.setState({ target: null });
  }, [requestedDraft, projectId, sessionId]);

  // AC18/22：Plan 变化由宿主的现有 session 流送一条 `plan_changed` 通知，前端只重读权威
  // DTO，不新增第二条流；轮询仅作为断线/未连接时的有界兜底（15s），不是主更新机制。
  const streamStatus = useAgentStore((state) =>
    sessionId ? state.streams[sessionId]?.status : undefined,
  );
  const lastSequence = useAgentStore((state) =>
    sessionId ? state.streams[sessionId]?.projection.lastSequence ?? 0 : 0,
  );
  const seenSequence = useRef(0);
  // 唤醒计数：Plan 控制变化写库后，后端 publish 一条**不带 sequence** 的唤醒帧。
  // 它不进 projection（进了会撞 sequence），所以单独监听。
  const planWake = useAgentStore((state) =>
    sessionId ? state.streams[sessionId]?.planWake ?? 0 : 0,
  );

  useEffect(() => {
    if (!sessionId) return;
    const events = useAgentStore.getState().streams[sessionId]?.projection.events ?? [];
    const next = planRefreshCursor(events, seenSequence.current);
    seenSequence.current = next.cursor;
    if (next.changed) void refresh();
  }, [lastSequence, sessionId, refresh]);

  useEffect(() => {
    if (!sessionId || planWake === 0) return;
    // 控制操作自己会 `await refresh()`（见 `act`），批准路径还额外有一个 800ms 的
    // 延迟重读。唤醒帧再触发一次就是**第三个并发 `refresh()`** ——
    // 先发的那个可能后返回，把 `plans` 写回旧 `control_version`，
    // 于是下一次控制请求 409 `version_conflict`
    // （`plan-authoring.spec.ts` 实测：暂停返回 409，界面停在「执行中」）。
    // 所以控制操作进行中（`busy !== null`）时跳过：那次 `act` 的 refresh 已覆盖。
    if (busy !== null) return;
    void refresh();
  }, [planWake, sessionId, refresh, busy]);

  useEffect(() => {
    seenSequence.current = 0;
  }, [sessionId]);

  const active = plans.some((plan) => ACTIVE_STATUSES.has(plan.status));
  useEffect(() => {
    if (!active || streamStatus === 'live') return;
    const timer = window.setInterval(() => void refresh(), 15_000);
    return () => window.clearInterval(timer);
  }, [active, refresh, streamStatus]);

  const act = async (key: string, action: () => Promise<void>) => {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      await action();
      await refresh();
    } catch (failure) {
      const outcome = planControlFailure(failure);
      if (outcome.notice) setNotice(outcome.notice);
      if (outcome.error) setError(outcome.error);
      if (outcome.refresh) await refresh();
    } finally {
      if (mounted.current) setBusy(null);
    }
  };

  const generateDraft = async (goal: string) => {
    if (!draft || !sessionId) return;
    setBusy('generate');
    setError(null);
    setNotice(null);
    try {
      const candidate = await draftPlan(projectId, sessionId, { goal });
      if (!mounted.current) return;
      setDraft((current) =>
        current
          ? {
              ...current,
              initial: {
                title: candidate.title,
                goal: candidate.goal,
                steps: candidate.steps.map((step, index) => ({
                  key: step.step_id ?? `step-${index + 1}`,
                  title: step.title,
                  instruction: step.instruction,
                  dependsOn: [...(step.depends_on ?? [])],
                })),
              },
            }
          : current,
      );
      setDialogKey((value) => value + 1);
      setNotice('已填入计划草案。请先检查步骤、先后顺序和完成标准，再提交。');
    } catch (failure) {
      if (mounted.current) {
        setError(failure instanceof Error ? failure.message : '助手没能拟出可用的计划草案');
      }
    } finally {
      if (mounted.current) setBusy(null);
    }
  };

  const submitDraft = async (definition: PlanDefinitionInput) => {
    if (!draft) return;
    await act('draft', async () => {
      const reissuing = draft.mode === 'edit' && draft.plan;
      const replan =
        reissuing && ['approved', 'executing', 'paused', 'replanning'].includes(draft.plan!.status);
      if (reissuing && replan) {
        // 已批准/执行过的计划：编辑 = 显式重规划，旧版本静止后发布新 revision。
        await publishPlanRevision(projectId, draft.plan!, definition, { requestId: requestId('plan-revision') });
        setNotice('已保存为新版本，请重新审阅确认。之前的批准只对旧版本有效。');
      } else {
        if (reissuing) {
          // 还没批准过的候选没有"旧版本"可替代：拒绝旧候选，再提交修订后的新候选。
          await decidePlan(projectId, draft.plan!, 'rejected', { requestId: requestId('plan-supersede') });
        }
        await createPlan(projectId, sessionId as string, definition, {
          requestId: requestId('plan-create'),
          submitForReview: true,
        });
        setNotice('已提交计划草案。请先确认步骤、先后顺序和完成标准，再批准。');
      }
      setDraft(null);
    });
  };

  if (!sessionId) return null;
  if (!capability) return null;
  if (!capability.available) {
    if (!draft) return null;
    const canEnable = capability.config_enabled && ['schema_missing', 'database_missing', 'project_not_enabled'].includes(capability.reason);
    return <section aria-label="执行计划" data-testid="plan-panel" className="mb-2 text-meta text-ink-3">
      <div role="dialog" aria-label="开启执行计划" className="rounded-card border border-line bg-surface p-3">
        <div className="flex items-center justify-between gap-2"><h3 className="text-ui font-medium text-ink">执行计划</h3><Button size="xs" variant="quiet" onClick={() => setDraft(null)} aria-label="关闭计划入口">关闭</Button></div>
        <p className="mt-2 text-ui text-ink-2">{canEnable ? '开启后可将写作任务分成几步。你审阅并批准计划后，助手才会开始工作。' : capability.reason === 'disabled' ? '暂时无法使用执行计划，你仍可以在对话和文稿中写作。' : '当前版本暂不支持执行计划，请更新应用后再试。'}</p>
        {canEnable ? <Button className="mt-2" size="xs" variant="quiet" disabled={busy !== null} onClick={() => void act('enable', async () => {
          const next = await enablePlanCapability(projectId);
          setCapability(next);
          setNotice('执行计划已开启。现在可以拟定计划草案，等你批准后才会执行。');
        })}>启用执行计划</Button> : null}
        {error ? <p role="alert" className="mt-2 text-ui text-red">{error}</p> : null}
      </div>
    </section>;
  }

  if (plans.length === 0 && !draft) return null;

  return (
    <section
      aria-label="执行计划"
      data-testid="plan-panel"
      className="mb-2 flex flex-col gap-2"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-meta text-ink-3">
          {capability.available ? '执行计划' : `执行计划当前不可用：${capability.detail || capability.reason}`}
        </span>
        <div className="flex items-center gap-1">
          {capability.available ? (
            <Button size="xs" variant="quiet" onClick={() => setDraft({ mode: 'create', plan: null })}>
              ＋ 拟定执行计划
            </Button>
          ) : capability.config_enabled ? (
            <Button
              size="xs"
              variant="quiet"
              disabled={busy !== null}
              onClick={() =>
                void act('enable', async () => {
                  const next = await enablePlanCapability(projectId);
                  setCapability(next);
                  setNotice('执行计划已开启。现在可以拟定计划草案，等你批准后才会执行。');
                })
              }
            >
              启用执行计划
            </Button>
          ) : null}
          <Button size="xs" variant="quiet" onClick={() => void refresh()}>
            刷新
          </Button>
        </div>
      </div>

      {draft ? (
        <PlanDraftDialog
          key={dialogKey}
          mode={draft.mode}
          initial={draft.initial}
          busy={busy === 'draft'}
          generating={busy === 'generate'}
          error={error}
          onCancel={() => setDraft(null)}
          onSubmit={(definition) => void submitDraft(definition)}
          onGenerate={capability?.available ? (goal) => void generateDraft(goal) : undefined}
        />
      ) : null}

      {notice ? (
        <p role="status" className="text-meta text-ink-2">
          {notice}
        </p>
      ) : null}
      {error && busy === null ? (
        <p role="alert" className="text-meta text-red">
          {error}
        </p>
      ) : null}

      {plans.map((plan, planIndex) => {
        const planSteps = steps[plan.plan_id] ?? [];
        const units = budget[plan.plan_id] ?? [];
        const approval = plan.approvals.find(
          (item) => item.decision === 'approved' && item.decision_id === plan.active_approval_id,
        );
        const approved = plan.status === 'approved' || plan.status === 'executing';
        const rejectedStep = planSteps.find((step) => step.state === 'rejected');
        const isTerminal = TERMINAL_STATUSES.has(plan.status);
        const defaultExpanded = !isTerminal || planIndex === 0;
        const isExpanded = expandedHistory[plan.plan_id] ?? defaultExpanded;
        return (
          <article
            key={plan.plan_id}
            aria-label={`执行计划：${plan.title}`}
            data-testid={`plan-card-${plan.plan_id}`}
            className="rounded-card border border-line bg-surface p-3 text-ui text-ink"
          >
            <header className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex min-w-0 flex-wrap items-baseline gap-2">
                <h3 className="text-ui font-semibold">{plan.title}</h3>
                <span className="text-meta text-ink-3">
                  第 {plan.revision} 版 · {statusText(plan.status)}
                </span>
              </div>
              {isTerminal ? (
                <Button
                  size="xs"
                  variant="quiet"
                  aria-expanded={isExpanded}
                  aria-label={`${isExpanded ? '收起' : '展开'}历史计划 ${plan.title}`}
                  onClick={() =>
                    setExpandedHistory((prev) => ({
                      ...prev,
                      [plan.plan_id]: !isExpanded,
                    }))
                  }
                >
                  {isExpanded ? '收起' : '展开'}
                </Button>
              ) : null}
            </header>
            {!isExpanded ? null : (
            <>
            <p className="mt-1 text-meta text-ink-2">{plan.goal}</p>
            <ol className="mt-2 flex flex-col gap-1" aria-label="计划步骤">
              {planSteps.map((step, index) => (
                <li key={step.step_id} className="rounded-control bg-inset px-2 py-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-ui">
                      {index + 1}. {step.title}
                      {step.depends_on.length ? (
                        <span className="ml-1 text-meta text-ink-3">（先完成{step.depends_on.map((id) => {
                          const title = planSteps.find((item) => item.step_id === id)?.title;
                          return title ? `「${title}」` : '未命名步骤';
                        }).join('、')}）</span>
                      ) : null}
                    </span>
                    <span className="text-meta text-ink-2">
                      {stepText(step.state)}
                      {step.run_status && step.state === 'claimed' ? ` · ${runStatusLabel(step.run_status)}` : ''}
                    </span>
                  </div>
                  <details className="mt-2 text-ui text-ink-2">
                    <summary className="cursor-pointer text-meta">步骤说明与完成标准</summary>
                    <p className="mt-2 whitespace-pre-wrap break-words">{plan.steps.find((definition) => definition.step_id === step.step_id)?.instruction || '此版本没有提供步骤说明，请先编辑核对。'}</p>
                    <p className="mt-2 text-meta font-medium">完成标准</p>
                    <ul className="mt-1 space-y-1 text-meta">
                      {plan.steps.find((definition) => definition.step_id === step.step_id)?.acceptance.map((criterion) => <li key={criterion.criterion_id}>
                        {criterion.verifier_id === 'plan.candidate_present' ? '已生成待审成果' : `自定义完成标准：${criterion.criterion_id}`}
                      </li>)}
                    </ul>
                    <p className="mt-2 text-meta text-ink-3">批准后会按上述步骤执行。修改文稿或进行高风险操作时，仍会单独请你确认。</p>
                  </details>
                  {step.artifact_id && sessionId ? (
                    <ArtifactViewer
                      projectId={projectId}
                      sessionId={sessionId}
                      artifactId={step.artifact_id}
                    />
                  ) : null}
                  {step.state === 'inconclusive' ? (
                    <p className="mt-1 text-meta text-ink-3">无法确认这一步是否完成。请先核对结果，避免重复操作。</p>
                  ) : null}
                  {step.material_decisions.length ? (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-meta text-ink-3">
                        这一步用了哪些来源
                      </summary>
                      <ul className="mt-1 flex flex-col gap-1 text-meta text-ink-2">
                        {step.material_decisions.map((material) => (
                          <li key={`${material.source_id}:${material.source_digest}`}>
                            {material.source_id}
                            {material.required ? '（必需）' : ''}：
                            {material.disposition === 'kept'
                              ? '已使用'
                              : `未使用（${reasonCodeLabel(material.reason_code)}）`}
                            {material.source_digest
                              ? ` · 版本 ${material.source_digest.slice(0, 18)}…`
                              : ''}
                          </li>
                        ))}
                      </ul>
                    </details>
                  ) : null}
                  {step.state === 'rejected' && step.binding_id ? (
                    <Button
                      className="mt-1"
                      size="xs"
                      variant="quiet"
                      disabled={busy !== null}
                      onClick={() =>
                        void act(`retry:${plan.plan_id}:${step.step_id}`, async () => {
                          await retryPlanStep(projectId, plan, step.step_id, step.binding_id, {
                            requestId: requestId('plan-retry'),
                          });
                          setNotice('这一步已重新开始。已用额度和截止时间不变。');
                        })
                      }
                    >
                      重试这一步
                    </Button>
                  ) : null}
                </li>
              ))}
            </ol>

            <details className="mt-2">
              <summary className="cursor-pointer text-meta text-ink-3">用量与完成标准</summary>
              <ul className="mt-1 flex flex-col gap-1 text-meta text-ink-2">
                {units.length === 0 ? <li>暂无用量记录，无法确定剩余额度。</li> : null}
                {units.map((unit) => (
                  <li key={unit.unit}>
                    {({ tokens: '模型用量（token）', model_requests: '模型请求次数', dispatches: '执行次数', cost_micros: '费用计量（微单位）' } as Record<string, string>)[unit.unit] ?? unit.unit}：已用 {unit.used === null ? '未知' : unit.used}
                    {unit.limit !== null && unit.limit !== undefined
                      ? ` / 上限 ${unit.limit}${unit.mode === 'hard' ? '（达到上限即停止）' : ''}`
                      : ' / 上限未知'}
                    {unit.reserved ? ` · 预留 ${unit.reserved}` : ''}
                    {unit.unknown ? ` · 未知 ${unit.unknown}` : ''}
                    {unit.available === null ? ' · 余额未知' : ` · 余额 ${unit.available}`}
                  </li>
                ))}
                <li>
                  批准记录：{approval ? `${approval.decision_id}（第 ${approval.revision} 版）` : '当前没有有效批准'}
                </li>
                <li>每一步都要先检查成果，符合完成标准后才会继续。</li>
              </ul>
            </details>

            <div className="mt-2 flex flex-wrap items-center gap-1">
              {plan.status === 'draft' || plan.status === 'reviewing' ? (
                <>
                  <Button
                    size="sm"
                    variant="quiet"
                    onClick={() =>
                      setDraft({
                        mode: 'edit',
                        plan,
                        initial: definitionFromView(plan),
                      })
                    }
                  >
                    编辑计划
                  </Button>
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`reject:${plan.plan_id}`, async () => {
                        await decidePlan(projectId, plan, 'rejected', { requestId: requestId('plan-reject') });
                        setNotice('已拒绝这个版本，不会开始其中的任何步骤。');
                      })
                    }
                  >
                    拒绝计划
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`approve:${plan.plan_id}`, async () => {
                        const approved = await decidePlan(projectId, plan, 'approved', {
                          requestId: requestId('plan-approve'),
                        });
                        try {
                          const result = await executePlan(projectId, approved.plan_id);
                          setNotice(
                            result.scheduled
                              ? '已批准此版本。助手会按计划顺序开始工作，你可以在这里查看进度。'
                              : '已批准此版本。计划已在执行，没有重复启动。',
                          );
                        } catch (failure) {
                          setNotice(
                            `已批准此版本，但执行没有启动：${
                              failure instanceof Error ? failure.message : '原因未知'
                            }`,
                          );
                        }
                        // 执行是异步的：稍后再读一次，让作者看到"暂停 + 原因"这类真实事实。
                        if (refreshTimerRef.current !== null) {
                          window.clearTimeout(refreshTimerRef.current);
                        }
                        refreshTimerRef.current = window.setTimeout(() => {
                          refreshTimerRef.current = null;
                          void refresh();
                        }, 800);
                      })
                    }
                  >
                    批准并执行此版本
                  </Button>
                </>
              ) : null}

              {approved ? (
                <>
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`pause:${plan.plan_id}`, async () => {
                        // 用**服务端最新**版本，不是渲染时捕获的那个：批准/执行是异步的，
                        // 服务端版本可能已经前进（实测：批准后 800ms 才重读，作者可能立刻点暂停），
                        // 闭包里的 `plan.control_version` 会 409 `version_conflict`。
                        await controlPlan(projectId, await readPlan(projectId, plan.plan_id), 'pause', {
                          requestId: requestId('plan-pause'),
                          reason: 'author_paused',
                        });
                        setNotice('已暂停，不再开始新步骤。正在进行的步骤仍会显示最新进度。');
                      })
                    }
                  >
                    暂停
                  </Button>
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`cancel:${plan.plan_id}`, async () => {
                        await controlPlan(projectId, await readPlan(projectId, plan.plan_id), 'cancel', {
                          requestId: requestId('plan-cancel'),
                          reason: 'author_cancelled',
                        });
                        setNotice('已申请取消。正在进行或结果未明的步骤仍会显示，直到确认结果。');
                      })
                    }
                  >
                    取消
                  </Button>
                  {approval ? (
                    <Button
                      size="sm"
                      variant="quiet"
                      disabled={busy !== null}
                      onClick={() =>
                        void act(`revoke:${plan.plan_id}`, async () => {
                          await revokePlan(projectId, plan, approval.decision_id, {
                            requestId: requestId('plan-revoke'),
                            reason: 'author_revoked',
                          });
                          setNotice('已撤销批准，不会开始新的步骤。');
                        })
                      }
                    >
                      撤销批准
                    </Button>
                  ) : null}
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`execute:${plan.plan_id}`, async () => {
                        const result = await executePlan(projectId, plan.plan_id);
                        setNotice(result.scheduled ? '已请求继续执行。' : '计划已在执行，没有重复启动。');
                      })
                    }
                  >
                    继续执行
                  </Button>
                </>
              ) : null}

              {plan.status === 'paused' ? (
                <>
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`resume:${plan.plan_id}`, async () => {
                        await controlPlan(projectId, await readPlan(projectId, plan.plan_id), 'resume', { requestId: requestId('plan-resume') });
                        setNotice('已恢复；需要重新批准时请按提示审阅新版本。');
                      })
                    }
                  >
                    恢复
                  </Button>
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`replan:${plan.plan_id}`, async () => {
                        await controlPlan(projectId, plan, 'replan', {
                          requestId: requestId('plan-replan'),
                          reason: 'author_replan',
                        });
                        setNotice('已请求重新规划。等当前版本停止执行后，就能查看新版本。');
                      })
                    }
                  >
                    重新规划
                  </Button>
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(`cancel:${plan.plan_id}`, async () => {
                        await controlPlan(projectId, await readPlan(projectId, plan.plan_id), 'cancel', {
                          requestId: requestId('plan-cancel'),
                          reason: 'author_cancelled',
                        });
                        setNotice('已申请取消。正在进行或结果未明的步骤仍会显示，直到确认结果。');
                      })
                    }
                  >
                    取消
                  </Button>
                </>
              ) : null}

              {plan.status === 'replanning' ? (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() =>
                    setDraft({ mode: 'edit', plan, initial: definitionFromView(plan) })
                  }
                >
                  拟定新版本
                </Button>
              ) : null}

              {rejectedStep ? (
                <Button
                  size="sm"
                  variant="quiet"
                  onClick={() =>
                    setDraft({ mode: 'edit', plan, initial: definitionFromView(plan) })
                  }
                >
                  修改计划
                </Button>
              ) : null}
            </div>
            </>
            )}
          </article>
        );
      })}
    </section>
  );
}
