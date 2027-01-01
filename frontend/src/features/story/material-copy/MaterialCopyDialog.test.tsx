import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';
import {
  executeMaterialCopy,
  previewMaterialCopy,
  reconcileMaterialOperation,
} from '../../../services/storyMaterials';
import { COPY_PATH_LABELS, MaterialCopyDialog } from './MaterialCopyDialog';

vi.mock('../../../services/storyMaterials', () => ({
  previewMaterialCopy: vi.fn(),
  executeMaterialCopy: vi.fn(),
  reconcileMaterialOperation: vi.fn(),
}));

const SOURCE: StoryEntityRow = {
  id: 'ent_src', project_id: 'alpha', kind: 'character', name: '顾宁', summary: '灯塔守望者',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_src_1', source_stamp: null,
  created_at: '', updated_at: '',
};

const PREVIEW = {
  preview_hash: 'sha256:copy',
  source_revision: 'rev_src_1',
  source_kind: 'character',
  selected_paths: ['summary', 'profile', 'fields'],
  copy_payload: {
    source_id: 'ent_src',
    source_kind: 'character',
    new_name: '顾宁副本',
    summary: '灯塔守望者',
    profile: null,
    fields: [{ field_id: 'mfield_1', value: '天风雷' }],
    reference_fields: [],
  },
};

function renderDialog(over: Partial<Parameters<typeof MaterialCopyDialog>[0]> = {}) {
  const onClose = vi.fn();
  const onCopied = vi.fn();
  const view = render(
    <MaterialCopyDialog projectId="alpha" source={SOURCE} onClose={onClose} onCopied={onCopied} {...over} />,
  );
  return { ...view, onClose, onCopied };
}

afterEach(() => {
  vi.resetAllMocks();
  sessionStorage.clear();
});

