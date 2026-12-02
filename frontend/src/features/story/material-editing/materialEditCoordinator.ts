import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

/**
 * 编辑区协调器（AM03）：**同一时间只有一个“新开的”编辑区**，其余区继续可读。
 *
 * 协调器本身不做 HTTP，也不认识哪个字段属于谁；它只回答三件事：
 * 现在能不能开这个区、还有没有脏输入、离开时作者选了什么（`save|keep|discard|cancel`）。
 * 真正的保存/留草稿/丢草稿由 UI 通过 bridge 注册进来，所以 `unknown` 结果由调用方决定
 * “只读取核对、不重发”，协调器自己不会重试。
 */

export interface MaterialSectionKey {
  projectId: string;
  entityId: string;
  sectionId: string;
}

export type MaterialLeaveChoice = 'save' | 'keep' | 'discard' | 'cancel';

export type MaterialLeaveReason =
  | 'switch-section'
  | 'switch-entity'
  | 'switch-project'
  | 'switch-workspace'
  | 'close-detail'
  | 'delete-entity';

export type SectionClaimResult = 'granted' | 'already-active' | 'blocked';

export type MaterialSaveOutcome = 'saved' | 'failed' | 'unknown';

/** 留草稿的结果：留不下（太大/太多/存储坏了）就不能算离开。 */
export type MaterialKeepOutcome = 'kept' | 'too-large' | 'too-many' | 'failed';

export interface MaterialEditorBridge {
  /** 保存这次输入并（成功时）清掉自己的草稿；`unknown` 表示结果未知，得先核对。 */
  save(key: MaterialSectionKey): Promise<MaterialSaveOutcome>;
  /** 把输入留成项目草稿后离开；留不下时必须如实返回，不能假称已保留。 */
  keep(key: MaterialSectionKey): MaterialKeepOutcome;
  /** 丢弃输入与它的草稿。 */
  discard(key: MaterialSectionKey): void;
}

let active: MaterialSectionKey | null = null;
const dirtySections = new Set<string>();
const listeners = new Set<() => void>();
let bridge: MaterialEditorBridge | null = null;
let leavePrompt: ((reason: MaterialLeaveReason) => Promise<MaterialLeaveChoice>) | null = null;

export function sectionKeyOf(key: MaterialSectionKey): string {
  return `${key.projectId}\u0000${key.entityId}\u0000${key.sectionId}`;
}

function notify(): void {
  for (const listener of [...listeners]) listener();
}

function sameSection(left: MaterialSectionKey | null, right: MaterialSectionKey): boolean {
  return left !== null && sectionKeyOf(left) === sectionKeyOf(right);
}

function setActive(next: MaterialSectionKey | null): void {
  active = next === null ? null : { ...next };
  notify();
}

export function openSection(key: MaterialSectionKey): SectionClaimResult {
  if (active !== null) {
    if (sameSection(active, key)) return 'already-active';
    // 只有**脏**的编辑区才拦人；干净的那一个随时可以让位，别的区照常可读。
    if (dirtySections.has(sectionKeyOf(active))) return 'blocked';
  }
  setActive(key);
  return 'granted';
}

export function closeSection(key: MaterialSectionKey): void {
  if (!sameSection(active, key)) return;
  dirtySections.delete(sectionKeyOf(key));
  setActive(null);
}

export function activeSection(): MaterialSectionKey | null {
  return active === null ? null : { ...active };
}

export function isSectionDirty(key: MaterialSectionKey): boolean {
  return dirtySections.has(sectionKeyOf(key));
}

/** 当前有没有“正在编辑且未保存”的区；跨工作面导航在卸载前用这一个判据。 */
export function hasDirtyActiveSection(): boolean {
  return active !== null && dirtySections.has(sectionKeyOf(active));
}

/** 编辑区把“还有没有未保存输入”报进来；协调器只认这一处说法。 */
export function acknowledgeDirty(key: MaterialSectionKey, dirty: boolean): void {
  const sectionKey = sectionKeyOf(key);
  const had = dirtySections.has(sectionKey);
  if (dirty) dirtySections.add(sectionKey);
  else dirtySections.delete(sectionKey);
  if (had !== dirty) notify();
}

export function setEditorBridge(next: MaterialEditorBridge | null): void {
  bridge = next;
}

/**
 * 每个挂着的编辑区自己登记一份「怎么保存/留草稿/丢草稿」，离开时按**当前激活区**查表。
 * 比“全局面板只留一份 bridge”稳：谁在前台谁自己说了算，卸载时自己摘掉。
 */
const sectionBridges = new Map<string, MaterialEditorBridge>();

export function registerSectionBridge(key: MaterialSectionKey, next: MaterialEditorBridge): () => void {
  const sectionKey = sectionKeyOf(key);
  sectionBridges.set(sectionKey, next);
  return () => {
    if (sectionBridges.get(sectionKey) === next) sectionBridges.delete(sectionKey);
  };
}

