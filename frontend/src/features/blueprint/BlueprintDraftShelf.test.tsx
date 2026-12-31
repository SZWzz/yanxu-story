import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../services/version', () => ({ fetchPendingProposals: vi.fn(async () => ({ kind: 'ok', proposals: [] })) }));

vi.mock('./services', async (original) => ({
  ...await original<typeof import('./services')>(),
  fetchBlueprintDrafts: vi.fn(),
  fetchBlueprintDraft: vi.fn(),
  fetchBlueprintOperation: vi.fn(),
  saveBlueprintDraft: vi.fn(),
  adoptBlueprintDraft: vi.fn(),
}));
vi.mock('../../services/story', async (original) => ({
  ...await original<typeof import('../../services/story')>(),
  fetchThreads: vi.fn(async () => ({ kind: 'ok', threads: [] })),
}));

import { BlueprintEditor } from './BlueprintEditor';
import { recoveryStore } from '../../services/recovery';
import { useBlueprintStore } from './state';
import { blueprintEditorIdentity, loadEditorDraft, persistEditorDraft, removeEditorDraft, useEditorDrafts } from './editorDrafts';
import { adoptBlueprintDraft, fetchBlueprintDraft, fetchBlueprintDrafts, fetchBlueprintOperation, saveBlueprintDraft } from './services';
import type { BlueprintCurrent, BlueprintDraftDetail, BlueprintDraftPage, BookBlueprintContent } from './types';

const book: BookBlueprintContent = {
  kind: 'book', premise: '', synopsis: '', author_notes: '', themes: '', structure: '', style_requirements: '',
  references: [], thread_plans: [], chapter_notes: [],
};
const current: BlueprintCurrent = {
  project_id: 'mist', scope: { kind: 'book' }, content: book, alignment: 'empty',
  target_ref: {
    scope_key: 'book', current_content_hash: 'blank', adopted_revision_id: null, book_revision_id: null, book_hash: null,
  },
  content_hash: 'blank', adopted_revision_id: null, chapter_revision_id: null, chapter_updated_at: null,
  draft_source: null, diagnostics: [],
};
const identity = blueprintEditorIdentity('mist', 'book');
const latest: BlueprintDraftDetail = {
  id: 'latest', revision: 3, status: 'editing', origin: 'manual', scope_key: 'book', content_hash: 'v3',
  base_content_hash: 'blank', base_adopted_revision_id: null, base_book_revision_id: null,
  content: { ...book, premise: '她把包挂上了椅背。', structure: '第一章 晚饭' }, source: null, dependency: {},
  freshness: { state: 'fresh' }, created_at: '2026-12-30T05:15:00Z', updated_at: '2026-12-30T12:04:00Z',
};
const saved = {
  kind: 'ok' as const,
  value: {
    project_id: 'mist', scope_key: 'book', draft_id: 'latest', revision: 4, operation_id: 'op1', content_hash: 'v4',
    updated_at: '2026-12-30T12:10:00Z', base_content_hash: 'blank', status: 'editing',
  },
};
const present = { heading: '全书蓝图', alignment: <span>尚未开始</span> };
function shelf(items: BlueprintDraftDetail[], overrides: Partial<BlueprintDraftPage> = {}) {
  const page = { project_id: 'mist', scope_key: 'book', items, has_more: false, next_cursor: null, ...overrides };
  vi.mocked(fetchBlueprintDrafts).mockResolvedValue({ kind: 'ok', value: page });
  vi.mocked(fetchBlueprintDraft).mockImplementation(async (_project, id) => {
    const value = items.find((item) => item.id === id);
    return value ? { kind: 'ok', value } : { kind: 'not-found' };
  });
}
function renderBook(override: Partial<BlueprintCurrent> = {}) {
  return render(<BlueprintEditor projectId="mist" current={{ ...current, ...override }} onRefresh={vi.fn()} presentation={present} />);
}
function outline(content: BookBlueprintContent, change: (value: BookBlueprintContent) => void, disabled: boolean) {
  return <textarea aria-label="大纲正文" value={content.structure} disabled={disabled}
    onChange={e => change({ ...content, structure: e.target.value })} />;
}
function btn(name: string) { return screen.getByRole('button', { name }); }