describe('MaterialCopyDialog（AM20）', () => {
  it('新名字默认是「原名+副本」，引用属性默认不勾', () => {
    renderDialog();

    expect((screen.getByLabelText('新资料名称') as HTMLInputElement).value).toBe('顾宁副本');
    expect((screen.getByRole('checkbox', { name: '复制简介' }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole('checkbox', { name: '复制扩展属性值' }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole('checkbox', { name: '复制引用属性（指向别的资料）' }) as HTMLInputElement).checked).toBe(false);
  });

  it('预览说清会复制哪些、不会复制哪些，且不带关系/认知/来源', async () => {
    vi.mocked(previewMaterialCopy).mockResolvedValue({ kind: 'ok', value: PREVIEW as never });
    renderDialog();

    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));

    const block = await screen.findByTestId('material-copy-preview');
    expect(block.textContent).toContain('会复制成「顾宁副本」');
    expect(block.textContent).toContain('简介');
    expect(block.textContent).toContain('扩展属性 1 项');
    expect(screen.getByText(/关系、认知、披露、来源、历史、重点与附件都不会复制/)).toBeTruthy();
    expect(vi.mocked(previewMaterialCopy).mock.calls[0]?.[2]).toEqual({
      newName: '顾宁副本',
      selectedPaths: ['summary', 'profile', 'fields'],
      sourceRevision: 'rev_src_1',
    });
  });

  it('改了名字或勾选之后，旧预览作废（不许拿旧指纹提交）', async () => {
    vi.mocked(previewMaterialCopy).mockResolvedValue({ kind: 'ok', value: PREVIEW as never });
    renderDialog();
    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));
    await screen.findByTestId('material-copy-preview');

    fireEvent.change(screen.getByLabelText('新资料名称'), { target: { value: '顾宁副本二' } });

    await waitFor(() => expect(screen.queryByTestId('material-copy-preview')).toBeNull());
    expect((screen.getByRole('button', { name: '确认复制' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('确认复制带上预览指纹与同一个 operation_id，成功后交回新 ID', async () => {
    vi.mocked(previewMaterialCopy).mockResolvedValue({ kind: 'ok', value: PREVIEW as never });
    vi.mocked(executeMaterialCopy).mockResolvedValue({
      kind: 'ok',
      value: {
        status: 'completed', replayed: false, entity_id: 'ent_new', source_id: SOURCE.id,
        new_name: PREVIEW.copy_payload.new_name, selected_paths: PREVIEW.selected_paths,
      },
    });
    const { onCopied } = renderDialog();
    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));
    await screen.findByTestId('material-copy-preview');

    fireEvent.click(screen.getByRole('button', { name: '确认复制' }));

    await waitFor(() => expect(executeMaterialCopy).toHaveBeenCalledTimes(1));
    const call = vi.mocked(executeMaterialCopy).mock.calls[0];
    expect(call?.[1]).toBe('ent_src');
    expect(call?.[2]).toMatchObject({
      newName: '顾宁副本',
      selectedPaths: ['summary', 'profile', 'fields'],
      sourceRevision: 'rev_src_1',
      previewHash: 'sha256:copy',
    });
    expect(typeof call?.[2]?.operationId).toBe('string');
    expect(call?.[2]?.operationId).not.toBe('');
    expect(onCopied).toHaveBeenCalledWith('ent_new');
    expect(await screen.findByTestId('material-copy-notice')).toBeTruthy();
  });

  it('结果未知时只提示核对：读回执完成才说结果', async () => {
    vi.mocked(previewMaterialCopy).mockResolvedValue({ kind: 'ok', value: PREVIEW as never });
    vi.mocked(executeMaterialCopy).mockResolvedValue({
      kind: 'unknown-outcome',
      detail: 'outcome_unknown',
    });
    vi.mocked(reconcileMaterialOperation).mockImplementation(async (_, id) => ({
      kind: 'ok',
      value: { operation_id: id, verdict: 'consistent', status: 'completed', entity_id: 'ent_new' },
    }));
    renderDialog();
    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));
    await screen.findByTestId('material-copy-preview');

    fireEvent.click(screen.getByRole('button', { name: '确认复制' }));

    expect((await screen.findByRole('alert')).textContent).toContain('先核对复制结果');
    expect((screen.getByRole('button', { name: '确认复制' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '预览复制' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '核对复制结果' }));

    await waitFor(() => expect(reconcileMaterialOperation).toHaveBeenCalledTimes(1));
    expect((await screen.findByTestId('material-copy-notice')).textContent).toContain('ent_new');
    // 核对不会重发复制。
    expect(executeMaterialCopy).toHaveBeenCalledTimes(1);
  });

  it('复制预览未回来时暂时锁住名字和勾选，返回后内容仍对应作者选择', async () => {
    let resolve!: () => void;
    vi.mocked(previewMaterialCopy).mockImplementationOnce(() => new Promise((done) => {
      resolve = () => done({ kind: 'ok', value: PREVIEW });
    }));
    renderDialog();
    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));
    expect((screen.getByLabelText('新资料名称') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole('checkbox', { name: '复制简介' }) as HTMLInputElement).disabled).toBe(true);
    resolve();
    await screen.findByTestId('material-copy-preview');
    expect((screen.getByLabelText('新资料名称') as HTMLInputElement).disabled).toBe(false);
  });

  it('预览多出未选中的引用属性时不允许确认', async () => {
    vi.mocked(previewMaterialCopy).mockResolvedValue({
      kind: 'ok',
      value: {
        ...PREVIEW, selected_paths: [...PREVIEW.selected_paths, 'reference_fields'],
        copy_payload: {
          ...PREVIEW.copy_payload,
          reference_fields: [{ field_id: 'other', target_entity_id: 'ent_other', value: 'ent_other' }],
        },
      },
    });
    renderDialog();
    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect((screen.getByRole('button', { name: '确认复制' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('不认识的复制状态不能报成功，也不能再次提交', async () => {
    vi.mocked(previewMaterialCopy).mockResolvedValue({ kind: 'ok', value: PREVIEW });
    vi.mocked(executeMaterialCopy).mockResolvedValue({
      kind: 'ok', value: { status: 'unexpected', replayed: false, entity_id: 'wrong' },
    });
    const { onCopied } = renderDialog();
    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));
    await screen.findByTestId('material-copy-preview');
    fireEvent.click(screen.getByRole('button', { name: '确认复制' }));
    expect(await screen.findByRole('button', { name: '核对复制结果' })).toBeTruthy();
    expect(screen.queryByTestId('material-copy-notice')).toBeNull();
    expect(onCopied).not.toHaveBeenCalled();
  });

  it('复制结果未知时重开仍然锁定同一份操作。核对匹配后打开副本，不重复新增', async () => {
    vi.mocked(previewMaterialCopy).mockResolvedValue({ kind: 'ok', value: PREVIEW });
    vi.mocked(executeMaterialCopy).mockRejectedValueOnce(new Error('network'));
    vi.mocked(reconcileMaterialOperation).mockResolvedValueOnce({
      kind: 'ok', value: { operation_id: 'unrelated', verdict: 'consistent', status: 'completed', entity_id: 'wrong' },
    }).mockImplementationOnce(async (_, id) => ({
      kind: 'ok', value: { operation_id: id, verdict: 'consistent', status: 'completed', entity_id: 'ent_new' },
    }));
    const first = renderDialog();
    fireEvent.click(screen.getByRole('button', { name: '预览复制' }));
    await screen.findByTestId('material-copy-preview');
    fireEvent.click(screen.getByRole('button', { name: '确认复制' }));
    await screen.findByRole('button', { name: '核对复制结果' });
    const op = vi.mocked(executeMaterialCopy).mock.calls[0][2].operationId;
    first.unmount();
    const { onCopied } = renderDialog();
    fireEvent.click(await screen.findByRole('button', { name: '核对复制结果' }));
    expect((await screen.findByRole('alert')).textContent).toContain('暂时无法确认');
    expect(onCopied).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '核对复制结果' }));
    await waitFor(() => expect(onCopied).toHaveBeenCalledWith('ent_new'));
    expect(vi.mocked(reconcileMaterialOperation).mock.calls.map((call) => call[1])).toEqual([op, op]);
    expect(executeMaterialCopy).toHaveBeenCalledTimes(1);
  });

  it('路径清单是四类，且不含关系/认知/来源', () => {
    expect(COPY_PATH_LABELS.map((row) => row.path)).toEqual([
      'summary',
      'profile',
      'fields',
      'reference_fields',
    ]);
  });
});
