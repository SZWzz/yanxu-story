import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createDelivery, fetchDeliveryAudit, fetchWordCount, listDeliveries, previewDelivery, uploadDeliveryCover } from '../../services/delivery';
import { ChapterActions } from '../chapters/ChapterActions';
import { fetchChapters } from '../../services/story';
import { useDeliveryStore } from '../../state/delivery';
import { DeliveryPanel } from './DeliveryPanel';

vi.mock('../../services/story', async importOriginal => ({
  ...await importOriginal<typeof import('../../services/story')>(),
  fetchChapters: vi.fn(async () => ({ kind: 'ok', chapters: [] })),
}));

vi.mock('../../services/retrieval', async importOriginal => ({
  ...await importOriginal<typeof import('../../services/retrieval')>(),
  fetchStoryProject: vi.fn(async (id: string) => ({ kind: 'ok', project: { id } })),
  saveStoryProject: vi.fn(async (id: string) => ({ kind: 'ok', settings: { id } })),
}));

vi.mock('../../services/delivery', () => ({
  previewDelivery: vi.fn(),
  fetchDeliveryAudit: vi.fn(),
  listDeliveries: vi.fn(async () => ({ kind: 'ok', artifacts: [] })),
  createDelivery: vi.fn(),
  deliveryDownloadHref: (projectId: string, id: string) => `/api/story/deliveries/${id}/download?project_id=${projectId}`,
  downloadDelivery: vi.fn(async () => ({ kind: 'ok' as const })),
  listDeliveryCovers: vi.fn(async () => ({
    kind: 'ok' as const,
    covers: [{ path: 'assets/cover.png', name: 'cover.png', sizeBytes: 1234, mediaType: 'image/png' }],
  })),
  uploadDeliveryCover: vi.fn(async () => ({
    kind: 'ok' as const,
    cover: { path: 'covers/uploaded.png', name: 'uploaded.png', sizeBytes: 68, mediaType: 'image/png' },
  })),
  deliveryCoverPreviewUrl: (projectId: string, coverPath: string) =>
    `/api/story/deliveries/cover-preview?project_id=${projectId}&path=${encodeURIComponent(coverPath)}`,
  // 2026-11-24 创作者缺失功能 2：交付面板读全书字数。
  fetchWordCount: vi.fn(async () => ({
    kind: 'ok' as const,
    report: { chapters: [], total: { words: 0, characters: 0 }, target: null },
  })),
}));

const preview = (over: Record<string, unknown> = {}) => ({
  kind: 'ok' as const,
  preview: {
    status: 'ready' as const,
    format: 'markdown',
    chapterCount: 2,
    chapterOrder: ['a.md', 'b.md'],
    issues: [],
    warnings: [],
    ...over,
  },
});

beforeEach(() => {
  window.localStorage.clear();
  useDeliveryStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(previewDelivery).mockResolvedValue(preview() as never);
});

