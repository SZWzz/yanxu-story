import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { BranchSandboxPanel } from './BranchSandboxPanel';

const manifest = {
  project_id: 'default',
  chapter_id: 'ch_8',
  chapter_title: '第8章',
  overdue_thread_count: 1,
  approaching_thread_count: 0,
  resource_snapshot_count: 2,
  depleted_resource_count: 1,
  limited_resource_count: 1,
  cognition_gap_count: 1,
  style_scene_type: 'confrontation',
  style_scene_label: '冲突对峙',
  style_estimated_tokens: 180,
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe('BranchSandboxPanel transparency', () => {
  it('rechecks an unknown proposal result on reopening without repeating the write', async () => {
    const saves: string[] = [];
    const checks: string[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes('context-manifest')) return Response.json(manifest);
      if (url.includes('/latest')) return Response.json({ sandbox: {
        sandbox_id: 'sb_1', project_id: 'default', chapter_id: 'ch_8', freshness: { state: 'fresh' }, generation_source: 'template', context_manifest: manifest,
        branches: [{ id: 'b_1', title: '晚饭', summary: '饭后。', downstream_impact: [], consistency_risks: [] }],
      } });
      if (url.includes('/adopt')) {
        saves.push(JSON.parse(String(init?.body)).operation_id);
        return Response.json({}, { status: 500 });
      }
      if (url.includes('/operations/')) {
        checks.push(url);
        return Response.json({
          project_id: 'default', operation_id: saves[0], status: 'applied', kind: 'stage_proposal',
          receipt: { scope_key: 'chapter:ch_8', proposal: {
            id: 'draft_1', source: { kind: 'branch_sandbox', id: 'sb_1', hash: 'b_1', beats_mode: 'append' },
          } },
        });
      }
      return Response.json({}, { status: 404 });
    });
    const { unmount } = render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen />);
    fireEvent.click(await screen.findByRole('button', { name: '存为蓝图提案' }));
    await screen.findByRole('button', { name: '核对保存结果' });
    unmount();
    const refreshed = vi.fn();
    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen onAdoptedDraft={refreshed} />);
    expect((await screen.findByRole('button', { name: '存为蓝图提案' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '核对保存结果' }));
    await waitFor(() => expect(refreshed).toHaveBeenCalledOnce());
    expect(saves).toHaveLength(1);
    expect(checks[0]).toContain('/operations/' + saves[0]);
    expect(screen.queryByRole('button', { name: '核对保存结果' })).toBeNull();
    expect((screen.getByRole('button', { name: '已存为蓝图提案' }) as HTMLButtonElement).disabled).toBe(true);
  });
  it('can compare the author’s own options and keeps a late earlier comparison out of the way', async () => {
    const requests: Array<Record<string, unknown>> = [];
    let resolveLatest!: (response: Response) => void;
    const latest = new Promise<Response>((resolve) => { resolveLatest = resolve; });
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      if (String(input).includes('context-manifest')) return Response.json(manifest);
      if (String(input).includes('/latest')) return latest;
      requests.push(JSON.parse(String(init?.body)));
      return Response.json({ generation_source: 'manual', context_manifest: manifest, branches: [] });
    });
    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen />);
    fireEvent.click(await screen.findByText('我有几种想法'));
    const field = screen.getByLabelText('每行写一种走向');
    fireEvent.change(field, { target: { value: '留下\n 离开\n折返\n挂起' } });
    fireEvent.click(screen.getByRole('button', { name: '试试不同写法' }));
    expect(requests).toHaveLength(0);
    expect(screen.getByRole('status').textContent).toContain('两到三种');
    fireEvent.change(field, { target: { value: '留下\n 离开\n' } });
    fireEvent.click(screen.getByRole('button', { name: '试试不同写法' }));
    await screen.findByTestId('branch-sandbox-source-badge');
    expect(requests[0]?.custom_scenarios).toEqual(['留下', '离开']);
    expect(requests[0]?.mode).toBe('template');
    await act(async () => resolveLatest(Response.json({ sandbox: { generation_source: 'model', context_manifest: manifest, branches: [] } })));
    expect(screen.getByTestId('branch-sandbox-source-badge').textContent).toContain('自己写的走向');
  });
  it('shows the original scene once and does not repeat the question or the author’s options', async () => {
    const scene = '收碗。她把碗摆回桌上。';
    const question = '让她离开吗？';
    const context = { ...manifest, chapter_scenes: [scene] };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
      if (String(input).includes('context-manifest')) return Response.json(context);
      return Response.json({ sandbox: {
        sandbox_id: 'sb_1', project_id: 'default', chapter_id: 'ch_8', freshness: { state: 'fresh' }, generation_source: 'template', context_manifest: context, prompt_hint: question,
        adopted_branch_id: 'b_2',
        branches: [
          { id: 'b_1', title: '沉默', summary: question + '\n做一个动作。', downstream_impact: [], consistency_risks: [] },
          { id: 'b_2', title: '留下', summary: '留下', downstream_impact: [], consistency_risks: [] },
        ],
      } });
    });
    const trial = vi.fn();
    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen onPrefillTrial={trial} />);
    await screen.findByRole('heading', {name: '沉默'});
    expect(screen.getByText(scene)).toBeTruthy();
    expect(screen.getAllByText(/让她离开吗/)).toHaveLength(1);
    expect(screen.getAllByRole('heading', {name: '留下'})).toHaveLength(1);
    expect(screen.getByText('上次存为提案的走向')).toBeTruthy();
    fireEvent.click(screen.getAllByRole('button', { name: '试写这一场' })[1]!);
    const text = trial.mock.calls[0]?.[0];
    expect(text).toContain(scene);
    expect(text).toContain(question);
    expect(text.match(/留下/g)).toHaveLength(1);
  });
  it('starts with the story and an open question, carries only the current chapter into a comparison', async () => {
    const requests: Array<Record<string, unknown>> = [];
    const question = '父亲要不要点破？';
    const chapter = { ...manifest, chapter_direction: '女儿放下了包。' };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      if (String(input).includes('context-manifest')) return Response.json(chapter);
      if (String(input).includes('/latest')) return Response.json({ sandbox: null });
      requests.push(JSON.parse(String(init?.body)));
      return Response.json({
        sandbox_id: 'sandbox1', chapter_id: 'ch_8', project_id: 'default',
        generation_source: 'template', prompt_hint: question, context_manifest: chapter,
        branches: [
          { id: 'a', title: '沉默', summary: '父亲不说话。', downstream_impact: [], status_tag: 'recommended', consistency_risks: [] },
          { id: 'b', title: '闲聊', summary: '聊起家常。', downstream_impact: [], status_tag: 'high_conflict', consistency_risks: ['这封信已经寄出'] },
        ],
      });
    });
    const { rerender } = render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen />);
    expect(await screen.findByText('女儿放下了包。')).toBeTruthy();
    expect(screen.queryByText(/Token/)).toBeNull();
    expect(screen.queryByLabelText('节拍合并方式')).toBeNull();
    const field = screen.getByRole('textbox', { name: '你想试试哪种变化？' });
    fireEvent.change(field, { target: { value: question } });
    fireEvent.change(screen.getByLabelText('推演来源'), { target: { value: 'template' } });
    fireEvent.click(screen.getByRole('button', { name: '试试不同写法' }));
    expect(await screen.findByRole('heading', {name: '沉默'})).toBeTruthy();
    expect(requests).toEqual([{ mode: 'template', prompt_hint: question }]);
    expect(screen.queryByText('推荐')).toBeNull();
    expect(screen.getByText('这封信已经寄出')).toBeTruthy();
    expect(screen.getByTestId('branch-sandbox-source-badge').textContent).toContain('本地模板');
    rerender(<BranchSandboxPanel projectId="default" chapterId="ch_9" defaultOpen />);
    expect(screen.queryByText('沉默')).toBeNull();
    expect((screen.getByRole('textbox', { name: '你想试试哪种变化？' }) as HTMLTextAreaElement).value).toBe('');
  });
  it('shows model source badge when generated by a real model', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('context-manifest')) {
        return new Response(JSON.stringify(manifest), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return new Response(
        JSON.stringify({
          sandbox_id: 'sbx_1',
          project_id: 'default',
          chapter_id: 'ch_8',
          read_only: true,
          generation_source: 'model',
          model: 'stub-branch-model',
          provider: 'openai',
          fallback_reason: '',
          context_manifest: manifest,
          branches: [
            {
              id: 'branch_1',
              title: '隐蔽换手',
              summary: '试探而不暴露底牌。',
              status_tag: 'recommended',
              downstream_impact: ['守住认知差'],
              consistency_risks: ['边界安全'],
              suggested_direction: '先试探',
            },
          ],
          adopted_branch_id: null,
          created_at: '2026-12-26T00:00:00Z',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });

    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen />);
    fireEvent.click(await screen.findByRole('button', { name: '试试不同写法' }));
    expect((await screen.findByTestId('branch-sandbox-source-badge')).textContent).toContain('模型推演 · stub-branch-model');
    expect(screen.queryByTestId('branch-sandbox-fallback-reason')).toBeNull();
  });

  it('shows offline template badge and fallback reason when auto falls back', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('context-manifest')) {
        return new Response(JSON.stringify(manifest), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return new Response(
        JSON.stringify({
          sandbox_id: 'sbx_2',
          project_id: 'default',
          chapter_id: 'ch_8',
          read_only: true,
          generation_source: 'template_fallback',
          model: '',
          provider: '',
          fallback_reason: 'provider_unavailable',
          context_manifest: manifest,
          branches: [],
          adopted_branch_id: null,
          created_at: '2026-12-26T00:00:00Z',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });

    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen />);
    fireEvent.click(await screen.findByRole('button', { name: '试试不同写法' }));
    expect((await screen.findByTestId('branch-sandbox-source-badge')).textContent).toContain('本地模板');
    expect((await screen.findByTestId('branch-sandbox-fallback-reason')).textContent).toContain('没有可用的模型');
  });

  it('surfaces explicit error in model-only mode', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('context-manifest')) {
        return new Response(JSON.stringify(manifest), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return new Response(
        JSON.stringify({ detail: { code: 'provider_unavailable', message: '没有配置可用的 Agent 模型服务' } }),
        { status: 503, headers: { 'Content-Type': 'application/json' } },
      );
    });

    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen />);
    fireEvent.change(await screen.findByLabelText('推演来源'), { target: { value: 'model' } });
    fireEvent.click(screen.getByRole('button', { name: '试试不同写法' }));
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('没有配置可用的 Agent 模型服务'));
  });

  it('restores the latest sandbox on mount and sends beats_mode (default append)', async () => {
    const adoptPayloads: Array<Record<string, unknown>> = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes('context-manifest')) {
        return new Response(JSON.stringify(manifest), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (url.includes('branch-sandbox/latest')) {
        return new Response(
          JSON.stringify({
            sandbox: {
              sandbox_id: 'sbx_latest', freshness: { state: 'fresh' },
              project_id: 'default',
              chapter_id: 'ch_8',
              read_only: true,
              generation_source: 'template',
              model: '',
              provider: '',
              fallback_reason: 'author_selected_template',
              context_manifest: manifest,
              branches: [
                {
                  id: 'branch_1',
                  title: '已保存的分支',
                  summary: '挂载后自动恢复',
                  status_tag: 'recommended',
                  downstream_impact: ['保留原节拍'],
                  consistency_risks: ['边界安全'],
                  suggested_direction: '稳妥推进',
                },
              ],
              adopted_branch_id: null,
              created_at: '2026-12-26T00:00:00Z',
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/adopt')) {
        adoptPayloads.push(JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>);
        return new Response(
          JSON.stringify({
            sandbox_id: 'sbx_latest',
            branch_id: 'branch_1',
            draft: { draft_id: 'draft_9', scope_key: 'chapter:ch_8', revision: 1, status: 'proposed' },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 404 });
    });

    const trial = vi.fn();
    const plan = vi.fn();
    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen onPrefillTrial={trial} onPrefillAgent={plan} />);
    expect(await screen.findByText('已保存的分支')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '试写这一场' }));
    expect(trial.mock.calls[0]?.[0]).toContain('稳妥推进');
    expect(trial.mock.calls[0]?.[0]).toContain('挂载后自动恢复');
    expect(trial.mock.calls[0]?.[0]).toContain('不改正文');
    expect(plan).not.toHaveBeenCalled();
    expect(adoptPayloads).toHaveLength(0);

    const extra = screen.getByText('看后果与来源');
    expect(extra.closest('details')?.open).toBe(false);
    fireEvent.click(extra);
    fireEvent.click(screen.getByRole('button', { name: '按此编排整章' }));
    expect(plan.mock.calls[0]?.[0]).toContain('等我确认');
    expect(adoptPayloads).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: '存为蓝图提案' }));
    await waitFor(() => expect(adoptPayloads).toHaveLength(1));
    expect(adoptPayloads[0]?.beats_mode).toBe('append');
    expect(screen.getByRole('status').textContent).not.toContain('draft_9');
    expect((screen.getByRole('button', { name: '已存为蓝图提案' }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(screen.getByLabelText('节拍合并方式'), { target: { value: 'replace' } });
    fireEvent.click(screen.getByRole('button', { name: '存为蓝图提案' }));
    await waitFor(() => expect(adoptPayloads).toHaveLength(2));
    expect(adoptPayloads[1]?.beats_mode).toBe('replace');
  });

  it('shows a prominent stale badge when the sandbox freshness reports canon changed', async () => {
    const staleManifest = { ...manifest, cognition_gap_count: 99, resource_snapshot_count: 88 };
    const adoptPayloads: Array<Record<string, unknown>> = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes('context-manifest')) {
        return new Response(JSON.stringify(manifest), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (url.includes('branch-sandbox/latest')) {
        return new Response(
          JSON.stringify({
            sandbox: {
              sandbox_id: 'sbx_stale',
              project_id: 'default',
              chapter_id: 'ch_8',
              read_only: true,
              generation_source: 'template_fallback',
              model: '',
              provider: '',
              fallback_reason: 'provider_timeout: deadline exceeded',
              context_manifest: staleManifest,
              branches: [
                {
                  id: 'branch_1',
                  title: '过期的分支',
                  summary: '设定后来变了',
                  status_tag: 'recommended',
                  downstream_impact: ['旧影响'],
                  consistency_risks: ['旧校验'],
                  suggested_direction: '稳妥推进',
                },
              ],
              adopted_branch_id: null,
              created_at: '2026-12-26T00:00:00Z',
              freshness: { state: 'stale', reason: 'blueprint_revision_changed' },
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/adopt')) {
        adoptPayloads.push(JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>);
        return new Response(
          JSON.stringify({
            sandbox_id: 'sbx_stale',
            branch_id: 'branch_1',
            draft: { draft_id: 'draft_stale', scope_key: 'chapter:ch_8', revision: 1, status: 'proposed' },
            freshness: { state: 'fresh', reason: '' },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 404 });
    });

    render(<BranchSandboxPanel projectId="default" chapterId="ch_8" defaultOpen />);
    expect(await screen.findByText('过期的分支')).toBeTruthy();
    const badge = screen.getByTestId('branch-sandbox-stale-badge');
    expect(badge.textContent).toContain('推演依据有改动，请重新核对');
    expect(screen.getByTestId('branch-sandbox-stale-hint').textContent).toContain('重新推演');
    // Fallback reason translates provider_timeout prefix cleanly.
    const fallbackText = screen.getByTestId('branch-sandbox-fallback-reason').textContent ?? '';
    expect(fallbackText).toContain('等待模型回复超时，请稍后重试');
    expect(fallbackText).not.toContain('provider_timeout');
    // Live manifest is preferred over stale sandbox context_manifest.
    const manifestBar = screen.getByTestId('context-manifest-bar').textContent ?? '';
    expect(manifestBar).toContain('角色当前资源 2 项');
    expect(manifestBar).not.toContain('88');

    // Adopting a stale branch requires explicit confirmation.
    fireEvent.click(screen.getByRole('button', { name: '保留旧版想法' }));
    expect(adoptPayloads).toHaveLength(0);
    expect(screen.getByTestId('stale-adopt-confirm')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '确认存为提案' }));
    await waitFor(() => expect(adoptPayloads).toHaveLength(1));
    await waitFor(() => expect(screen.queryByTestId('branch-sandbox-stale-badge')).toBeNull());
  });
});

it('从协作结果只打开指定轮次，保留备选不再生成', async () => {
  const req: string[] = [];
  const result = {
    project_id: 'default', chapter_id: 'ch_8', sandbox_id: 'sb_9', generation_source: 'team', context_manifest: manifest,
    branches: [{ id: 'b1', title: '先开口', summary: '饭后她望向渡口。', downstream_impact: [], consistency_risks: [] }],
  };
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.includes('context-manifest')) return Response.json(manifest);
    req.push(url);
    if (url.includes('/sb_9/keep')) {
      expect(JSON.parse(String(init?.body))).toEqual({ branch_id: 'b1', keep: true });
      return Response.json({ ...result, kept_branch_ids: ['b1'] });
    }
    return Response.json(result);
  });
  render(<BranchSandboxPanel projectId="default" chapterId="ch_8" initialRound="sb_9" defaultOpen />);
  fireEvent.click(await screen.findByRole('button', { name: '留作备选' }));
  await screen.findByRole('button', { name: '取消保留' });
  expect(req).toHaveLength(2);
  expect(req.every(url => url.includes('/sb_9'))).toBe(true);
});
