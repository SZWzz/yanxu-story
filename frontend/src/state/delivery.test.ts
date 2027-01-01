import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { createDelivery, listDeliveries, previewDelivery, type DeliveryArtifact } from '../services/delivery';
import { useDeliveryStore } from './delivery';
import { fetchStoryProject, saveStoryProject } from '../services/retrieval';

vi.mock('../services/retrieval', () => ({
  fetchStoryProject: vi.fn(),
  saveStoryProject: vi.fn(),
}));

vi.mock('../services/delivery', () => ({
  previewDelivery: vi.fn(),
  listDeliveries: vi.fn(async () => ({ kind: 'ok', artifacts: [] })),
  createDelivery: vi.fn(),
  deliveryDownloadHref: vi.fn(() => '#'),
}));

const preview = (over: Record<string, unknown> = {}) => ({
  kind: 'ok' as const,
  preview: {
    status: 'ready' as const,
    format: 'markdown',
    chapterCount: 1,
    chapterOrder: ['章节/第一章.md'],
    issues: [],
    ...over,
  },
});

const artifact = (over: Partial<DeliveryArtifact> = {}): DeliveryArtifact => ({
  id: 'delivery_1',
  artifactId: 'delivery_1',
  projectId: 'alpha',
  format: 'markdown',
  status: 'generated',
  fileName: '决裂之后.md',
  byteSize: 41 * 1024,
  hasFile: true,
  chapterCount: 1,
  createdAt: '',
  ...over,
});

beforeEach(() => {
  useDeliveryStore.getState().reset();
  window.localStorage.clear();
  vi.clearAllMocks();
  vi.mocked(fetchStoryProject).mockResolvedValue({ kind: 'failed', detail: 'offline' });
  vi.mocked(saveStoryProject).mockImplementation(async id => ({ kind: 'ok', settings: { id } }) as never);
  vi.mocked(previewDelivery).mockResolvedValue(preview() as never);
  vi.mocked(listDeliveries).mockResolvedValue({ kind: 'ok', artifacts: [] });
});

afterEach(() => vi.useRealTimers());

function pending<T>() {
  let finish!: (value: T) => void;
  const promise = new Promise<T>(resolve => { finish = resolve; });
  return { promise, finish };
}

const state = useDeliveryStore.getState;

