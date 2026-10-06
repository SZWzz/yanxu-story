import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  __resetMaterialEditCoordinatorForTests,
  acknowledgeDirty,
  activeSection,
  applyLeaveChoice,
  closeSection,
  openSection,
  requestLeave,
  setEditorBridge,
  setLeavePrompt,
  subscribe,
  type MaterialEditorBridge,
  type MaterialLeaveChoice,
  type MaterialSaveOutcome,
  type MaterialSectionKey,
} from './materialEditCoordinator';

const A: MaterialSectionKey = { projectId: 'alpha', entityId: 'ent1', sectionId: 'profile' };
const B: MaterialSectionKey = { projectId: 'alpha', entityId: 'ent1', sectionId: 'summary' };
const OTHER_ENTITY: MaterialSectionKey = { projectId: 'alpha', entityId: 'ent2', sectionId: 'profile' };

function bridge(over: Partial<MaterialEditorBridge> = {}): MaterialEditorBridge {
  return {
    save: vi.fn(async () => 'saved' as const),
    keep: vi.fn(() => 'kept' as const),
    discard: vi.fn(),
    ...over,
  };
}

beforeEach(() => {
  __resetMaterialEditCoordinatorForTests();
});

describe('编辑区协调器：只有新开的那个区是独占的', () => {
  it('没有别的编辑区时直接放行', () => {
    expect(openSection(A)).toBe('granted');
    expect(activeSection()).toEqual(A);
    expect(openSection(A)).toBe('already-active');
  });

  it('别的区干净时可以换过去读/编辑', () => {
    openSection(A);
    acknowledgeDirty(A, false);

    expect(openSection(B)).toBe('granted');
    expect(activeSection()).toEqual(B);
  });

  it('别的区脏的时候不放行，先让作者处理；处理完再开', async () => {
    openSection(A);
    acknowledgeDirty(A, true);

    expect(openSection(B)).toBe('blocked');
    expect(activeSection()).toEqual(A);

    setLeavePrompt(async () => 'discard');
    expect(await requestLeave('switch-section')).toBe('discard');
    expect(await applyLeaveChoice('discard')).toBe(true);
    expect(openSection(B)).toBe('granted');
  });

  it('订阅者在激活/脏状态变化时被通知', () => {
    const listener = vi.fn();
    const unsubscribe = subscribe(listener);

    openSection(A);
    acknowledgeDirty(A, true);
    closeSection(A);
    unsubscribe();
    openSection(OTHER_ENTITY);

    expect(listener).toHaveBeenCalledTimes(3);
  });
});

describe('编辑区协调器：离开选择', () => {
  it('没有脏输入就不打扰作者，直接按「保留」继续', async () => {
    openSection(A);
    acknowledgeDirty(A, false);
    const prompt = vi.fn(async (): Promise<MaterialLeaveChoice> => 'cancel');
    setLeavePrompt(prompt);

    expect(await requestLeave('switch-entity')).toBe('keep');
    expect(prompt).not.toHaveBeenCalled();
  });

  it('脏输入时把作者选的四档原样返回', async () => {
    openSection(A);
    acknowledgeDirty(A, true);
    for (const choice of ['save', 'keep', 'discard', 'cancel'] as const) {
      setLeavePrompt(async () => choice);
      expect(await requestLeave('close-detail')).toBe(choice);
    }
  });

  it('没有对话框可用时按最保守的「取消」处理，不替作者丢输入', async () => {
    openSection(A);
    acknowledgeDirty(A, true);

    expect(await requestLeave('switch-project')).toBe('cancel');
  });

  it('选「保存」时真的保存一次；结果未知就留在原地且不重发', async () => {
    const save = vi.fn(async (): Promise<MaterialSaveOutcome> => 'unknown');
    setEditorBridge(bridge({ save }));
    openSection(A);
    acknowledgeDirty(A, true);

    expect(await applyLeaveChoice('save')).toBe(false);
    expect(save).toHaveBeenCalledTimes(1);
    expect(activeSection()).toEqual(A);

    save.mockResolvedValueOnce('saved');
    expect(await applyLeaveChoice('save')).toBe(true);
    expect(save).toHaveBeenCalledTimes(2);
    expect(activeSection()).toBeNull();
  });

  it('选「保留」把输入留成草稿，「放弃」丢掉它，「取消」什么都不做', async () => {
    const keep = vi.fn(() => 'kept' as const);
    const discard = vi.fn();
    setEditorBridge(bridge({ keep, discard }));

    openSection(A);
    acknowledgeDirty(A, true);
    expect(await applyLeaveChoice('keep')).toBe(true);
    expect(keep).toHaveBeenCalledWith(A);
    expect(discard).not.toHaveBeenCalled();
    expect(activeSection()).toBeNull();

    openSection(B);
    acknowledgeDirty(B, true);
    expect(await applyLeaveChoice('cancel')).toBe(false);
    expect(activeSection()).toEqual(B);
    expect(keep).toHaveBeenCalledTimes(1);

    expect(await applyLeaveChoice('discard')).toBe(true);
    expect(discard).toHaveBeenCalledWith(B);
    expect(activeSection()).toBeNull();
  });

  it('留不下草稿就不算离开（不虚报已保留）', async () => {
    const keep = vi.fn(() => 'too-large' as const);
    setEditorBridge(bridge({ keep }));

    openSection(A);
    acknowledgeDirty(A, true);

    expect(await applyLeaveChoice('keep')).toBe(false);
    expect(keep).toHaveBeenCalledWith(A);
    expect(activeSection()).toEqual(A);
  });
});