beforeEach(async () => {
  vi.resetAllMocks();
  useBlueprintStore.getState().reset();
  useEditorDrafts.getState().reset();
  await removeEditorDraft(identity);
  vi.mocked(saveBlueprintDraft).mockResolvedValue(saved);
  shelf([latest]);
});

describe('author drafts in blueprint reader', () => {
  it('offers a saved first sentence in place, without automatic adoption or a completion meter', async () => {
    renderBook();
    expect(await screen.findByText('她把包挂上了椅背。')).toBeTruthy();
    expect(screen.queryByText(/尚未开始|已填写|还没有写全书蓝图/)).toBeNull();
    expect(screen.queryByRole('button', { name: '采用这版' })).toBeNull();
    expect(screen.queryByLabelText('创作前提')).toBeNull();
    fireEvent.click(btn('继续写'));
    const premise = await screen.findByLabelText('创作前提') as HTMLTextAreaElement;
    expect(premise.value).toBe('她把包挂上了椅背。');
    fireEvent.change(premise, { target: { value: '父亲也坐了下来。' } });
    fireEvent.click(btn('保存草稿'));
    await screen.findByText('草稿已保存');
    expect(saveBlueprintDraft).toHaveBeenCalledWith('mist', expect.objectContaining({
      draft_id: 'latest', expected_draft_revision: 3, base_content_hash: 'blank',
      content: expect.objectContaining({ premise: '父亲也坐了下来。' }),
    }));
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('can switch between manual copies, never mistaking AI proposals or adopted copies for them', async () => {
    const old = { ...latest, id: 'old', content: { ...book, synopsis: '河对面有灯。' } };
    shelf([{ ...latest, id: 'ai', origin: 'ai', status: 'proposed' }, { ...latest, id: 'done', status: 'adopted' }, latest, old]);
    renderBook();
    await screen.findByText('她把包挂上了椅背。');
    fireEvent.click(btn('更多'));
    fireEvent.click(btn('其他草稿'));
    fireEvent.click(btn('更早的草稿'));
    await screen.findByText('河对面有灯。');
    expect(vi.mocked(fetchBlueprintDraft).mock.calls.map(([, id]) => id)).toEqual(['latest', 'old']);
    fireEvent.click(btn('继续写'));
    expect((await screen.findByLabelText('故事梗概') as HTMLTextAreaElement).value).toBe('河对面有灯。');
    expect(useEditorDrafts.getState().read(identity)?.serverDraftId).toBe('old');
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('finds manual drafts behind a page of adopted revisions and checks the detail identity', async () => {
    vi.mocked(fetchBlueprintDrafts).mockResolvedValueOnce({ kind: 'ok', value: {
      project_id: 'mist', scope_key: 'book', items: [{ ...latest, status: 'adopted' }], has_more: true, next_cursor: 'after',
    } });
    vi.mocked(fetchBlueprintDraft).mockResolvedValueOnce({ kind: 'ok', value: { ...latest, scope_key: 'chapter:foreign' } });
    renderBook();
    await screen.findByText(/无法读取这份草稿/);
    expect(fetchBlueprintDrafts).toHaveBeenCalledWith('mist', 'book', expect.objectContaining({ cursor: 'after' }), expect.any(AbortSignal));
    expect(screen.queryByText('她把包挂上了椅背。')).toBeNull();
    expect(screen.queryByRole('button', { name: '继续写' })).toBeNull();
  });

  it('requires explicit rebase for a new adopted revision even when the content hash is unchanged', async () => {
    renderBook({ alignment: 'adopted', adopted_revision_id: 'new' });
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    expect(await screen.findByTestId('blueprint-base-moved')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '采用这版' })).toBeNull();
    fireEvent.click(btn('比较当前版本'));
    expect(screen.getByTestId('blueprint-base-compare').textContent).toContain('她把包挂上了椅背。');
    fireEvent.click(btn('基于当前版本另存副本'));
    expect(screen.getByText('未保存修改')).toBeTruthy();
    fireEvent.click(btn('保存草稿'));
    await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledWith('mist', expect.objectContaining({
      draft_id: null, base_content_hash: 'blank', base_adopted_revision_id: 'new',
    })));
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('keeps an unsaved local recovery ahead of the list and cannot adopt it silently', async () => {
    const drafts = useEditorDrafts.getState();
    drafts.seed(identity, { content: book, baseContentHash: 'blank', baseAdoptedRevisionId: null });
    drafts.edit(identity, { ...book, premise: '她把包带走了。' });
    await persistEditorDraft(identity, drafts.read(identity)!);
    drafts.reset();
    renderBook();
    const premise = await screen.findByLabelText('创作前提') as HTMLTextAreaElement;
    expect(premise.value).toBe('她把包带走了。');
    expect(screen.queryByRole('button', { name: '继续写' })).toBeNull();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
  });

  it('drops a pending detail on project switch, even when the fetch ignores abort', async () => {
    let resolve!: (value: {kind: 'ok'; value: BlueprintDraftDetail}) => void;
    vi.mocked(fetchBlueprintDraft).mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    const view = renderBook();
    await waitFor(() => expect(fetchBlueprintDraft).toHaveBeenCalled());
    shelf([], { project_id: 'shore' });
    view.rerender(<BlueprintEditor projectId="shore" current={{ ...current, project_id: 'shore' }} onRefresh={vi.fn()} presentation={present} />);
    await act(async () => resolve({ kind: 'ok', value: latest }));
    expect(screen.queryByText('她把包挂上了椅背。')).toBeNull();
    expect(screen.queryByRole('button', { name: '继续写' })).toBeNull();
  });

  it('keeps outline edits in the same draft and exposes no blind adoption or references', async () => {
    render(<BlueprintEditor projectId="mist" current={current} onRefresh={vi.fn()} presentation={present} outline={outline} />);
    const field = await screen.findByLabelText('大纲正文') as HTMLTextAreaElement;
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    expect(field.value).toBe('第一章 晚饭');
    fireEvent.change(field, { target: { value: '第一章 晚饭\n第二章 重逢' } });
    expect(screen.queryByRole('button', { name: '保存并采用' })).toBeNull();
    expect(screen.queryByRole('button', { name: '采用这版' })).toBeNull();
    expect(screen.queryByRole('button', { name: '编辑蓝图' })).toBeNull();
    fireEvent.click(btn('保存草稿'));
    await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledWith('mist', expect.objectContaining({
      draft_id: 'latest', expected_draft_revision: 3,
      content: expect.objectContaining({ structure: '第一章 晚饭\n第二章 重逢', premise: '她把包挂上了椅背。' }),
    })));
    await screen.findByText(/草稿已保存/);
    fireEvent.change(field, { target: { value: '新想法' } });
    expect(screen.queryByText(/草稿已保存/)).toBeNull();
    fireEvent.click(btn('更多'));
    fireEvent.click(btn('放弃这次修改'));
    fireEvent.click(btn('确认放弃'));
    expect((screen.getByLabelText('大纲正文') as HTMLTextAreaElement).value).toBe('第一章 晚饭\n第二章 重逢');
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('does not replace text typed into the outline while a remote draft loads', async () => {
    let resolve!: (value: {kind: 'ok'; value: BlueprintDraftDetail}) => void;
    vi.mocked(fetchBlueprintDraft).mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    render(<BlueprintEditor projectId="mist" current={current} onRefresh={vi.fn()} presentation={present} outline={outline} />);
    await waitFor(() => expect(fetchBlueprintDraft).toHaveBeenCalled());
    const field = screen.getByLabelText('大纲正文') as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: '我的结局' } });
    await act(async () => resolve({ kind: 'ok', value: latest }));
    expect(field.value).toBe('我的结局');
    expect(screen.queryByRole('button', { name: '继续写' })).toBeNull();
  });
});

describe('local draft recovery when leaving the page', () => {
  async function openOutline() {
    const view = render(<BlueprintEditor projectId="mist" current={current} onRefresh={vi.fn()} outline={outline} />);
    await screen.findByRole('button', { name: '继续写' });
    return { view, field: screen.getByLabelText('大纲正文') };
  }

  function requestReload() {
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    return event.defaultPrevented;
  }

  it('waits for a slow local read before allowing changes to the shared outline', async () => {
    const store = useEditorDrafts.getState();
    store.seed(identity, { content: book, baseContentHash: 'blank', baseAdoptedRevisionId: null });
    store.edit(identity, { ...book, premise: '不要丢掉这句。', structure: '本机草稿' });
    await persistEditorDraft(identity, store.read(identity)!);
    store.reset();
    const read = recoveryStore.load.bind(recoveryStore);
    let finish!: () => void;
    const deferred = vi.spyOn(recoveryStore, 'load').mockImplementationOnce(async (...args) => {
      await new Promise<void>(resolve => { finish = resolve; });
      return read(...args);
    });
    try {
      render(<BlueprintEditor projectId="mist" current={current} onRefresh={vi.fn()} outline={outline} />);
      const field = await screen.findByLabelText('大纲正文') as HTMLTextAreaElement;
      expect(field.disabled).toBe(true);
      await act(async () => finish());
      expect(field.disabled).toBe(false);
      expect(field.value).toBe('本机草稿');
      fireEvent.change(field, { target: { value: '新大纲' } });
      expect(store.read(identity)?.content).toMatchObject({ premise: '不要丢掉这句。', structure: '新大纲' });
      expect(saveBlueprintDraft).not.toHaveBeenCalled();
    } finally {
      deferred.mockRestore();
    }
  });

  it('offers a newer revision of the same saved outline without replacing the version in view', async () => {
    useEditorDrafts.getState().seed(identity, {
      content: { ...book, structure: '原大纲' }, baseContentHash: 'blank', baseAdoptedRevisionId: null,
      serverDraftId: latest.id, serverRevision: latest.revision - 1, serverContentHash: 'v2',
    });
    render(<BlueprintEditor projectId="mist" current={current} onRefresh={vi.fn()} outline={outline} />);
    const field = await screen.findByLabelText('大纲正文') as HTMLTextAreaElement;
    const choose = await screen.findByRole('button', { name: '继续写' });
    expect(field.value).toBe('原大纲');
    fireEvent.click(choose);
    expect(field.value).toBe('第一章 晚饭');
    expect(useEditorDrafts.getState().read(identity)?.serverRevision).toBe(3);
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
  });

  it('flushes the last sentence on an immediate project switch before the debounce interval', async () => {
    const { view, field } = await openOutline();
    fireEvent.change(field, { target: { value: '窗外有风。' } });
    shelf([], { project_id: 'shore' });
    view.rerender(<BlueprintEditor projectId="shore" current={{ ...current, project_id: 'shore' }} onRefresh={vi.fn()} outline={outline} />);
    await act(async () => {});
    expect(await loadEditorDraft(identity)).toMatchObject({ content: { structure: '窗外有风。' } });
    expect(await loadEditorDraft(blueprintEditorIdentity('shore', 'book'))).toBeNull();
    expect(requestReload()).toBe(false);
    view.unmount();
    useEditorDrafts.getState().reset();
    renderBook();
    expect((await screen.findByLabelText('整体结构') as HTMLTextAreaElement).value).toBe('窗外有风。');
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
  });

  it('guards active IME composition even before input and mirrors text delivered by the browser on page hide', async () => {
    const { field } = await openOutline();
    expect(requestReload()).toBe(false);
    fireEvent.compositionStart(field);
    expect(requestReload()).toBe(true);
    fireEvent.input(field, { target: { value: '看见灯' }, isComposing: true });
    window.dispatchEvent(new Event('pagehide'));
    expect(await loadEditorDraft(identity)).toMatchObject({ content: { structure: '看见灯' } });
    fireEvent.compositionEnd(field);
    fireEvent.change(field, { target: { value: '看见灯火。' } });
    expect(requestReload()).toBe(true);
    expect(await loadEditorDraft(identity)).toMatchObject({ content: { structure: '看见灯火。' } });
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
  });

  it('removes a local mirror after undo even if the editor immediately unmounts', async () => {
    const { view, field } = await openOutline();
    fireEvent.change(field, { target: { value: '不留这句。' } });
    await persistEditorDraft(identity, useEditorDrafts.getState().read(identity)!);
    fireEvent.change(field, { target: { value: '' } });
    view.unmount();
    expect(await loadEditorDraft(identity)).toBeNull();
    expect(requestReload()).toBe(false);
  });

  it('clears the mirror when an outstanding save succeeds after leaving the editor', async () => {
    let finish!: () => void;
    vi.mocked(saveBlueprintDraft).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve(saved);
    }));
    const { view, field } = await openOutline();
    fireEvent.change(field, { target: { value: '雨停了。' } });
    fireEvent.click(btn('保存草稿'));
    view.unmount();
    expect(await loadEditorDraft(identity)).toMatchObject({ content: { structure: '雨停了。' } });
    await act(async () => finish());
    expect(await loadEditorDraft(identity)).toBeNull();
    expect(requestReload()).toBe(false);
    expect(useEditorDrafts.getState().read(identity)?.dirty).toBe(false);
  });
});

