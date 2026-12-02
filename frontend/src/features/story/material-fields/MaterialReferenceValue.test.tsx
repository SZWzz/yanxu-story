import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import { MaterialReferenceValue } from './MaterialReferenceValue';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchEntity: vi.fn(),
}));

const TARGET: StoryEntityRow = {
  id: 'ent_target', project_id: 'alpha', name: '丹药铺', kind: 'place', summary: '',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_target', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => { vi.mocked(fetchEntity).mockReset(); });

it('引用不存在时说明不可访问，不展示内部编号', async () => {
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'not-found' });
  render(<MaterialReferenceValue projectId="alpha" entityId={TARGET.id} />);
  expect(await screen.findByText('关联资料已不存在或不可访问')).toBeTruthy();
  expect(screen.queryByText(TARGET.id)).toBeNull();
});

it.each([
  { ...TARGET, project_id: 'other', name: '其它项目的名字' },
  { ...TARGET, id: 'ent_other', name: '错误目标的名字' },
])('不展示与所请求项目或 ID 不匹配的返回资料', async (entity) => {
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity });
  render(<MaterialReferenceValue projectId="alpha" entityId={TARGET.id} />);
  expect(await screen.findByText('关联资料读取失败')).toBeTruthy();
  expect(screen.queryByText(entity.name)).toBeNull();
});

it('换项目后丢弃旧请求的迟到结果', async () => {
  let finish!: (result: Awaited<ReturnType<typeof fetchEntity>>) => void;
  vi.mocked(fetchEntity).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const { rerender } = render(<MaterialReferenceValue projectId="alpha" entityId={TARGET.id} />);
  expect(screen.getByText('正在读取关联资料…')).toBeTruthy();
  vi.mocked(fetchEntity).mockResolvedValueOnce({ kind: 'ok', entity: { ...TARGET, project_id: 'beta', name: '乙项目药铺' } });
  rerender(<MaterialReferenceValue projectId="beta" entityId={TARGET.id} />);
  expect(await screen.findByText('乙项目药铺')).toBeTruthy();
  await act(async () => { finish({ kind: 'ok', entity: TARGET }); });
  expect(screen.queryByText('丹药铺')).toBeNull();
  expect(screen.getByText('乙项目药铺')).toBeTruthy();
});

it('异常请求可以重试恢复', async () => {
  vi.mocked(fetchEntity).mockRejectedValueOnce(new Error('offline'));
  render(<MaterialReferenceValue projectId="alpha" entityId={TARGET.id} />);
  expect(await screen.findByText('关联资料读取失败')).toBeTruthy();
  vi.mocked(fetchEntity).mockResolvedValueOnce({ kind: 'ok', entity: TARGET });
  fireEvent.click(screen.getByRole('button', { name: '重新读取关联资料' }));
  expect(await screen.findByText('丹药铺')).toBeTruthy();
});
