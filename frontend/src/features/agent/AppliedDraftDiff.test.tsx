import { createHash, webcrypto } from 'node:crypto';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { AgentArtifactRow } from '../../services/agent';
import { AppliedDraftDiff } from './AppliedDraftDiff';

const hash = (text: string) => createHash('sha256').update(text).digest('hex');
const revision = (id: string, content: string, base: string | null = null) => ({
  id, content, base_revision_id: base, chapter_id: 'chapter', project_id: 'alpha',
  content_length: Array.from(content).length, content_hash: hash(content),
});
const before = revision('before', '灯还亮着。\n他折回门口。');
const after = revision('after', '灯还亮着。\n他吹熄了灯。\n🌙', before.id);
const receipt = { chapter_revision_id: after.id, content_fingerprint: after.content_hash };
const row: AgentArtifactRow = {
  artifact_id: 'draft', project_id: 'alpha', session_id: 's', turn_id: 't', attempt_id: 'a',
  title: '第一章', kind: 'chapter_continuation', artifact_version: 1, target_document_id: 'doc',
  target_chapter_id: 'chapter', base_fingerprint: before.content_hash, applied_result: receipt,
  content_ref: 'ref', content_chars: 4, content_sha256: hash('仅有草稿'), content: '仅有草稿',
  source_manifest: {}, status: 'applied', incomplete: false, applicable: false,
  applied_operation_id: 'op', created_at: '', updated_at: '',
};
const read = vi.fn<typeof fetch>();
const respond = (entry: typeof before) => read.mockResolvedValueOnce(Response.json({ revision: entry }));

beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto);
  vi.stubGlobal('fetch', read.mockReset());
});
afterEach(() => { vi.unstubAllGlobals(); });

it('按旧回执的目标章和保存版本追溯前一版，用历史正文对照，不使用草稿片段或最新稿', async () => {
  respond(after);
  respond(before);
  render(<AppliedDraftDiff row={row} />);
  const diff = await screen.findByTestId('artifact-applied-diff');
  expect(diff.textContent).toContain('+2 −1 行');
  expect(diff.textContent).toContain('他折回门口。');
  expect(diff.textContent).toContain('他吹熄了灯。');
  expect(diff.textContent).not.toContain('仅有草稿');
  expect(read.mock.calls.map(([url]) => url)).toEqual([
    '/api/story/chapters/chapter/revisions/after?project_id=alpha',
    '/api/story/chapters/chapter/revisions/before?project_id=alpha',
  ]);
});

it.each([
  { base_fingerprint: null },
  { project_id: '' },
  { incomplete: true },
  { applied_result: { ...receipt, chapter_id: null } },
  { applied_result: { ...receipt, chapter_revision_id: null } },
  { applied_result: { ...receipt, content_fingerprint: undefined } },
  { applied_result: { ...receipt, operation_id: 'other' } },
  { applied_result: { ...receipt, document_id: 'other' } },
  { applied_result: { ...receipt, status: 'outcome_unknown' } },
])('版本依据不足时不读取章节 %j', (patch) => {
  render(<AppliedDraftDiff row={{ ...row, ...patch }} />);
  expect(screen.getByText(/无法对照原稿/)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
});

it('当前浏览器不支持校验时不读取或展示正文', () => {
  vi.stubGlobal('crypto', {});
  render(<AppliedDraftDiff row={row} />);
  expect(screen.getByText(/无法对照原稿/)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
});

it.each([
  { base_revision_id: null }, { base_revision_id: after.id },
  { content_hash: hash('其他版本') }, { content: after.content.replace('灯', '火') },
])('写入版无法核对时不继续读取前一版 %j', async (patch) => {
  respond({ ...after, ...patch });
  render(<AppliedDraftDiff row={row} />);
  expect(await screen.findByText(/无法对照原稿/)).toBeTruthy();
  expect(read).toHaveBeenCalledTimes(1);
  expect(screen.queryByTestId('artifact-applied-diff')).toBeNull();
});

it.each([
  { content: '' }, { content: before.content.replace('灯', '火') }, revision('before', '另一个基准'),
])('未保存原文或与草稿基准不一致，不展示虚假新增 %j', async (patch) => {
  respond(after);
  respond({ ...before, ...patch });
  render(<AppliedDraftDiff row={row} />);
  expect(await screen.findByText(/无法对照原稿/)).toBeTruthy();
  expect(screen.queryByTestId('artifact-applied-diff')).toBeNull();
});

it('历史读取失败后可重试，能验证的空章可正常对照', async () => {
  read.mockRejectedValueOnce(new Error('offline'));
  respond(after);
  respond(revision('before', ''));
  render(<AppliedDraftDiff row={{ ...row, base_fingerprint: hash('') }} />);
  fireEvent.click(await screen.findByRole('button', { name: '重新读取版本' }));
  expect((await screen.findByTestId('artifact-applied-diff')).textContent).toContain('+3 −0 行');
});

it('切换项目即中止旧请求，迟到的原稿不能覆盖新回执', async () => {
  let finish!: (response: Response) => void;
  read.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const { rerender } = render(<AppliedDraftDiff row={row} />);
  rerender(<AppliedDraftDiff row={{ ...row, project_id: 'other', applied_result: undefined }} />);
  expect(read.mock.calls[0][1]?.signal?.aborted).toBe(true);
  await act(async () => finish(Response.json({ revision: after })));
  expect(read).toHaveBeenCalledTimes(1);
  expect(screen.queryByTestId('artifact-applied-diff')).toBeNull();
});

it('超过逐行对照上限时不显示零改动统计', async () => {
  const original = revision('before', '原句\n'.repeat(2100));
  const written = revision('after', '改写\n'.repeat(2100), original.id);
  respond(written);
  respond(original);
  render(<AppliedDraftDiff row={{ ...row, base_fingerprint: original.content_hash,
    applied_result: { ...receipt, content_fingerprint: written.content_hash } }} />);
  expect(await screen.findByText(/无法逐行对照/)).toBeTruthy();
  expect(screen.queryByText(/\+0 −0/)).toBeNull();
});
