import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';

import { MaterialCandidatePreview } from './MaterialCandidatePreview';

function jsonResponse(payload: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
  } as unknown as Response;
}

const ENTITY: StoryEntityRow = {
  id: 'ent_1', project_id: 'alpha', kind: 'character', name: '林默', summary: '旧简介',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_1', source_stamp: null,
  created_at: '', updated_at: '2026-10-05T00:00:00Z',
};

const ROW = {
  proposal_id: 'proposal_1',
  entity_id: 'ent_1',
  kind: 'material_update',
  status: 'pending',
  source_revision: 'rev_1',
  reason: '整理',
  changed_fields: ['name', 'summary'],
  new_attribute_suggestions: 1,
  applyable: true,
  created_at: '',
  updated_at: '',
};

const PREVIEW = {
  proposal_id: 'proposal_1',
  entity_id: 'ent_1',
  status: 'pending',
  source_revision: 'rev_1',
  entity_revision: 'rev_1',
  updated_at: '2026-10-05T00:00:00Z',
  preview_hash: 'sha256:preview',
  available_paths: ['name', 'summary'],
  selected_paths: ['name', 'summary'],
  fields: [
    { path: 'name', label: '名称', before: '林默', after: '苏砚' },
    { path: 'summary', label: '简介', before: '旧简介', after: '候选简介' },
  ],
  requested: { name: '苏砚', summary: '候选简介' },
  new_attribute_suggestions: [{ name: '出身', kind: 'text', note: '' }],
  suggestions_state: 'author_only',
  applyable: true,
  blocked_reason: null,
};