describe('delivery panel', () => {
  it('章节目录读取失败时说明当前为全书，重试可选章且不生成文件', async () => {
    vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' })
      .mockResolvedValueOnce({ kind: 'ok', chapters: [
        { id: 'one', title: '渡口' }, { id: 'two', title: '桥上' },
      ] } as never);
    render(<DeliveryPanel projectId="alpha" />);
    expect((await screen.findByRole('alert')).textContent).toContain('当前范围为全书');
    fireEvent.click(screen.getByRole('button', { name: '重试读取章节' }));
    const scope = await screen.findByTestId('delivery-chapter-scope');
    expect(scope.textContent).toContain('全部 2 章');
    expect(within(scope).getByRole('button').getAttribute('aria-haspopup')).toBe('dialog');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('没有历史读取结果时不声称从未生成，不显示空预览或可用的生成操作', async () => {
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
    render(<DeliveryPanel projectId="alpha" />);
    await screen.findByRole('alert');
    expect(screen.queryByText('还没有生成过交付文件。')).toBeNull();
    expect(screen.queryByTestId('delivery-preview')).toBeNull();
    expect(screen.getByTestId('delivery-generate')).toHaveProperty('disabled', true);
  });

  it('空书有文稿入口时可以直接建章，取消不写入也不触发导航', async () => {
    const onOpenDocument = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    render(<DeliveryPanel projectId="alpha" onOpenDocument={onOpenDocument} />);
    fireEvent.click(await screen.findByRole('button', { name: '新建章节' }));
    const dialog = await screen.findByRole('dialog', { name: '新建章节' });
    fireEvent.click(within(dialog).getByRole('button', { name: '取消' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(createDelivery).not.toHaveBeenCalled();
    expect(onOpenDocument).not.toHaveBeenCalled();
  });

  it('封面异步上传后切换作品，不把上一作品的封面写入新作品', async () => {
    window.localStorage.clear();
    let finish!: (value: Awaited<ReturnType<typeof uploadDeliveryCover>>) => void;
    vi.mocked(uploadDeliveryCover).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const { rerender } = render(<DeliveryPanel projectId="book-a" />);
    await screen.findByTestId('delivery-publication-metadata');
    const input = screen.getByLabelText('上传封面图片文件');
    fireEvent.change(input, { target: { files: [new File(['a'], 'a.png', { type: 'image/png' })] } });
    rerender(<DeliveryPanel projectId="book-b" />);
    await waitFor(() => expect(useDeliveryStore.getState().projectId).toBe('book-b'));
    await act(async () => finish({ kind: 'ok', cover: {
      path: 'covers/secret.png', name: 'secret.png', sizeBytes: 1, mediaType: 'image/png',
    } }));
    expect(useDeliveryStore.getState().publicationMetadata.coverPath).toBeUndefined();
    expect(screen.queryByAltText('导出封面预览')).toBeNull();
  });

  it('空书聚焦建章，不显示无内容的预览和全书复盘', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    render(<ChapterActions.Provider value={{ projectId: 'alpha', sessionId: 's', task: vi.fn(),
      document: vi.fn(), open: vi.fn(), workflow: vi.fn(), openBookTask: vi.fn() }}>
      <DeliveryPanel projectId="alpha" onOpenBlueprintBook={vi.fn()} />
    </ChapterActions.Provider>);
    expect(await screen.findByRole('button', { name: '去建章节' })).toBeTruthy();
    expect(screen.queryByTestId('delivery-preview')).toBeNull();
    expect(screen.queryByRole('button', { name: '请助手复盘全书' })).toBeNull();
    expect(screen.getByTestId('delivery-generate')).toHaveProperty('disabled', true);
  });

  it('窄栏内复盘和交付成组，预检标题独占一行，章节操作不拆字', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      chapters: [{ id: 'c1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' }],
      issues: [{ code: 'chapter_not_completed', chapter_id: 'c1', status: 'drafting' }],
    }) as never);
    render(<ChapterActions.Provider value={{ projectId: 'alpha', sessionId: 's', task: vi.fn(),
      document: vi.fn(), open: vi.fn(), workflow: vi.fn(), openBookTask: vi.fn() }}>
      <DeliveryPanel projectId="alpha" docked onOpenDocument={vi.fn()} onOpenBlueprint={vi.fn()} />
    </ChapterActions.Provider>);
    const section = await screen.findByTestId('delivery-issues');
    const generate = screen.getByTestId('delivery-generate');
    const review = screen.getByRole('button', { name: '请助手复盘全书' });
    expect(review.parentElement).toBe(generate.parentElement);
    expect(review.parentElement?.classList.contains('w-full')).toBe(true);
    expect(screen.getByTestId('delivery-word-count').classList.contains('@max-md:ml-auto')).toBe(true);
    expect(screen.getByTestId('delivery-preflight').classList.contains('@max-md:order-1')).toBe(true);
    expect(review.parentElement?.classList.contains('@max-md:order-2')).toBe(true);
    expect(generate).toHaveProperty('disabled', true);
    const title = within(section).getByRole('heading', { name: '处理以下问题后即可生成交付文件' });
    expect(title.classList.contains('col-span-full')).toBe(true);
    expect(title.parentElement).toBe(within(section).getByRole('button', { name: '重新检查' }).parentElement);
    for (const action of ['打开对应文稿 第一章', '打开问题章蓝图 第一章']) {
      expect(within(section).getByRole('button', { name: action }).classList.contains('whitespace-nowrap')).toBe(true);
    }
    expect(createDelivery).not.toHaveBeenCalled();
  });

  const finding = { code: 'blocking_finding', audit_id: 'a1', finding_id: 'f1', message: '伞去了哪里',
    chapter_id: 'c2', chapter_title: '第二章', chapter_ids: ['c2'] };

  it('keeps outside warnings separate and opens the exact finding without leaving delivery', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      warnings: [{ ...finding, outside_selection: true }],
    }) as never);
    vi.mocked(fetchDeliveryAudit).mockResolvedValueOnce({ kind: 'ok', fresh: true, summary: '两处雨具',
      findings: [{ id: 'f1', message: '伞去了哪里', suggestion: '注明交给了船工' }] });
    render(<DeliveryPanel projectId="alpha" />);
    const section = await screen.findByRole('region', { name: '范围外提醒' });
    expect(section.textContent).toContain('第二章');
    expect(section.textContent).toContain('伞去了哪里');
    expect(screen.getByTestId('delivery-generate')).toHaveProperty('disabled', false);
    fireEvent.click(within(section).getByRole('button', { name: '查看审稿报告' }));
    expect(fetchDeliveryAudit).toHaveBeenCalledWith('alpha', 'a1', 'f1');
    expect(await screen.findByText('两处雨具')).toBeTruthy();
    expect(await screen.findByText('注明交给了船工')).toBeTruthy();
  });

  it('retains messages for chapter issues and explains global and unknown scope blockers', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked', chapters: [{ id: 'c2', title: '第二章', note_path: '2.md', status: 'completed' }],
      issues: [finding, { ...finding, finding_id: 'f2', scope: 'unknown', message: '来源不完整' },
        { ...finding, finding_id: 'f3', scope: 'book', message: '全书线索漏写' }],
    }) as never);
    const openDocument = vi.fn();
    render(<DeliveryPanel projectId="alpha" onOpenDocument={openDocument} />);
    const issues = await screen.findByTestId('delivery-issues');
    expect(issues.textContent).toContain('伞去了哪里');
    expect(issues.textContent).toContain('范围未确认');
    expect(issues.textContent).toContain('涉及全书');
    expect(screen.getByTestId('delivery-generate')).toHaveProperty('disabled', true);
    fireEvent.click(within(issues).getAllByRole('button', { name: /打开对应文稿/ })[0]);
    expect(openDocument).toHaveBeenCalledWith('2.md');
  });

  it('hands the whole-book retrospective to the protected read-only composer', async () => {
    const openBookTask = vi.fn();
    render(<ChapterActions.Provider value={{ projectId: 'alpha', sessionId: 's', task: vi.fn(),
      document: vi.fn(), open: vi.fn(), workflow: vi.fn(), openBookTask }}>
      <DeliveryPanel projectId="alpha" />
    </ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '请助手复盘全书' }));
    expect(openBookTask).toHaveBeenCalledWith(expect.objectContaining({
      title: '复盘全书', text: expect.stringContaining('全书'), readOnly: true,
    }));
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('selects a project cover with preview and remembers publication metadata per project', async () => {
    window.localStorage.clear();
    const { unmount } = render(<DeliveryPanel projectId="alpha" />);
    const details = await screen.findByTestId('delivery-publication-metadata');
    details.setAttribute('open', '');

    fireEvent.change(screen.getByLabelText('出版作者'), { target: { value: '林砚' } });
    const select = await screen.findByLabelText('选择项目封面图片');
    await waitFor(() => expect(within(select).getByRole('option', { name: 'assets/cover.png' })).toBeTruthy());
    fireEvent.change(select, { target: { value: 'assets/cover.png' } });

    const previewImg = await screen.findByAltText('导出封面预览');
    expect(previewImg.getAttribute('src')).toContain('assets%2Fcover.png');
    unmount();

    // Re-mounting the same project restores author and coverPath from localStorage.
    useDeliveryStore.getState().reset();
    render(<DeliveryPanel projectId="alpha" />);
    await waitFor(() => {
      expect((screen.getByLabelText('出版作者') as HTMLInputElement).value).toBe('林砚');
      expect((screen.getByLabelText('出版封面路径') as HTMLInputElement).value).toBe('assets/cover.png');
    });
  });

  it('uploads a cover image, refreshes the list, selects it, and shows preview', async () => {
    window.localStorage.clear();
    render(<DeliveryPanel projectId="alpha" />);
    const details = await screen.findByTestId('delivery-publication-metadata');
    details.setAttribute('open', '');

    const input = await screen.findByLabelText('上传封面图片文件') as HTMLInputElement;
    const file = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'cover.png', { type: 'image/png' });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => expect(uploadDeliveryCover).toHaveBeenCalledWith('alpha', file));
    await waitFor(() => {
      expect((screen.getByLabelText('出版封面路径') as HTMLInputElement).value).toBe('covers/uploaded.png');
    });
    const previewImg = await screen.findByAltText('导出封面预览');
    expect(previewImg.getAttribute('src')).toContain('covers%2Fuploaded.png');
  });

  it('points to the generate button when preflight is ready and no file exists yet', async () => {
    render(<DeliveryPanel projectId="alpha" />);
    expect(await screen.findByText('还没有生成过交付文件。点击右上角「生成交付文件」开始。')).toBeTruthy();
  });

  it('offers a generate action inside the empty delivery card', async () => {
    vi.mocked(createDelivery).mockResolvedValueOnce({ kind: 'refused', message: 'test' } as never);
    render(<DeliveryPanel projectId="alpha" />);
    const empty = (await screen.findByText('还没有生成过交付文件。点击右上角「生成交付文件」开始。')).closest('li')!;
    const button = within(empty).getByRole('button', { name: '生成交付文件' });
    fireEvent.click(button);
    await waitFor(() => expect(createDelivery).toHaveBeenCalled());
  });

  it('shows a delivery preview with the selected chapters and format', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      chapters: [
        { id: 'c1', title: '第一章', note_path: '章节/第一章.md', status: 'completed' },
        { id: 'c2', title: '第二章', note_path: '章节/第二章.md', status: 'completed' },
      ],
    }) as never);
    render(<DeliveryPanel projectId="alpha" />);
    const previewSection = await screen.findByTestId('delivery-preview');
    expect(previewSection.textContent).toContain('markdown');
    expect(previewSection.textContent).toContain('2 章');
    expect(previewSection.textContent).toContain('第一章');
    expect(previewSection.textContent).toContain('第二章');
  });

  it('用作品名、真实章数和明确时间识别机器命名的历史交付，保留原文件名', async () => {
    const { listDeliveries } = await import('../../services/delivery');
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [{
      id: 'delivery_abc', artifactId: 'delivery_abc', projectId: 'alpha', format: 'markdown',
      status: 'generated', hasFile: true, chapterCount: 2, createdAt: '2026-11-09T08:30:00Z',
      fileName: 'delivery_abc.md', byteSize: 2048,
    }] });
    render(<DeliveryPanel projectId="alpha" projectName="灯塔来信" />);
    const row = await screen.findByTestId('delivery-artifact-row');
    expect(within(row).getByText('灯塔来信 · 2 章')).toBeTruthy();
    expect(row.textContent).toContain('11/09');
    expect(within(row).queryByText('delivery_abc.md')).toBeNull();
    expect(row.textContent).toContain('章节范围未记录');
    fireEvent.click(within(row).getByText('交付详情'));
    // 详情给作者看的是下载时会落盘的名字，不是内部 uuid（2026-12-13 评审 P1）。
    expect(await within(row).findByText('灯塔来信-2章-20261109.md')).toBeTruthy();
    expect(row.textContent).not.toContain('delivery_abc.md');
    expect(within(row).getByRole('link', { name: /下载 灯塔来信/ }).getAttribute('href')).toContain('delivery_abc/download?project_id=alpha');
  });
  it('历史记录缺少文件名、章数或时间时明确说明缺失，不借用当前预检', async () => {
    const { listDeliveries } = await import('../../services/delivery');
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [{
      id: 'old', artifactId: 'old', projectId: 'alpha', format: 'html', status: 'generated',
      hasFile: true, chapterCount: 0, createdAt: '', fileName: '', byteSize: null,
    }] });
    render(<DeliveryPanel projectId="alpha" />);
    const row = await screen.findByTestId('delivery-artifact-row');
    expect(row.textContent).toContain('章节交付');
    expect(row.textContent).toContain('章节范围未记录');
    expect(row.textContent).toContain('生成时间未记录');
    expect(row.textContent).not.toContain('2 章');
  });

  it('says the file is gone instead of offering a dead download link', async () => {
    // P0-2：`hasFile` 以前按"路径非空"算，永远为真 —— 界面永远给一个点了没反应的死链。
    const { listDeliveries } = await import('../../services/delivery');
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [{
      id: 'gone', artifactId: 'gone', projectId: 'alpha', format: 'markdown', status: 'generated',
      hasFile: false, chapterCount: 1, createdAt: '2026-11-09T08:30:00Z',
      fileName: 'delivery_gone.md', byteSize: null,
    }] });
    render(<DeliveryPanel projectId="alpha" />);
    const row = await screen.findByTestId('delivery-artifact-row');

    expect(row.textContent).toContain('文件已不在磁盘上');
    expect(within(row).queryByRole('link')).toBeNull();
  });

  it('tells the author when a download fails instead of doing nothing', async () => {
    // 裸 `<a download>` 对 4xx 只会静默放弃：没有下载、没有弹窗、没有文案。
    const { downloadDelivery, listDeliveries } = await import('../../services/delivery');
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [{
      id: 'delivery_abc', artifactId: 'delivery_abc', projectId: 'alpha', format: 'markdown',
      status: 'generated', hasFile: true, chapterCount: 1, createdAt: '2026-11-09T08:30:00Z',
      fileName: 'delivery_abc.md', byteSize: 2048,
    }] });
    vi.mocked(downloadDelivery).mockResolvedValueOnce({ kind: 'missing' });
    render(<DeliveryPanel projectId="alpha" />);
    const row = await screen.findByTestId('delivery-artifact-row');

    fireEvent.click(within(row).getByRole('link', { name: /下载/ }));

    const notice = await screen.findByTestId('delivery-notice');
    expect(notice.textContent).toContain('文件已经不在磁盘上');
    expect(downloadDelivery).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ id: 'delivery_abc' }),
      expect.stringContaining('.md'),
    );
  });

  it('marks a stale delivery and asks before handing over the old file', async () => {
    const { downloadDelivery, listDeliveries } = await import('../../services/delivery');
    vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [{
      id: 'delivery_old', artifactId: 'delivery_old', projectId: 'alpha', format: 'markdown',
      status: 'generated', hasFile: true, chapterCount: 2, createdAt: '2026-11-09T08:30:00Z',
      fileName: 'delivery_old.md', byteSize: 2048,
      freshness: { state: 'stale', reason: 'chapter_set_changed' },
    }] });
    render(<DeliveryPanel projectId="alpha" projectName="灯塔来信" />);
    const row = await screen.findByTestId('delivery-artifact-row');

    expect(within(row).getByTestId('delivery-stale').textContent).toBe('已过期');
    fireEvent.click(within(row).getByRole('link', { name: /下载/ }));
    expect(downloadDelivery).not.toHaveBeenCalled();
    expect(within(row).getByRole('alert').textContent).toContain('章节范围有变动');

    fireEvent.click(within(row).getByRole('button', { name: '仍要下载' }));
    await waitFor(() => expect(downloadDelivery).toHaveBeenCalledTimes(1));
  });

  it('offers a retry after a failed preflight without generating a file', async () => {    vi.mocked(previewDelivery).mockResolvedValueOnce({ kind: 'failed', detail: '离线' });
    render(<DeliveryPanel projectId="alpha" />);
    await screen.findByRole('alert');
    fireEvent.click(screen.getByRole('button', { name: '重新加载交付信息' }));
    await waitFor(() => expect(screen.getByTestId('delivery-preflight').textContent).toContain('可以交付'));
    expect(previewDelivery).toHaveBeenCalledTimes(2);
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('chooses a delivery format from the accessible list and refreshes preflight for that format', async () => {
    render(<DeliveryPanel projectId="alpha" />);

    const format = await screen.findByRole('button', { name: /交付格式/ });
    expect(format.tagName).toBe('BUTTON');
    fireEvent.click(format);
    fireEvent.click(await screen.findByRole('option', { name: 'html' }));

    await waitFor(() => expect(previewDelivery).toHaveBeenLastCalledWith('alpha', 'html'));
    expect(screen.getByRole('button', { name: /交付格式/ }).textContent).toContain('html');
  });

  it('offers 生成 only after the server’s preflight says ready', async () => {
    render(<DeliveryPanel projectId="alpha" />);
    await waitFor(() => expect(screen.getByTestId('delivery-preflight').textContent).toContain('可以交付：2 章'));
    expect(screen.getByTestId('delivery-generate').hasAttribute('disabled')).toBe(false);

    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    useDeliveryStore.getState().setFormat('markdown');
    await useDeliveryStore.getState().load('alpha');

    expect(screen.getByTestId('delivery-preflight').textContent).toContain('预检未通过');
    expect(screen.getByTestId('delivery-issues').textContent).toContain('还没有任何章节');
    // 本仓库没有 jest-dom：直接看真实属性。
    expect(screen.getByTestId('delivery-generate').hasAttribute('disabled')).toBe(true);
    expect(createDelivery).not.toHaveBeenCalled();
  });

  it('lists what the server already generated and links the download route', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview() as never);
    const { listDeliveries } = await import('../../services/delivery');
    vi.mocked(listDeliveries).mockResolvedValueOnce({
      kind: 'ok',
      artifacts: [
        {
          id: 'delivery_9',
          artifactId: 'delivery_9',
          projectId: 'alpha',
          format: 'markdown',
          status: 'generated',
          hasFile: true,
          chapterCount: 2,
          createdAt: '',
          fileName: '决裂之后.md',
          byteSize: 41 * 1024,
        },
      ],
    });
    render(<DeliveryPanel projectId="alpha" />);

    const row = await screen.findByTestId('delivery-artifact-row');
    expect(row.textContent).toContain('markdown');
    // Figma 205 的一行：文件名 · 格式 · 大小 · 时间。主键（delivery_9）不该出现在行上。
    expect(row.textContent).toContain('决裂之后.md');
    expect(row.textContent).toContain('41 KB');
    expect(row.textContent).not.toContain('delivery_9');
    expect(row.querySelector('a')?.getAttribute('href')).toBe(
      '/api/story/deliveries/delivery_9/download?project_id=alpha',
    );
  });

  it('names a create the server refused, and shows the notice from the store', async () => {
    render(<DeliveryPanel projectId="alpha" />);
    await waitFor(() => expect(screen.getByTestId('delivery-preflight')).toBeTruthy());
    vi.mocked(createDelivery).mockResolvedValueOnce({ kind: 'refused', message: 'delivery_blocked' });

    fireEvent.click(screen.getByTestId('delivery-generate'));

    const notice = await screen.findByTestId('delivery-notice');
    expect(notice.textContent).toContain('未生成交付文件：请先处理交付检查中的问题');
    expect(screen.queryAllByTestId('delivery-artifact-row')).toHaveLength(0);
  });

  it('says it could not read the face instead of claiming nothing was ever delivered', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce({ kind: 'failed', detail: 'network' } as never);
    render(<DeliveryPanel projectId="alpha" />);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法读取交付信息：连接中断');
    expect(screen.getByText('还没有生成过交付文件。')).toBeTruthy();
  });

  it('opens the manuscript behind a chapter-specific delivery issue', async () => {
    const onOpenDocument = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      chapterCount: 1,
      chapters: [{ id: 'chapter_1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' }],
      issues: [{ code: 'chapter_not_completed', chapter_id: 'chapter_1', status: 'drafting' }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" onOpenDocument={onOpenDocument} />);
    const issue = await screen.findByTestId('delivery-issues');
    expect(issue.textContent).toContain('有章节还没标成已完成');
    fireEvent.click(within(issue).getByRole('button', { name: '打开对应文稿 第一章' }));
    expect(onOpenDocument).toHaveBeenCalledWith('章节/第一章.md');
  });

  it('opens the blueprint of the chapter a preflight issue points at', async () => {
    const onOpenBlueprint = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      chapterCount: 1,
      chapters: [{ id: 'chapter_1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' }],
      issues: [{ code: 'chapter_not_completed', chapter_id: 'chapter_1', status: 'drafting' }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" onOpenBlueprint={onOpenBlueprint} />);

    const issue = await screen.findByTestId('delivery-issues');
    // 反向定位到问题章的蓝图：交付本身不多出任何阻断规则。
    fireEvent.click(within(issue).getByRole('button', { name: '打开问题章蓝图 第一章' }));

    expect(onOpenBlueprint).toHaveBeenCalledWith('chapter_1');
  });

  it('shows pending proposals as a non-blocking reminder and returns to the task conversation', async () => {
    const onOpenTask = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      warnings: [{ code: 'pending_proposals', count: 4 }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" onOpenTask={onOpenTask} />);

    const reminder = await screen.findByTestId('delivery-warnings');
    expect(reminder.textContent).toContain('还有 4 条故事提案待审阅');
    expect(reminder.textContent).not.toContain('pending_proposals');
    expect(screen.queryByTestId('delivery-issues')).toBeNull();
    expect(screen.getByTestId('delivery-preflight').textContent).toContain('可以交付：2 章');
    expect(screen.getByTestId('delivery-generate').hasAttribute('disabled')).toBe(false);
    fireEvent.click(within(reminder).getByRole('button', { name: '回到任务对话处理提案' }));
    expect(onOpenTask).toHaveBeenCalledTimes(1);
  });

  it('says no delivery file exists yet when preflight is blocked', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      issues: [{ code: 'no_chapters' }],
    }) as never);
    render(<DeliveryPanel projectId="alpha" />);

    expect(await screen.findByText('先处理上面的问题，再生成交付文件。')).toBeTruthy();
  });
});

