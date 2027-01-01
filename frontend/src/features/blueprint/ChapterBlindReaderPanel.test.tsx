import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { invalidateChapterRead } from '../../state/chapterReadVersions';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ChapterBlindReaderPanel } from './ChapterBlindReaderPanel';
import * as services from './services';
import type { ChapterBlindReaderResult } from './types';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchLatestBlindReader: vi.fn(),
    runChapterBlindReader: vi.fn(),
    waiveSeamFinding: vi.fn(),
  };
});

function makeReview(overrides: Partial<ChapterBlindReaderResult> = {}): ChapterBlindReaderResult {
  return {
    audit_id: 'audit-blind-1',
    chapter_id: 'ch-2',
    chapter_revision_id: 'rev-2',
    persona: 'general_first_reader',
    persona_label: '普通首读读者',
    window_chapter_ids: ['ch-1', 'ch-2'],
    model: 'stub',
    provider: 'openai',
    summary: '整体入戏，但有一处提前泄底让读者失去好奇。',
    channels: {
      transportation: [
        { quote: '船底又响了。', paragraph_index: 2, reaction: '被悬念带进场景。', signal: 'positive' },
      ],
      aesthetic: [
        { quote: '像有人在外面敲。', paragraph_index: 4, reaction: '意象清冷。', signal: 'positive' },
      ],
      social_simulation: [
        { quote: '林夜压低声音', paragraph_index: 2, reaction: '人物关系有张力。', signal: 'positive' },
      ],
      curiosity_prediction: [
        { quote: '船底又响了。', paragraph_index: 2, reaction: '提前猜出结局。', signal: 'spoiler_risk' },
      ],
      flow: [
        { quote: '耳边只有水声', paragraph_index: 3, reaction: '读起来顺畅。', signal: 'positive' },
      ],
    },
    findings: [
      {
        id: 'finding-1',
        audit_id: 'audit-blind-1',
        rule_id: 'reader.curiosity_prediction.spoiler_risk',
        severity: 'warning',
        message: '盲读通道「好奇与预测」反馈（spoiler_risk）：提前猜出结局。',
        waived: false,
        waivers: [],
      },
    ],
    freshness: { state: 'fresh', reason: '' },
    created_at: '2026-12-29T12:00:00+00:00',
    ...overrides,
  };
}