function renderSection(
  handlers: {
    onCandidates?: (url: string) => Response;
    onPreview?: (url: string) => Response | Promise<Response>;
    onApply?: (url: string, body: Record<string, unknown>) => Response;
    onReject?: (url: string, body: Record<string, unknown>) => Response;
    onCreateField?: (url: string, body: Record<string, unknown>) => Response;
  } = {},
  props: Partial<Parameters<typeof MaterialCandidatePreview>[0]> = {},
) {
  const calls: { url: string; body: unknown; method: string }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, body, method: init?.method ?? 'GET' });
    if (url.includes('/apply')) {
      return handlers.onApply?.(url, body) ?? jsonResponse({
        replayed: false,
        proposal_id: 'proposal_1',
        selection_proposal_id: 'selection_1',
        story_commit_id: 'commit_1',
        entity: ENTITY,
        applied_paths: ['name', 'summary'],
        pending_suggestions: [],
        preview_hash: 'sha256:preview',
      });
    }
    if (url.includes('/preview')) {
      return handlers.onPreview?.(url) ?? jsonResponse({
        ...PREVIEW,
        selected_paths: new URL(url, 'http://localhost').searchParams.get('selected_paths')?.split(',') ?? PREVIEW.selected_paths,
      });
    }
    if (url.includes('/proposals/')) {
      return handlers.onReject?.(url, body) ?? jsonResponse({ id: 'proposal_1', status: 'rejected' });
    }
    if (url.includes('/materials/fields')) {
      return handlers.onCreateField?.(url, body) ?? jsonResponse({
        id: 'mfield_new', type_key: 'builtin:character', owner_entity_id: null, label: '出身',
        value_type: 'text', config: {}, active: true, sort_order: 1, revision_id: 'frev',
        is_private: false,
      });
    }
    return handlers.onCandidates?.(url) ?? jsonResponse({ candidates: [ROW] });
  });
  vi.stubGlobal('fetch', fetchMock);
  const onEntityReloaded = vi.fn();
  const onFieldsChanged = vi.fn();
  const view = render(
    <MaterialCandidatePreview
      projectId="alpha"
      entity={ENTITY}
      onEntityReloaded={onEntityReloaded}
      onFieldsChanged={onFieldsChanged}
      {...props}
    />,
  );
  return { ...view, calls, fetchMock, onEntityReloaded, onFieldsChanged };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('MaterialCandidatePreview', () => {
  it('没有候选就整块不画', async () => {
    renderSection({ onCandidates: () => jsonResponse({ candidates: [] }) });

    await waitFor(() => expect(screen.queryByLabelText('资料候选')).toBeNull());
    expect(screen.queryByRole('button', { name: '采用所选' })).toBeNull();
  });

  it('画出候选的 before/after，并说明新属性只是建议', async () => {
    renderSection();

    expect(await screen.findByText('助手建议的资料修改（尚未采用）')).toBeTruthy();
    expect(screen.getByText('旧简介')).toBeTruthy();
    expect(screen.getByText('候选简介')).toBeTruthy();
    expect(screen.getByTestId('material-candidate-suggestions').textContent).toContain('出身');
    expect(screen.getByText(/不会被自动采用/)).toBeTruthy();
  });

  it('展示并逐项采用稳定 builtin 档案字段，列表值使用中文分隔', async () => {
    const profilePreview = {
      ...PREVIEW,
      available_paths: ['builtin:appearance', 'builtin:aliases'],
      selected_paths: ['builtin:appearance', 'builtin:aliases'],
      fields: [
        { path: 'builtin:appearance', label: '外貌', before: '旧外貌', after: '银灰色长发' },
        { path: 'builtin:aliases', label: '术语别名', before: [], after: ['雾港', '北岸旧城'] },
      ],
      requested: {
        'builtin:appearance': '银灰色长发',
        'builtin:aliases': ['雾港', '北岸旧城'],
      },
    };
    const { calls } = renderSection({
      onCandidates: () => jsonResponse({
        candidates: [{ ...ROW, changed_fields: ['builtin:appearance', 'builtin:aliases'] }],
      }),
      onPreview: (url) => jsonResponse({
        ...profilePreview,
        selected_paths: new URL(url, 'http://localhost').searchParams.get('selected_paths')?.split(','),
      }),
    });
    await screen.findByText('雾港、北岸旧城');
    expect(screen.getByText('旧外貌')).toBeTruthy();
    expect(screen.getByText('银灰色长发')).toBeTruthy();

    fireEvent.click(screen.getByLabelText('采用外貌'));
    await waitFor(() => {
      const previews = calls.filter((call) => call.url.includes('/preview'));
      expect(previews.at(-1)?.url).toContain('selected_paths=builtin%3Aaliases');
    });
    fireEvent.click(screen.getByRole('button', { name: '采用所选' }));
    await waitFor(() => expect(calls.some((call) => call.url.includes('/apply'))).toBe(true));
    const applyCall = calls.find((call) => call.url.includes('/apply'));
    expect(applyCall?.body).toMatchObject({ selected_paths: ['builtin:aliases'] });
  });

  it('改选后的预览还未返回时不能用上次的指纹提交', async () => {
    let finish!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => { finish = resolve; });
    const { calls } = renderSection({
      onPreview: (url) => url.includes('selected_paths=summary') ? pending : jsonResponse(PREVIEW),
    });
    await screen.findByText('候选简介');
    fireEvent.click(screen.getByLabelText('采用名称'));
    const apply = screen.getByRole('button', { name: '采用所选' }) as HTMLButtonElement;
    expect(apply.disabled).toBe(true);
    fireEvent.click(apply);
    expect(calls.filter(({ url }) => url.includes('/apply'))).toHaveLength(0);

    finish(jsonResponse({ ...PREVIEW, selected_paths: ['summary'], preview_hash: 'sha256:summary-only' }));
    await waitFor(() => expect(apply.disabled).toBe(false));
    fireEvent.click(apply);
    await waitFor(() => expect(calls.find(({ url }) => url.includes('/apply'))?.body).toMatchObject({
      selected_paths: ['summary'], preview_hash: 'sha256:summary-only', entity_revision: 'rev_1',
    }));
  });

  it('只发作者勾中的字段，并带上预览的版本与指纹', async () => {
    const { calls } = renderSection();
    await screen.findByText('助手建议的资料修改（尚未采用）');

    fireEvent.click(screen.getByLabelText('采用名称'));

    const applyCall = () =>
      calls.find((call) => call.url.includes('/apply')) as { url: string; body: Record<string, unknown> };
    // 取消勾选会重新取一次预览（指纹跟着选的那一版走）。
    await waitFor(() => {
      const previews = calls.filter((call) => call.url.includes('/preview'));
      expect(previews.at(-1)?.url).toContain('selected_paths=summary');
    });
    fireEvent.click(screen.getByRole('button', { name: '采用所选' }));

    await waitFor(() => expect(applyCall()).toBeTruthy());
    expect(applyCall().body).toMatchObject({
      selected_paths: ['summary'],
      entity_revision: 'rev_1',
      preview_hash: 'sha256:preview',
    });
  });

  it('一个字段都不勾时采用按钮不可点', async () => {
    renderSection();
    await screen.findByText('助手建议的资料修改（尚未采用）');

    fireEvent.click(screen.getByLabelText('采用名称'));
    fireEvent.click(screen.getByLabelText('采用简介'));

    const button = screen.getByRole('button', { name: '采用所选' }) as HTMLButtonElement;
    await waitFor(() => expect(button.disabled).toBe(true));
  });

  it('采用成功后把最新版本交回面板', async () => {
    const { onEntityReloaded } = renderSection({
      onApply: () =>
        jsonResponse({
          replayed: false,
          proposal_id: 'proposal_1',
          selection_proposal_id: 'proposal_2',
          story_commit_id: 'commit_1',
          entity: { ...ENTITY, summary: '候选简介', revision_id: 'rev_2' },
          applied_paths: ['summary'],
          pending_suggestions: [],
          preview_hash: 'sha256:preview',
        }),
    });
    await screen.findByText('助手建议的资料修改（尚未采用）');

    fireEvent.click(screen.getByRole('button', { name: '采用所选' }));

    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalled());
    expect(onEntityReloaded.mock.calls[0][0]).toMatchObject({ revision_id: 'rev_2' });
  });

  it('预览过期时先重读再说，不谎报成功', async () => {
    renderSection({
      onApply: () => jsonResponse({ detail: { code: 'candidate_stale', message: '过期' } }, 409),
    });
    await screen.findByText('助手建议的资料修改（尚未采用）');

    fireEvent.click(screen.getByRole('button', { name: '采用所选' }));

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/已过期，已重新读取/)).toBeTruthy();
  });

  it('结果未知时只提示核对，不重发', async () => {
    const { calls } = renderSection({
      onApply: () => jsonResponse({ detail: 'unknown' }, 503),
    });
    await screen.findByText('助手建议的资料修改（尚未采用）');
    const appliesBefore = calls.filter((call) => call.url.includes('/apply')).length;

    fireEvent.click(screen.getByRole('button', { name: '采用所选' }));

    expect(await screen.findByText(/结果未知/)).toBeTruthy();
    expect(calls.filter((call) => call.url.includes('/apply')).length).toBe(appliesBefore + 1);
  });
});


