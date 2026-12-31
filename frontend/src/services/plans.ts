import { authorErrorDetail } from '../lib/authorLabels';
/**
 * 执行计划的浏览器合同（HUP-08/09）：只提交受限字段，身份与执行边界由服务端分配。
 *
 * 这一层不推导执行权：`available` 与每张卡上的 `status`/`step.state` 都来自服务端 DTO。
 * Plan 批准与文稿/工具的具体批准是两种事实，这里不会把任何一个包装成另一个。
 */

export interface PlanCapability {
  project_id: string;
  available: boolean;
  reason: string;
  code: string;
  config_enabled: boolean;
  control_schema_version: number | null;
  detail: string;
}

export interface PlanStepInput {
  step_id?: string;
  title: string;
  instruction: string;
  depends_on?: string[];
}

export interface PlanDefinitionInput {
  title: string;
  goal: string;
  steps: PlanStepInput[];
}

export interface PlanStepApprovalView {
  interaction_id: string;
  tool_call_id: string;
  tool_name: string;
  kind: string;
  preview: Record<string, unknown>;
}

export interface PlanStepView {
  step_id: string;
  title: string;
  depends_on: string[];
  state: string;
  reason_code: string;
  binding_status: string;
  binding_id: string;
  run_id: string;
  run_status: string;
  artifact_id: string;
  evidence_refs: string[];
  material_decisions: Array<{
    source_id: string;
    required: boolean;
    disposition: string;
    reason_code: string;
    source_digest: string;
    rendered_bytes: number;
  }>;
  /** AC20：这一步挂起的具体工具审批（计划批准不替代它）。 */
  pending_approvals?: PlanStepApprovalView[];
}

export interface PlanApprovalView {
  decision_id: string;
  decision: string;
  revision: number;
  definition_digest: string;
  expires_at_ms: number | null;
}

export interface PlanView {
  plan_id: string;
  session_id: string;
  revision: number;
  control_version: number;
  status: string;
  definition_digest: string;
  active_approval_id: string | null;
  title: string;
  goal: string;
  steps: Array<{
    step_id: string;
    title: string;
    instruction: string;
    depends_on: string[];
    acceptance: Array<{
      criterion_id: string;
      verifier_id: string;
      verifier_version: string;
      config?: Record<string, unknown>;
    }>;
  }>;
  approvals: PlanApprovalView[];
  revocations: Array<{ decision_id: string; reason: string }>;
}

export interface PlanSummary {
  plan_id: string;
  session_id: string;
  revision: number;
  control_version: number;
  status: string;
  title: string;
  goal: string;
  step_count: number;
  updated_at: number;
}

export class PlanApiError extends Error {
  code: string;
  status: number;
  constructor(message: string, code: string, status: number) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

/** 控制请求的等待上限：超时不是“失败”，而是“结果未知”，界面必须按服务端事实重读。 */
export const PLAN_CONTROL_TIMEOUT_MS = 15_000;

async function request<T>(
  path: string,
  init?: RequestInit,
  timeoutMs = PLAN_CONTROL_TIMEOUT_MS,
): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      signal: controller.signal,
      headers: {
        'content-type': 'application/json',
        ...(init?.headers as Record<string, string> | undefined),
      },
    });
  } catch (failure) {
    if (controller.signal.aborted) {
      // 请求可能已经在服务端生效；迟到的响应不再回写界面，交给刷新后的 DTO。
      throw new PlanApiError(
        '操作超时，结果未知。请刷新后核对计划状态。',
        'plan_control_timeout',
        0,
      );
    }
    throw failure;
  } finally {
    clearTimeout(timer);
  }
  const text = await response.text();
  // 服务端答什么形状由调用方声明；这里只负责"解析失败不抛"，所以先落到 unknown，
  // 读错误字段时再窄化。用 `any` 会让 `body?.detail` 的拼写错误静默通过。
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!response.ok) {
    const record = (body !== null && typeof body === 'object' ? body : {}) as Record<string, unknown>;
    const detail = (record.detail !== null && typeof record.detail === 'object' ? record.detail : {}) as Record<string, unknown>;
    throw new PlanApiError(
      String(detail.message || record.message || `计划请求失败（${authorErrorDetail(`http_${response.status}`)}）`),
      String(detail.code || 'plan_request_failed'),
      response.status,
    );
  }
  return body as T;
}