describe('ChapterBlindReaderPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('按报告展示实际读到的章节和节选，调整下次章数不改动已有报告', async () => {
    vi.mocked(services.fetchLatestBlindReader).mockResolvedValueOnce({
      kind: 'ok',
      value: { blind_reader: makeReview({
        window_chapters: 3,
        window_coverage: [
          { chapter_id: 'ch-1', title: '夜渡', read_chars: 1800, total_chars: 7300 },
          { chapter_id: 'ch-2', title: '抵岸', read_chars: 800, total_chars: 800 },
        ],
      }) },
    });
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    const coverage = await screen.findByText(/实际阅读 2 章/);
    expect(coverage.textContent).toContain('1 章仅取首尾');
    fireEvent.change(screen.getByLabelText('读最近几章'), { target: { value: '5' } });
    fireEvent.click(coverage);
    expect(screen.getByText(/夜渡/).parentElement?.textContent).toContain('1800 / 7300');
    expect(screen.getByText(/抵岸/).parentElement?.textContent).toContain('全文');
  });

  it('从历史盲读恢复阅读章数，手动调整后刷新不覆盖，换章重新读取', async () => {
    vi.mocked(services.fetchLatestBlindReader)
      .mockResolvedValueOnce({ kind: 'ok', value: { blind_reader: makeReview({ window_chapters: 2 }) } })
      .mockResolvedValueOnce({ kind: 'ok', value: { blind_reader: makeReview({
        window_chapters: 2, freshness: { state: 'stale', reason: 'reader_window_changed' },
      }) } })
      .mockResolvedValueOnce({ kind: 'ok', value: { blind_reader: null } });
    const view = render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    await screen.findByTestId('blind-reader-summary');
    const windowSize = () => (screen.getByLabelText('读最近几章') as HTMLSelectElement).value;
    expect(windowSize()).toBe('2');
    fireEvent.change(screen.getByLabelText('读最近几章'), {target:{value:'1'}});
    fireEvent.click(screen.getByRole('button', {name:'刷新'}));
    await screen.findByText(/盲读范围内的章节已变化/);
    expect(windowSize()).toBe('1');
    view.rerender(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-3" />);
    await screen.findByText('尚未执行盲读审稿');
    expect(windowSize()).toBe('3');
  });

  it('刷新盲读报告时保留未提交的画像，不能忽略过期的反馈', async () => {
    vi.mocked(services.fetchLatestBlindReader)
      .mockResolvedValueOnce({kind:'ok',value:{blind_reader:null}})
      .mockResolvedValueOnce({kind:'ok', value:{blind_reader:makeReview({
        freshness: {state:'stale', reason:'chapter_revision_changed'},
      })}});
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    await screen.findByText('尚未执行盲读审稿');
    fireEvent.change(screen.getByLabelText('读者画像'), {target: {value:'custom'}});
    fireEvent.change(screen.getByLabelText(/自定义画像说明/), {target: {value:'喜欢留白的读者'}});
    act(() => invalidateChapterRead('proj-1','ch-2'));
    await screen.findByText('已过期，正文已修改');
    expect(screen.getByDisplayValue('喜欢留白的读者')).toBeTruthy();
    expect(screen.queryByRole('button',{name:'忽略这条提醒'})).toBeNull();
  });

  it('迟到的盲读查询不能覆盖刚完成的审稿', async () => {
    let resolve!: (result: Awaited<ReturnType<typeof services.fetchLatestBlindReader>>) => void;
    vi.mocked(services.fetchLatestBlindReader).mockReturnValueOnce(new Promise(done => { resolve = done; }));
    vi.mocked(services.runChapterBlindReader).mockResolvedValue({ kind:'ok', blindReader:makeReview({summary:'新盲读意见'}) });
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    fireEvent.click(screen.getByRole('button',{name:'运行盲读审稿'}));
    await screen.findByText('新盲读意见');
    await act(async () => resolve({kind:'ok', value:{blind_reader:null}}));
    expect(screen.getByText('新盲读意见')).toBeTruthy();
  });

  it('renders five channels and highlights spoiler_risk items', async () => {
    vi.mocked(services.fetchLatestBlindReader).mockResolvedValue({
      kind: 'ok',
      value: { blind_reader: makeReview() },
    });
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    await waitFor(() => {
      expect(screen.getByTestId('blind-reader-summary').textContent).toContain('整体入戏');
    });
    for (const channel of ['transportation', 'aesthetic', 'social_simulation', 'curiosity_prediction', 'flow']) {
      expect(screen.getByTestId(`blind-channel-${channel}`)).toBeTruthy();
    }
    const spoiler = screen.getByTestId('blind-channel-curiosity_prediction').querySelector(
      '[data-testid="blind-channel-item-spoiler_risk"]',
    );
    expect(spoiler?.textContent).toContain('泄底风险');
    expect(spoiler?.textContent).toContain('提前猜出结局');
    expect(spoiler?.className).toContain('text-red');
    const finding = screen.getByTestId('blind-finding-finding-1');
    expect(finding.textContent).toContain('警告');
    expect(finding.textContent).toContain('剧透风险');
    expect(finding.textContent).not.toContain('spoiler_risk');
  });

  it('switches persona and triggers a blind-reader run with selected persona and window', async () => {
    vi.mocked(services.fetchLatestBlindReader).mockResolvedValue({
      kind: 'ok',
      value: { blind_reader: null },
    });
    vi.mocked(services.runChapterBlindReader).mockResolvedValue({
      kind: 'ok',
      blindReader: makeReview({ persona: 'jinjiang_emotion', persona_label: '晋江情感向读者' }),
    });
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    await waitFor(() => {
      expect(screen.getByText('尚未执行盲读审稿')).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText('读者画像'), { target: { value: 'jinjiang_emotion' } });
    fireEvent.change(screen.getByLabelText('读最近几章'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: '运行盲读审稿' }));
    await waitFor(() => {
      expect(services.runChapterBlindReader).toHaveBeenCalledWith('proj-1', 'ch-2', {
        persona: 'jinjiang_emotion',
        customPersonaNote: undefined,
        windowChapters: 2,
      });
      expect(screen.getByTestId('blind-reader-persona-badge').textContent).toContain('晋江情感向读者');
    });
  });

  it('requires a custom persona note when custom persona is selected', async () => {
    vi.mocked(services.fetchLatestBlindReader).mockResolvedValue({
      kind: 'ok',
      value: { blind_reader: null },
    });
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    await waitFor(() => {
      expect(screen.getByText('尚未执行盲读审稿')).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText('读者画像'), { target: { value: 'custom' } });
    fireEvent.click(screen.getByRole('button', { name: '运行盲读审稿' }));
    await waitFor(() => {
      expect(screen.getByTestId('blind-reader-error').textContent).toContain('必须填写画像说明');
    });
    expect(services.runChapterBlindReader).not.toHaveBeenCalled();
  });

  it('surfaces explicit failure when provider is unavailable and shows stale state', async () => {
    vi.mocked(services.fetchLatestBlindReader).mockResolvedValue({
      kind: 'ok',
      value: { blind_reader: makeReview({ freshness: { state: 'stale', reason: 'chapter_revision_changed' } }) },
    });
    vi.mocked(services.runChapterBlindReader).mockResolvedValue({
      kind: 'failed',
      code: 'provider_unavailable',
      message: '未配置可用模型服务。',
    });
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    await waitFor(() => {
      expect(screen.getByText('已过期，正文已修改')).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: '运行盲读审稿' }));
    await waitFor(() => {
      expect(screen.getByTestId('blind-reader-error').textContent).toContain('模型服务暂不可用');
    });
  });

  it('waives a blind-reader finding and notifies parent', async () => {
    vi.mocked(services.fetchLatestBlindReader).mockResolvedValue({
      kind: 'ok',
      value: { blind_reader: makeReview() },
    });
    vi.mocked(services.waiveSeamFinding).mockResolvedValue({
      kind: 'ok',
      waiver: { id: 'waiver-1', finding_id: 'finding-1', reason: '作者确认此反馈为有意设计', scope: 'chapter' },
    });
    const onAuditChanged = vi.fn();
    render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" onAuditChanged={onAuditChanged} />);
    await screen.findByTestId('blind-finding-finding-1');

    fireEvent.click(screen.getByRole('button', { name: '忽略这条提醒' }));
    await waitFor(() => {
      expect(services.waiveSeamFinding).toHaveBeenCalledWith('proj-1', 'finding-1', '作者确认此反馈为有意设计');
      expect(screen.getByTestId('blind-finding-finding-1').textContent).toContain('已忽略');
      expect(onAuditChanged).toHaveBeenCalledTimes(1);
    });
  });

  it('resets stale review, persona, custom note, and error on chapter switch', async () => {
    vi.mocked(services.fetchLatestBlindReader)
      .mockResolvedValueOnce({
        kind: 'ok',
        value: {
          blind_reader: makeReview({
            persona: 'custom',
            persona_label: '自定义画像',
            custom_persona_note: '偏爱悬疑反转',
          }),
        },
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        value: { blind_reader: null },
      });
    const { rerender } = render(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-2" />);
    await screen.findByTestId('blind-reader-summary');
    expect((screen.getByLabelText('读者画像') as HTMLSelectElement).value).toBe('custom');

    rerender(<ChapterBlindReaderPanel projectId="proj-1" chapterId="ch-3" />);
    await waitFor(() => {
      expect(screen.queryByTestId('blind-reader-summary')).toBeNull();
      expect((screen.getByLabelText('读者画像') as HTMLSelectElement).value).toBe('general_first_reader');
    });
  });
});