describe('MaterialCandidatePreview 的拒绝与建议（AM22 小件）', () => {
  it('拒绝这条候选：只改状态、资料不动，并留下说明', async () => {
    // 服务端拒绝之后这条候选不再 pending：mock 跟着变，才验证得到界面结果。
    let rejected = false;
    const { calls } = renderSection({
      onCandidates: () => jsonResponse({ candidates: rejected ? [] : [ROW] }),
      onReject: () => {
        rejected = true;
        return jsonResponse({ id: 'proposal_1', status: 'rejected' });
      },
    });
    await screen.findByText('助手建议的资料修改（尚未采用）');

    fireEvent.click(screen.getByRole('button', { name: '拒绝这条候选' }));

    await waitFor(() => expect(calls.some((call) => call.url.includes('/proposals/'))).toBe(true));
    const rejectCall = calls.find((call) => call.url.includes('/proposals/'));
    expect(rejectCall?.url).toContain('/api/story/proposals/proposal_1');
    expect(rejectCall?.method).toBe('PATCH');
    expect(rejectCall?.body).toEqual({ status: 'rejected' });
    expect(await screen.findByText(/已拒绝这条候选；资料一个字都没动/)).toBeTruthy();
    // 拒绝不是“采用”：没有 PATCH 实体、没有 apply。
    expect(calls.some((call) => call.url.includes('/apply'))).toBe(false);
  });

  it('把一条建议建成字段：落到作者类型上，只是定义、不含值', async () => {
    const { calls, onFieldsChanged } = renderSection({}, { materialTypeKey: 'mtype_x' });
    await screen.findByText('助手建议的资料修改（尚未采用）');

    fireEvent.click(await screen.findByLabelText('把建议出身建成字段'));

    await waitFor(() => expect(calls.some((call) => call.url.includes('/materials/fields'))).toBe(true));
    const created = calls.find((call) => call.url.includes('/materials/fields'));
    expect(created?.method).toBe('POST');
    expect(created?.body).toEqual({
      type_key: 'mtype_x',
      label: '出身',
      value_type: 'text',
      owner_entity_id: null,
      config: {},
    });
    expect(await screen.findByText(/已按建议建了字段/)).toBeTruthy();
    expect(onFieldsChanged).toHaveBeenCalled();
  });
});


describe('MaterialCandidatePreview 的预览失败态（AM22 小件）', () => {
  it('有候选但预览读不到时：明确报错、可拒绝、可重读，不静默成“没有候选”', async () => {
    const { calls } = renderSection({
      onPreview: () => jsonResponse({ detail: 'nope' }, 400),
    });

    const section = await screen.findByTestId('material-candidates');
    expect(section.textContent).toContain('暂时不要采用');
    expect(screen.getByRole('button', { name: '拒绝这条候选' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '重新读取' }));
    await waitFor(() => expect(calls.filter((call) => call.url.includes('/preview')).length).toBeGreaterThan(1));
  });
});