describe('controlled app link delivery targeting', () => {
  it('highlights the matching issue row without changing the export selection', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(preview({
      status: 'blocked',
      chapterCount: 1,
      chapters: [{ id: 'chapter_1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' }],
      issues: [{ code: 'chapter_not_completed', chapter_id: 'chapter_1', status: 'drafting' }],
    }) as never);
    useDeliveryStore.getState().setFocusTarget('alpha', {
      chapterId: 'chapter_1',
      issue: 'chapter_not_completed',
    });
    render(<DeliveryPanel projectId="alpha" />);

    const row = await waitFor(() => {
      const found = document.querySelector<HTMLElement>(
        'li[data-delivery-issue-code="chapter_not_completed"][data-delivery-chapter-id="chapter_1"]',
      );
      expect(found).not.toBeNull();
      return found as HTMLElement;
    });
    expect(row.className).toContain('ring-accent');
    expect(useDeliveryStore.getState().selectedChapterIds).toEqual([]);
  });

  it('shows a gentle resolved notice when the old issue is no longer present', async () => {
    render(<DeliveryPanel projectId="alpha" />);
    await screen.findByTestId('delivery-preflight');
    useDeliveryStore.getState().setFocusTarget('alpha', {
      chapterId: 'chapter_1',
      issue: 'chapter_not_completed',
    });
    expect(await screen.findByTestId('delivery-focus-notice')).toBeTruthy();
    expect(screen.getByTestId('delivery-focus-notice').textContent).toContain(
      '对应交付问题已解决，当前可以生成交付文件。',
    );
    fireEvent.click(screen.getByRole('button', { name: '关闭提示' }));
    expect(screen.queryByTestId('delivery-focus-notice')).toBeNull();
  });
});