describe('draft review safeguards', () => {
  it('checks local recovery before taking a proposal from version management', async () => {
    const store = useEditorDrafts.getState();
    store.seed(identity, { content: book, baseContentHash: 'blank', baseAdoptedRevisionId: null });
    store.edit(identity, { ...book, premise: '作者留下的一句。' });
    await persistEditorDraft(identity, store.read(identity)!);
    store.reset();
    useBlueprintStore.getState().requestCopyToEdit('mist', 'book', latest.content);
    renderBook();
    expect((await screen.findByLabelText('创作前提') as HTMLTextAreaElement).value).toBe('作者留下的一句。');
    expect(await screen.findByText(/未复制提案/)).toBeTruthy();
    expect(useBlueprintStore.getState().copyRequest).toBeNull();
    expect(store.read(identity)?.content).toMatchObject({ premise: '作者留下的一句。' });
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('will not copy over a draft if local storage is unavailable', async () => {
    const load = vi.spyOn(recoveryStore, 'load').mockRejectedValueOnce(new Error('private'));
    try {
      useBlueprintStore.getState().requestCopyToEdit('mist', 'book', latest.content);
      renderBook();
      await screen.findByText(/未复制提案/);
      expect(useBlueprintStore.getState().copyRequest).toBeNull();
      expect(useEditorDrafts.getState().read(identity)?.dirty).toBe(false);
    } finally {
      load.mockRestore();
    }
  });

  it('keeps a new edit if a copy request arrives while the editor is already open', async () => {
    renderBook();
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    const field = screen.getByLabelText('创作前提') as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: '新写的一句' } });
    act(() => useBlueprintStore.getState().requestCopyToEdit('mist', 'book', latest.content));
    await screen.findByText(/未复制提案/);
    expect(field.value).toBe('新写的一句');
    expect(useBlueprintStore.getState().copyRequest).toBeNull();
  });

  it('asks for a new comparison if the adopted blueprint changed while opening a proposal copy', async () => {
    useBlueprintStore.getState().requestCopyToEdit('mist', 'book', latest.content, {
      baseContentHash: 'blank', baseAdoptedRevisionId: 'reviewed', baseBookRevisionId: null,
    });
    renderBook({ adopted_revision_id: 'new' });
    await waitFor(() => expect(useBlueprintStore.getState().copyRequest).toBeNull());
    fireEvent.click(btn('继续写'));
    expect(screen.getByTestId('blueprint-base-moved')).toBeTruthy();
    expect((screen.getByLabelText('创作前提') as HTMLTextAreaElement).value).toBe('她把包挂上了椅背。');
    expect(screen.queryByRole('button', { name: '保存并采用' })).toBeNull();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('requires explicit comparison for a proposal already stale at review, including after reload', async () => {
    useBlueprintStore.getState().requestCopyToEdit('mist', 'book', latest.content, {
      baseContentHash: 'blank', baseAdoptedRevisionId: null, baseBookRevisionId: null, reviewRequired: true,
    });
    const view = renderBook();
    await waitFor(() => expect(useBlueprintStore.getState().copyRequest).toBeNull());
    view.unmount();
    useEditorDrafts.getState().reset();
    renderBook();
    expect(await screen.findByTestId('blueprint-base-moved')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '保存草稿' })).toBeNull();
    fireEvent.click(btn('比较当前版本'));
    fireEvent.click(btn('基于当前版本另存副本'));
    expect(btn('保存草稿')).toBeTruthy();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
  });

  it('lets the author read the outline and rest of the manuscript together before explicit adoption', async () => {
    const view = render(<BlueprintEditor projectId="mist" current={current} onRefresh={vi.fn()} outline={outline} />);
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    const structure = '第一章 晚饭\n第二章 入夜';
    fireEvent.change(screen.getByLabelText('大纲正文'), { target: { value: structure } });
    shelf([{ ...latest, revision: 4, content_hash: 'v4', content: { ...book, premise: '她把包挂上了椅背。', structure } }]);
    fireEvent.click(btn('保存草稿'));
    await screen.findByText(/草稿已保存/);
    view.rerender(<BlueprintEditor projectId="mist" current={current} onRefresh={vi.fn()} presentation={present} />);
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    expect((screen.getByLabelText('创作前提') as HTMLTextAreaElement).value).toBe('她把包挂上了椅背。');
    expect((screen.getByLabelText('整体结构') as HTMLTextAreaElement).value).toBe(structure);
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
    vi.mocked(adoptBlueprintDraft).mockResolvedValueOnce({ kind: 'ok', value: {
      project_id: 'mist', operation_id: 'adopt', scope_key: 'book', revision_id: 'done', content_hash: 'v4',
    } });
    fireEvent.click(btn('核对并采用'));
    fireEvent.click(btn('采用这版'));
    await waitFor(() => expect(adoptBlueprintDraft).toHaveBeenCalledWith('mist', expect.objectContaining({
      draft_id: 'latest', expected_draft_revision: 4,
    })));
    expect(await loadEditorDraft(identity)).toBeNull();
  });

  it('keeps a pending save frozen across reload until its own receipt can be verified', async () => {
    vi.mocked(saveBlueprintDraft).mockResolvedValueOnce({ kind: 'unknown', detail: 'network' });
    const view = renderBook();
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    fireEvent.change(screen.getByLabelText('创作前提'), { target: { value: '待核对的一句' } });
    fireEvent.click(btn('保存草稿'));
    await screen.findByText(/草稿还在，先核对上次保存结果/);
    const operation_id = vi.mocked(saveBlueprintDraft).mock.calls[0][1].operation_id;
    view.unmount();
    useEditorDrafts.getState().reset();
    renderBook();
    expect((await screen.findByLabelText('创作前提') as HTMLTextAreaElement).disabled).toBe(true);
    vi.mocked(fetchBlueprintOperation).mockResolvedValueOnce({ kind: 'ok', value: {
      project_id: 'mist', operation_id, status: 'applied', kind: 'save_draft', receipt: { ...saved.value, operation_id },
    } });
    fireEvent.click(btn('核对结果'));
    await screen.findByText('草稿已保存');
    expect(fetchBlueprintOperation).toHaveBeenCalledWith('mist', operation_id);
    expect(saveBlueprintDraft).toHaveBeenCalledTimes(1);
    expect(await loadEditorDraft(identity)).toBeNull();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('keeps an adoption frozen across reload without another write and rejects incomplete reconciliation', async () => {
    vi.mocked(adoptBlueprintDraft).mockResolvedValueOnce({ kind: 'unknown', detail: 'network' });
    const view = renderBook();
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    fireEvent.click(btn('核对并采用'));
    fireEvent.click(btn('采用这版'));
    await screen.findByText(/草稿还在，先核对上次保存结果/);
    const operation_id = vi.mocked(adoptBlueprintDraft).mock.calls[0][1].operation_id;
    view.unmount();
    useEditorDrafts.getState().reset();
    renderBook();
    vi.mocked(fetchBlueprintOperation).mockResolvedValueOnce({ kind: 'ok', value: {} });
    fireEvent.click(await screen.findByRole('button', { name: '核对结果' }));
    await screen.findByText(/仍待核对/);
    vi.mocked(fetchBlueprintOperation).mockResolvedValueOnce({ kind: 'ok', value: { status: 'absent', project_id: 'shore', operation_id } });
    await act(async () => fireEvent.click(btn('核对结果')));
    expect(screen.queryByRole('button', { name: '采用这版' })).toBeNull();
    vi.mocked(fetchBlueprintOperation).mockResolvedValueOnce({ kind: 'ok', value: {
      project_id: 'mist', operation_id, status: 'applied', kind: 'adopt', receipt: {
        project_id: 'mist', operation_id, scope_key: 'book', adopted_from_draft_id: 'latest', revision_id: 'done', content_hash: 'v3',
      },
    } });
    fireEvent.click(btn('核对结果'));
    await screen.findByText(/那次操作已应用/);
    expect(await loadEditorDraft(identity)).toBeNull();
    expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1);
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
  });

  it('shows what changed in the graph copy, and reviews it if the book has since changed', async () => {
    const scope_key = 'chapter:supper';
    const chapter: BlueprintCurrent = {
      ...current, scope: { kind: 'chapter', chapter_id: 'supper' }, alignment: 'adopted',
      target_ref: { ...current.target_ref, scope_key, book_revision_id: 'book_v2' },
      content: {
        kind: 'chapter', title: '晚饭', purpose: '', goals: [], direction: '他走到门口。', outline: [],
        conflict_and_emotion: '', author_notes: '', pov_entity_id: null, participant_entity_ids: [],
        references: [], thread_plans: [],
      },
    };
    const copy: BlueprintDraftDetail = {
      ...latest, scope_key, base_book_revision_id: 'book_v1',
      content: {
        ...chapter.content, kind: 'chapter',
        scene_beats: [{ id: 'meal', title: '饭后', beat_kind: '余韵', subtext: '', action: '父亲坐下了。', outcome: '包留在椅背上。' }],
      } as BlueprintDraftDetail['content'],
    };
    shelf([copy], { scope_key });
    renderBook(chapter);
    const row = await screen.findByRole('region', { name: '蓝图草稿' });
    await waitFor(() => expect(row.textContent).toContain('包留在椅背上。'));
    expect(row.textContent).not.toContain('他走到门口。');
    fireEvent.click(btn('继续写'));
    expect(screen.getByTestId('blueprint-base-moved')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '采用这版' })).toBeNull();
  });

  it('does not navigate back to a different project when adoption finishes late', async () => {
    const refresh = vi.fn();
    const view = render(<BlueprintEditor projectId="mist" current={current} onRefresh={refresh} presentation={present} />);
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    let finish!: () => void;
    vi.mocked(adoptBlueprintDraft).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ kind: 'ok', value: {
        project_id: 'mist', operation_id: 'adopt', scope_key: 'book', revision_id: 'done', content_hash: 'v3',
      } });
    }));
    fireEvent.click(btn('核对并采用'));
    fireEvent.click(btn('采用这版'));
    expect((screen.getByLabelText('创作前提') as HTMLTextAreaElement).disabled).toBe(true);
    shelf([], { project_id: 'shore' });
    view.rerender(<BlueprintEditor projectId="shore" current={{ ...current, project_id: 'shore' }} onRefresh={vi.fn()} presentation={present} />);
    await act(async () => finish());
    expect(refresh).not.toHaveBeenCalled();
    expect(useEditorDrafts.getState().read(identity)?.serverDraftId).toBeNull();
  });

  it('can start a different draft from the current version after reading a saved draft', async () => {
    renderBook({ content: { ...book, premise: '从这里开始。' }, alignment: 'adopted' });
    fireEvent.click(await screen.findByRole('button', { name: '继续写' }));
    fireEvent.click(btn('更多'));
    fireEvent.click(btn('返回阅读'));
    fireEvent.click(await screen.findByRole('button', { name: '编辑蓝图' }));
    expect((screen.getByLabelText('创作前提') as HTMLTextAreaElement).value).toBe('从这里开始。');
    expect(useEditorDrafts.getState().read(identity)?.serverDraftId).toBeNull();
    expect(saveBlueprintDraft).not.toHaveBeenCalled();
  });
});