const base = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/agent/plans`;

export async function getPlanCapability(projectId: string): Promise<PlanCapability> {
  const body = await request<{ capability: PlanCapability }>(`${base(projectId)}/capability`);
  return body.capability;
}

export async function enablePlanCapability(projectId: string): Promise<PlanCapability> {
  const body = await request<{ capability: PlanCapability }>(`${base(projectId)}/enable`, {
    method: 'POST',
  });
  return body.capability;
}

export async function listPlans(
  projectId: string,
  sessionId: string,
  limit = 20,
): Promise<PlanSummary[]> {
  const query = new URLSearchParams({ session_id: sessionId, limit: String(limit) });
  const body = await request<{ plans: PlanSummary[] }>(`${base(projectId)}?${query}`);
  return body.plans;
}

export async function readPlan(projectId: string, planId: string): Promise<PlanView> {
  const body = await request<{ plan: PlanView }>(`${base(projectId)}/${planId}`);
  return body.plan;
}

export async function readPlanSteps(
  projectId: string,
  planId: string,
): Promise<PlanStepView[]> {
  const body = await request<{ steps: PlanStepView[] }>(`${base(projectId)}/${planId}/steps`);
  return body.steps;
}

export interface PlanBudgetView {
  unit: string;
  limit: number | null;
  mode?: string;
  used: number | null;
  reserved: number | null;
  unknown: number | null;
  available: number | null;
}

export async function readPlanBudget(
  projectId: string,
  planId: string,
): Promise<PlanBudgetView[]> {
  const body = await request<{
    units?: Array<{
      unit: string;
      limit?: number | null;
      mode?: string;
      used?: number | null;
      reserved?: number | null;
      unknown?: number | null;
      available?: number | null;
      unreadable?: string;
    }>;
    open_reservations?: Array<{ unit: string; amount?: number | null; state?: string }>;
  }>(`${base(projectId)}/${planId}/budget`);
  const reserved = new Map<string, number>();
  for (const row of body.open_reservations ?? []) {
    if (row.unit) reserved.set(row.unit, (reserved.get(row.unit) ?? 0) + Number(row.amount ?? 0));
  }
  return (body.units ?? []).map((row) => ({
    unit: row.unit,
    limit: row.unreadable ? null : row.limit ?? null,
    mode: row.mode,
    used: row.unreadable ? null : row.used ?? 0,
    reserved: row.unreadable ? null : row.reserved ?? reserved.get(row.unit) ?? 0,
    unknown: row.unreadable ? null : row.unknown ?? 0,
    available: row.unreadable ? null : row.available ?? null,
  }));
}

export async function draftPlan(
  projectId: string,
  sessionId: string,
  input: { goal: string; title?: string; maxSteps?: number },
): Promise<PlanDefinitionInput> {
  const body = await request<{
    candidate: {
      title: string;
      goal: string;
      steps: Array<{ step_id: string; title: string; instruction: string; depends_on: string[] }>;
    };
  }>(`${base(projectId)}/draft`, {
    method: 'POST',
    body: JSON.stringify({
      session_id: sessionId,
      goal: input.goal,
      title: input.title ?? '',
      max_steps: input.maxSteps ?? 8,
    }),
  });
  return {
    title: body.candidate.title,
    goal: body.candidate.goal,
    steps: body.candidate.steps.map((step) => ({
      step_id: step.step_id,
      title: step.title,
      instruction: step.instruction,
      depends_on: step.depends_on ?? [],
    })),
  };
}

export async function createPlan(
  projectId: string,
  sessionId: string,
  definition: PlanDefinitionInput,
  options: { requestId: string; submitForReview?: boolean },
): Promise<PlanView> {
  const body = await request<{ plan: PlanView }>(base(projectId), {
    method: 'POST',
    body: JSON.stringify({
      session_id: sessionId,
      title: definition.title,
      goal: definition.goal,
      steps: definition.steps.map((step) => ({
        step_id: step.step_id,
        title: step.title,
        instruction: step.instruction,
        depends_on: step.depends_on ?? [],
        acceptance: [
          {
            criterion_id: 'candidate_present',
            verifier_id: 'plan.candidate_present',
            verifier_version: '1',
          },
        ],
      })),
      request_id: options.requestId,
      submit_for_review: options.submitForReview ?? false,
    }),
  });
  return body.plan;
}

export async function publishPlanRevision(
  projectId: string,
  plan: PlanView,
  definition: PlanDefinitionInput,
  options: { requestId: string },
): Promise<PlanView> {
  const body = await request<{ plan: PlanView }>(`${base(projectId)}/${plan.plan_id}/revision`, {
    method: 'POST',
    body: JSON.stringify({
      title: definition.title,
      goal: definition.goal,
      steps: definition.steps,
      expected_control_version: plan.control_version,
      request_id: options.requestId,
      reason: 'author_edit',
    }),
  });
  return body.plan;
}

type Decision = 'approved' | 'rejected';

export async function decidePlan(
  projectId: string,
  plan: PlanView,
  decision: Decision,
  options: { requestId: string },
): Promise<PlanView> {
  const body = await request<{ plan: PlanView; dispatch?: { scheduled: boolean } }>(
    `${base(projectId)}/${plan.plan_id}/${decision === 'approved' ? 'approve' : 'reject'}`,
    {
      method: 'POST',
      body: JSON.stringify({
        decision_id: `${decision}:${plan.plan_id}:${plan.control_version}:${options.requestId}`,
        expected_control_version: plan.control_version,
        request_id: options.requestId,
        approval_policy_version: '1',
      }),
    },
  );
  return body.plan;
}

export async function revokePlan(
  projectId: string,
  plan: PlanView,
  approvalId: string,
  options: { requestId: string; reason: string },
): Promise<PlanView> {
  const body = await request<{ plan: PlanView }>(`${base(projectId)}/${plan.plan_id}/revoke`, {
    method: 'POST',
    body: JSON.stringify({
      decision_id: approvalId,
      expected_control_version: plan.control_version,
      request_id: options.requestId,
      reason: options.reason,
    }),
  });
  return body.plan;
}

export async function controlPlan(
  projectId: string,
  plan: PlanView,
  action: 'pause' | 'resume' | 'cancel' | 'replan',
  options: { requestId: string; reason?: string },
): Promise<PlanView> {
  const body = await request<{ plan: PlanView }>(
    `${base(projectId)}/${plan.plan_id}/${action}`,
    {
      method: 'POST',
      body: JSON.stringify({
        expected_control_version: plan.control_version,
        request_id: options.requestId,
        reason: options.reason ?? '',
      }),
    },
  );
  return body.plan;
}

export async function executePlan(
  projectId: string,
  planId: string,
): Promise<{ scheduled: boolean }> {
  return request<{ scheduled: boolean }>(`${base(projectId)}/${planId}/execute`, {
    method: 'POST',
  });
}

export async function resolvePlanStepInteraction(
  projectId: string,
  planId: string,
  stepId: string,
  options: { approved: boolean; interactionId: string; toolCallId?: string; reason?: string },
): Promise<void> {
  await request(`${base(projectId)}/${planId}/steps/${stepId}/interaction`, {
    method: 'POST',
    body: JSON.stringify({
      approved: options.approved,
      interaction_id: options.interactionId,
      tool_call_id: options.toolCallId ?? '',
      reason: options.reason ?? '',
    }),
  });
}

export async function retryPlanStep(
  projectId: string,
  plan: PlanView,
  stepId: string,
  bindingId: string,
  options: { requestId: string },
): Promise<void> {
  await request(`${base(projectId)}/${plan.plan_id}/steps/${stepId}/retry`, {
    method: 'POST',
    body: JSON.stringify({
      retries_binding_id: bindingId,
      expected_control_version: plan.control_version,
      request_id: options.requestId,
      holder: 'author',
    }),
  });
}