it('相同章数的交付按历史章节标题辨认，详情给下载文件名而不是机器文件名', async () => {
  const { listDeliveries } = await import('../../services/delivery');
  vi.mocked(listDeliveries).mockResolvedValueOnce({ kind: 'ok', artifacts: [{
    id: 'range-old', artifactId: 'range-old', projectId: 'alpha', format: 'markdown', status: 'generated', hasFile: true,
    title: '定稿时的名字', chapterCount: 2, chapterTitles: ['第一章 旧信', '第三章 潮声'],
    chapterOrderAdjusted: true,
    createdAt: '2026-11-15T10:00:00Z', fileName: 'delivery_range-old.md', byteSize: 2048,
  }] });
  render(<DeliveryPanel projectId="alpha" projectName="后来改的新名字" />);
  const row = await screen.findByTestId('delivery-artifact-row');
  expect(within(row).getByText('定稿时的名字 · 2 章')).toBeTruthy();
  expect(within(row).getByText('第一章 旧信、第三章 潮声')).toBeTruthy();
  expect(within(row).queryByText('delivery_range-old.md')).toBeNull();
  const details = row.querySelector('details')!;
  expect(details.hasAttribute('open')).toBe(false);
  fireEvent.click(within(row).getByText('交付详情'));
  expect(await within(row).findByText('定稿时的名字-第一章至第三章-20261115.md')).toBeTruthy();
  expect(row.textContent).not.toContain('delivery_range-old.md');
  // 旧交付文件内部章序可能不是目录顺序，详情要说明，别让作者以为下载到的是排好的稿。
  expect(within(row).getByText(/文件内章序与上方目录不同/)).toBeTruthy();
  expect(within(row).getByRole('list', { name: '本次交付包含的章节' }).textContent).toContain('第三章 潮声');
  expect(within(row).getByRole('list', { name: '本次交付包含的章节' }).getAttribute('tabindex')).toBe('0');
});