describe('交付并发与作品切换', () => {
  it('直接加载另一作品时立即清除旧许可、选章、下载和预检，读失败也不回显', async () => {
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [artifact()] });
    await state().load('alpha');
    state().setSelectedChapterIds(['alpha-only']);
    state().setAllowDrafts(true);
    state().setNotice('甲书的反馈');
    vi.mocked(previewDelivery).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
    const load = state().load('beta');
    expect(state()).toMatchObject({ artifacts: [], selectedChapterIds: [], allowDrafts: false, notice: null });
    await load;
    expect(previewDelivery).toHaveBeenLastCalledWith('beta', 'markdown');
    expect(state().preview).toBeNull();
    expect(await state().create()).toBe('failed');
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('同一作品重新检查中和检查失败后都不能沿用上次的通过结果', async () => {
    await state().load('alpha');
    vi.mocked(previewDelivery).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
    const load = state().load('alpha');
    expect(state().preview).toBeNull();
    await load;
    expect(await state().create()).toBe('failed');
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('连续点击只创建一次，切换格式重查仍能收到原操作的回执并解锁', async () => {
    await state().load('alpha');
    const result = pending<Awaited<ReturnType<typeof createDelivery>>>();
    vi.mocked(createDelivery).mockReturnValue(result.promise);
    const first = state().create();
    const second = state().create();
    state().setFormat('epub');
    await state().load('alpha');
    result.finish({ kind: 'ok', artifact: artifact() });
    await Promise.all([first, second]);
    expect(createDelivery).toHaveBeenCalledTimes(1);
    expect(state()).toMatchObject({ creating: false, artifacts: [artifact()], format: 'epub' });
  });

  it('历史列表的旧快照晚到不冲掉刚生成的文件', async () => {
    await state().load('alpha');
    vi.mocked(createDelivery).mockResolvedValueOnce({ kind: 'ok', artifact: artifact() });
    const creation = state().create();
    const load = state().load('alpha');
    await Promise.all([creation, load]);
    expect(state()).toMatchObject({ creating: false, artifacts: [artifact()] });
  });

  it('编辑早于服务器回读时保留刚录入的作者，并补全未动过的书名', async () => {
    vi.useFakeTimers();
    const result = pending<Awaited<ReturnType<typeof fetchStoryProject>>>();
    vi.mocked(fetchStoryProject).mockReturnValueOnce(result.promise);
    await state().load('alpha');
    state().setPublicationMetadata({ author: '新笔名' });
    result.finish({ kind: 'ok', project: { id: 'alpha', publication: { author: '旧笔名', title: '灯塔' } } } as never);
    await vi.advanceTimersByTimeAsync(300);
    expect(state().publicationMetadata).toMatchObject({ author: '新笔名', title: '灯塔' });
    expect(saveStoryProject).toHaveBeenCalledWith('alpha', { publication: { author: '新笔名' } });
  });

  it('离开作品后仍按作品分开保存，切回前一本能看到失败并明确重试', async () => {
    vi.useFakeTimers();
    vi.mocked(saveStoryProject).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
    await state().load('alpha');
    state().setPublicationMetadata({ title: '甲书' });
    state().forgetProject('alpha');
    expect(state().publicationMetadata).toEqual({});
    await state().load('beta');
    state().setPublicationMetadata({ coverPath: '乙.png' });
    await vi.advanceTimersByTimeAsync(300);
    expect(saveStoryProject).toHaveBeenCalledWith('alpha', { publication: { title: '甲书' } });
    expect(saveStoryProject).toHaveBeenCalledWith('beta', { publication: { cover_path: '乙.png' } });
    await state().load('alpha');
    expect(state().publicationMetadata.title).toBe('甲书');
    expect(state().publicationSaveState).toBe('failed');
    state().retryPublicationSave();
    await vi.advanceTimersByTimeAsync(300);
    expect(saveStoryProject).toHaveBeenCalledTimes(3);
    expect(state().publicationSaveState).toBe('saved');
  });
});

describe('delivery store', () => {
  it('shows the server’s preflight and listing together', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [artifact({ id: 'd0' })] });
    await useDeliveryStore.getState().load('alpha');
    const state = useDeliveryStore.getState();
    expect(state.preview?.status).toBe('blocked');
    expect(state.artifacts.map((item) => item.id)).toEqual(['d0']);
  });

  it('will not ask for a delivery the preflight has not cleared', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    await useDeliveryStore.getState().load('alpha');

    expect(await useDeliveryStore.getState().create()).toBe('refused');
    expect(createDelivery).not.toHaveBeenCalled();
    expect(useDeliveryStore.getState().artifacts).toEqual([]);
  });

  it('adds only the artifact row the server returned', async () => {
    await useDeliveryStore.getState().load('alpha');
    vi.mocked(createDelivery).mockResolvedValueOnce({ kind: 'ok', artifact: artifact({ id: 'd7', chapterCount: 3 }) });

    expect(await useDeliveryStore.getState().create()).toBe('ok');
    expect(useDeliveryStore.getState().artifacts.map((item) => item.id)).toEqual(['d7']);
    expect(useDeliveryStore.getState().notice).toContain('3 章');
  });

  it('keeps a server refusal out of the list and says why', async () => {
    await useDeliveryStore.getState().load('alpha');
    vi.mocked(createDelivery).mockResolvedValueOnce({ kind: 'refused', message: 'delivery_blocked' });

    expect(await useDeliveryStore.getState().create()).toBe('refused');
    expect(useDeliveryStore.getState().artifacts).toEqual([]);
    expect(useDeliveryStore.getState().notice).toContain('先处理交付检查中的问题');
  });

  it('treats an unanswered create as unconfirmed, not as a failure to retry silently', async () => {
    await useDeliveryStore.getState().load('alpha');
    vi.mocked(createDelivery).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });

    expect(await useDeliveryStore.getState().create()).toBe('failed');
    expect(useDeliveryStore.getState().notice).toContain('请先查看交付记录');
    expect(useDeliveryStore.getState().creating).toBe(false);
  });

  it('drops a late answer for a project the author left', async () => {
    let release: (value: unknown) => void = () => {};
    vi.mocked(previewDelivery).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );
    const pending = useDeliveryStore.getState().load('alpha');
    await vi.waitFor(() => expect(previewDelivery).toHaveBeenCalledTimes(1));
    useDeliveryStore.getState().reset();
    release(preview());
    await pending;
    expect(useDeliveryStore.getState().preview).toBeNull();
  });

  it('re-preflights when the author changes format', async () => {
    await useDeliveryStore.getState().load('alpha');
    useDeliveryStore.getState().setFormat('html');
    await useDeliveryStore.getState().load('alpha');
    expect(previewDelivery).toHaveBeenLastCalledWith('alpha', 'html');
  });

  it('never generates for a new selection using an old ready verdict after the new preview failed', async () => {
    await useDeliveryStore.getState().load('alpha');
    useDeliveryStore.getState().setSelectedChapterIds(['c2']);
    vi.mocked(previewDelivery).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
    await useDeliveryStore.getState().load('alpha');
    expect(useDeliveryStore.getState().preview).toBeNull();
    expect(await useDeliveryStore.getState().create()).toBe('failed');
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('discards selected chapters and draft permission when leaving a project', async () => {
    await useDeliveryStore.getState().load('alpha');
    useDeliveryStore.getState().setSelectedChapterIds(['alpha-only']);
    useDeliveryStore.getState().setAllowDrafts(true);
    useDeliveryStore.getState().forgetProject('alpha');
    await useDeliveryStore.getState().load('beta');
    expect(previewDelivery).toHaveBeenLastCalledWith('beta', 'markdown');
    expect(useDeliveryStore.getState().allowDrafts).toBe(false);
  });
});
