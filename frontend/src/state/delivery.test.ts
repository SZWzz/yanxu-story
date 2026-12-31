import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createDelivery, listDeliveries, previewDelivery, type DeliveryArtifact } from '../services/delivery';
import { useDeliveryStore } from './delivery';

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
  vi.clearAllMocks();
  vi.mocked(previewDelivery).mockResolvedValue(preview() as never);
  vi.mocked(listDeliveries).mockResolvedValue({ kind: 'ok', artifacts: [] });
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
