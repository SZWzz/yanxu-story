import { candidateApplyResultOf, isStoryEntityRow } from '../../../services/materialCandidateParsing';
import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import {
  fetchMaterialCandidates, fetchMaterialOperation, fetchMaterialFields,
  type MaterialCandidateRow, type MaterialWriteResult,
} from '../../../services/storyMaterials';

export type CandidateDecision = {
  proposalId: string;
  selectedPaths: string[];
} & (
  | { action: '采用'; operationId: string; previewHash: string }
  | { action: '拒绝' }
  | { action: '建字段'; typeKey: string }
);

// 只留标识、选择范围和版本指纹，不缓存候选内容或资料值。
const fallback = new Map<string, CandidateDecision>();
export const decisionKey = (project: string, entity: string) =>
  'storyide.material-decision.v1:' + JSON.stringify([project, entity]);

export function readDecision(key: string): CandidateDecision | null {
  try {
    const stored = sessionStorage.getItem(key);
    if (!stored) return fallback.get(key) ?? null;
    const data = JSON.parse(stored);
    if (typeof data?.proposalId !== 'string' || !Array.isArray(data.selectedPaths)
      || data.selectedPaths.some((path: unknown) => typeof path !== 'string')) return null;
    if (data.action === '采用' && typeof data.operationId === 'string' && typeof data.previewHash === 'string') return data;
    if (data.action === '建字段' && typeof data.typeKey === 'string') return data;
    if (data.action === '拒绝') return data;
  } catch { return fallback.get(key) ?? null; }
  return null;
}

export function storeDecision(key: string, pending: CandidateDecision | null) {
  fallback.delete(key);
  try {
    if (pending) sessionStorage.setItem(key, JSON.stringify(pending));
    else sessionStorage.removeItem(key);
  } catch {
    if (pending) fallback.set(key, pending);
  }
}

export async function sendDecision<T>(
  key: string, decision: CandidateDecision, send: () => Promise<MaterialWriteResult<T>>,
): Promise<MaterialWriteResult<T>> {
  storeDecision(key, decision);
  try {
    const result = await send();
    if (result.kind === 'unknown-outcome') return result;
    if (result.kind === 'failed' && result.detail === 'invalid-response') {
      return { kind: 'unknown-outcome', detail: result.detail };
    }
    storeDecision(key, null);
    return result;
  } catch {
    return { kind: 'unknown-outcome', detail: 'interrupted' };
  }
}

export async function sharedFieldNames(projectId: string, typeKey: string) {
  try {
    const fields = await fetchMaterialFields(projectId, typeKey);
    if (fields.kind !== 'ok') return null;
    return fields.value.filter((field) =>
      field.type_key === typeKey && field.active && field.owner_entity_id === null,
    ).map((field) => field.label);
  } catch {
    return null;
  }
}

type CheckedDecision =
  | { ok: false; message: string }
  | { ok: true; entity: StoryEntityRow; rows: MaterialCandidateRow[]; message: string; names: string[] | null };

const failure = { ok: false, message: '核对失败，请稍后再核对。' } as const;

export async function checkDecision(
  projectId: string, entityId: string, decision: CandidateDecision,
): Promise<CheckedDecision> {
  let message = '已重新读取资料和待处理候选，请核对最新内容。';
  let names: string[] | null = null;
  try {
    if (decision.action === '采用') {
      const reply = await fetchMaterialOperation(projectId, decision.operationId);
      if (reply.kind === 'ok') {
        const receipt = reply.value;
        if (receipt.operation_id !== decision.operationId || receipt.kind !== 'material_candidate_apply') return failure;
        if (receipt.status !== 'completed') {
          return { ok: false, message: receipt.status === 'running' ? '仍在处理，请稍后再核对。' : '操作尚无确定结果，请稍后再核对。' };
        }
        if (!candidateApplyResultOf(receipt.result, projectId, decision.proposalId, { ...decision, entityId })) return failure;
        message = '已核对，本次所选属性已采用。';
      } else if (reply.kind !== 'not-found') return failure;
    } else if (decision.action === '建字段') {
      names = await sharedFieldNames(projectId, decision.typeKey);
      if (!names) return failure;
      message = '已重新读取字段列表，请在扩展属性中核对。';
    }
    // 完成回执中的快照可能已被后续编辑取代，面板只用当前资料。
    const [latest, rows] = await Promise.all([
      fetchEntity(projectId, entityId), fetchMaterialCandidates(projectId, entityId),
    ]);
    if (latest.kind !== 'ok' || !isStoryEntityRow(latest.entity) || latest.entity.project_id !== projectId
      || latest.entity.id !== entityId || rows.kind !== 'ok') return failure;
    return { ok: true, entity: latest.entity, rows: rows.value, message, names };
  } catch {
    return failure;
  }
}