function bridgeFor(key: MaterialSectionKey): MaterialEditorBridge | null {
  return sectionBridges.get(sectionKeyOf(key)) ?? bridge;
}

export function setLeavePrompt(
  next: ((reason: MaterialLeaveReason) => Promise<MaterialLeaveChoice>) | null,
): void {
  leavePrompt = next;
}

/**
 * 离开前问一次。编辑区干净（或本来就没有）时不打扰作者，直接给最省事的 `keep`；
 * 真的没有对话框可用时返回最保守的 `cancel`——绝不替作者决定丢字。
 */
export async function requestLeave(reason: MaterialLeaveReason): Promise<MaterialLeaveChoice> {
  if (active === null || !dirtySections.has(sectionKeyOf(active))) return 'keep';
  if (leavePrompt === null) return 'cancel';
  return leavePrompt(reason);
}

/** 落实作者的选择；返回“是否真的离开了”。`unknown` 与失败都不重发、也不离开。 */
export async function applyLeaveChoice(choice: MaterialLeaveChoice): Promise<boolean> {
  const current = active;
  if (current === null) return true;
  if (choice === 'cancel') return false;

  const isDirty = dirtySections.has(sectionKeyOf(current));
  if (!isDirty) {
    // 没有未保存输入：不需要保存/留草稿，直接让位。
    setActive(null);
    return true;
  }

  if (choice === 'save') {
    const outcome = bridgeFor(current) === null ? 'failed' : await (bridgeFor(current) as MaterialEditorBridge).save(current);
    if (outcome !== 'saved') return false;
    dirtySections.delete(sectionKeyOf(current));
    setActive(null);
    return true;
  }

  if (choice === 'keep') {
    const outcome = bridgeFor(current)?.keep(current) ?? 'failed';
    if (outcome !== 'kept') return false;
  } else {
    bridgeFor(current)?.discard(current);
  }
  dirtySections.delete(sectionKeyOf(current));
  setActive(null);
  return true;
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** 编辑区把一个真实存在的区登记进来：报脏、当后台，并以协调器为准决定能不能进编辑态。 */
export function useMaterialEditSection({
  projectId,
  entityId,
  sectionId,
  dirty,
  save,
  keep,
  discard,
}: {
  projectId: string;
  entityId: string;
  sectionId: string;
  /** 这个区现在还有没有未保存输入。 */
  dirty: boolean;
  save: () => Promise<MaterialSaveOutcome>;
  keep?: () => MaterialKeepOutcome;
  discard?: () => void;
}): {
  /** 协调器现在把这一区当成当前编辑区。 */
  isActive: boolean;
  /** 进入编辑；被别的脏区挡住时先问作者，作者不离开就回 `blocked`。未挡住时同步返回。 */
  enter: () => SectionClaimResult | Promise<SectionClaimResult>;
  /** 结束编辑并让位。 */
  leave: () => void;
} {
  const key = useMemo<MaterialSectionKey>(
    () => ({ projectId, entityId, sectionId }),
    [projectId, entityId, sectionId],
  );
  const keyString = sectionKeyOf(key);
  const handlers = useRef({ save, keep, discard });
  handlers.current = { save, keep, discard };
  const [, refresh] = useState(0);

  useEffect(() => subscribe(() => refresh((value) => value + 1)), []);

  useEffect(() => {
    acknowledgeDirty(key, dirty);
  }, [key, dirty]);

  useEffect(() => {
    const unregister = registerSectionBridge(key, {
      save: () => handlers.current.save(),
      keep: () => handlers.current.keep?.() ?? 'failed',
      discard: () => handlers.current.discard?.(),
    });
    return () => {
      unregister();
      // 这个编辑区没了（换了资料/换了项目），不能还把激活位占着。
      if (sameSection(activeSection(), key)) closeSection(key);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyString 已经把这几个字段钉住了
  }, [keyString]);

  const enter = useCallback((): SectionClaimResult | Promise<SectionClaimResult> => {
    const claim = openSection(key);
    // 常见的“没人挡着”这条路必须保持同步：否则每点一下「编辑」都要多等一个微任务。
    if (claim !== 'blocked') return claim;
    return (async () => {
      const choice = await requestLeave('switch-section');
      const left = await applyLeaveChoice(choice);
      return left ? openSection(key) : 'blocked';
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyString 已经把这几个字段钉住了
  }, [keyString]);

  const leave = useCallback(() => {
    closeSection(key);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyString 已经把这几个字段钉住了
  }, [keyString]);

  return { isActive: sameSection(activeSection(), key), enter, leave };
}

/** 只给测试用：把激活区、脏状态与两个回调清回初始状态。 */
export function __resetMaterialEditCoordinatorForTests(): void {
  active = null;
  dirtySections.clear();
  listeners.clear();
  bridge = null;
  leavePrompt = null;
  sectionBridges.clear();
}