/**
 * 2026-11-22 审计 P2-1：`no_chapters` 是死路。
 *
 * 文案说「请先创建章节」，但面板上只有「重新检查」和灰掉的「生成」——
 * 作者被告诉要做什么，却没有地方去做。这里钉住那条就近入口。
 */
describe('交付预检 · 没有章节时的就近入口', () => {
  it('no_chapters 时给出「去建章节」，点了把作者送到蓝图面', async () => {
    const onOpenBlueprintBook = vi.fn();
    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    render(<DeliveryPanel projectId="alpha" onOpenBlueprintBook={onOpenBlueprintBook} />);

    const action = await screen.findByRole('button', { name: '去建章节' });
    fireEvent.click(action);
    expect(onOpenBlueprintBook).toHaveBeenCalledOnce();
  });

  it('没有接回调时不画这颗按钮（不摆一个点了没反应的入口）', async () => {
    vi.mocked(previewDelivery).mockResolvedValueOnce(
      preview({ status: 'blocked', chapterCount: 0, issues: [{ code: 'no_chapters' }] }) as never,
    );
    render(<DeliveryPanel projectId="alpha" />);
    await screen.findByTestId('delivery-issues');
    expect(screen.queryByRole('button', { name: '去建章节' })).toBeNull();
  });
});

/**
 * 2026-11-24 创作者缺失功能 2：全书字数与目标。
 *
 * 长篇作者靠「全书多少字 / 离目标还差多少」决定今天写不写。
 */
describe('交付面板 · 全书字数', () => {
  it('显示全书字数；设了目标时显示百分比', async () => {
    vi.mocked(fetchWordCount).mockResolvedValue({
      kind: 'ok',
      report: {
        chapters: [{ chapter_id: 'c1', title: '第一章', words: 1200, characters: 1500 }],
        total: { words: 1200, characters: 1500 },
        target: { words: 4000, characters: null },
      },
    });
    render(<DeliveryPanel projectId="alpha" />);

    const counter = await screen.findByTestId('delivery-word-count');
    expect(counter.textContent).toContain('1,200');
    expect(counter.textContent).toContain('4,000');
    expect(counter.textContent).toContain('30%');
  });

  it('没设目标时只显示字数，不显示百分比', async () => {
    vi.mocked(fetchWordCount).mockResolvedValue({
      kind: 'ok',
      report: { chapters: [], total: { words: 800, characters: 900 }, target: null },
    });
    render(<DeliveryPanel projectId="alpha" />);

    const counter = await screen.findByTestId('delivery-word-count');
    expect(counter.textContent).toContain('800');
    expect(counter.textContent).not.toContain('%');
  });

  it('字数读不到时说读不到，不静默消失', async () => {
    // P0-1：以前这条断言的是「不画那一行」—— 于是真实应用上字数 100% 失败时，
    // 作者看到的是「功能没做」，而不是「读不到」。把失败当预期行为钉住，正是它藏了这么久的原因。
    vi.mocked(fetchWordCount).mockResolvedValue({ kind: 'failed', detail: 'http_400' });
    render(<DeliveryPanel projectId="alpha" />);

    const error = await screen.findByTestId('delivery-word-count-error');
    expect(error.textContent).toContain('字数读不到');
    expect(error.textContent).toContain('字数读不到：服务暂时无法完成操作');
    expect(screen.queryByTestId('delivery-word-count')).toBeNull();
  });

  it('填写的出版信息与封面路径透传给 createDelivery', async () => {
    vi.mocked(previewDelivery).mockResolvedValue({
      kind: 'ok',
      preview: { status: 'ready', format: 'epub', chapterCount: 1, chapterOrder: ['ch1.md'], chapters: [], issues: [] },
    });
    vi.mocked(createDelivery).mockResolvedValue({
      kind: 'ok',
      artifact: {
        id: 'del_meta_1',
        artifactId: 'del_meta_1',
        projectId: 'alpha',
        format: 'epub',
        status: 'generated',
        hasFile: true,
        chapterCount: 1,
        createdAt: '2026-12-26T00:00:00Z',
        fileName: 'del_meta_1.epub',
        byteSize: 2048,
      },
    });

    render(<DeliveryPanel projectId="alpha" />);
    await screen.findByTestId('delivery-publication-metadata');
    fireEvent.change(screen.getByLabelText('出版作者'), { target: { value: '林青' } });
    fireEvent.change(screen.getByLabelText('出版简介'), { target: { value: '一部长篇小说。' } });
    fireEvent.change(screen.getByLabelText('出版封面路径'), { target: { value: 'assets/cover.png' } });
    fireEvent.click(await screen.findByTestId('delivery-generate'));

    await waitFor(() =>
      expect(createDelivery).toHaveBeenCalledWith(
        'alpha',
        'markdown',
        undefined,
        expect.objectContaining({
          author: '林青',
          description: '一部长篇小说。',
          coverPath: 'assets/cover.png',
        }),
      ),
    );
  });

  it('forwards allowDrafts when the author checks 包含未完结草稿', async () => {
    vi.mocked(previewDelivery).mockResolvedValue({
      kind: 'ok',
      preview: {
        status: 'ready',
        format: 'markdown',
        chapterCount: 1,
        chapterOrder: ['chapters/c1.md'],
        chapters: [{ id: 'ch_1', title: '第一章', note_path: 'chapters/c1.md', status: 'drafting' }],
        issues: [],
      },
    });
    render(<DeliveryPanel projectId="alpha" />);
    const checkbox = await screen.findByLabelText('包含未完结草稿');
    fireEvent.click(checkbox);
    await waitFor(() =>
      expect(previewDelivery).toHaveBeenCalledWith('alpha', 'markdown', undefined, true),
    );
  });
});
