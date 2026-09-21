import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { ArtifactList } from './Artifacts';
import { useArtifactsStore } from '../../state/artifacts';
import { applyArtifact, previewArtifactApply } from '../../services/agent';
import { readDocument } from '../../services/documents';
import type { AgentArtifactRow } from '../../services/agent';

vi.mock('../../services/agent', () => ({
  fetchArtifactPage: vi.fn(async () => ({ kind: 'ok', artifacts: [], nextCursor: null, hasMore: false })),
  fetchArtifact: vi.fn(async () => ({ kind: 'ok', artifact: {} })),
  reviseArtifact: vi.fn(async () => ({ kind: 'ok', artifact: {} })),
  applyArtifact: vi.fn(),
  previewArtifactApply: vi.fn(),
}));

vi.mock('../../services/documents', async () => {
  const actual = await vi.importActual<typeof import('../../services/documents')>('../../services/documents');
  return { ...actual, readDocument: vi.fn() };
});

const row = (overrides: Partial<AgentArtifactRow> = {}): AgentArtifactRow => ({
  artifact_id: 'a1',
  project_id: 'alpha',
  session_id: 's1',
  turn_id: 't1',
  attempt_id: 'at1',
  kind: 'draft',
  title: '第一章结尾',
  artifact_version: 1,
  target_document_id: 'doc-1',
  target_chapter_id: null,
  base_fingerprint: 'fp-base',
  content_ref: 'sha256:abc',
  content_sha256: 'abc',
  content_chars: 8,
  source_manifest: { source: 'selection', path: '章节/第一章.md', start: 0, end: 6 },
  status: 'staged',
  incomplete: false,
  applicable: true,
  applied_operation_id: null,
  created_at: '2026-09-20T10:00:00+00:00',
  updated_at: '2026-09-20T10:00:00+00:00',
  ...overrides,
});

const TARGET = '原来的开头\n第二行保持不变';
const COMPOSED = '重写后的开头\n第二行保持不变';

beforeEach(() => {
  vi.clearAllMocks();
  useArtifactsStore.getState().reset();
  useArtifactsStore.setState({ projectId: 'alpha', sessionId: 's1', status: 'ready', rows: [row()] });
  vi.mocked(readDocument).mockResolvedValue({
    kind: 'ok',
    path: '章节/第一章.md',
    content: TARGET,
    fingerprint: 'fp-new',
    truncated: false,
  });
  vi.mocked(previewArtifactApply).mockResolvedValue({
    kind: 'ok',
    status: 'ready',
    placement: 'splice',
    writtenText: COMPOSED,
    targetVersion: 'fp-new',
  });
  vi.mocked(applyArtifact).mockResolvedValue({
    kind: 'ok',
    status: 'applied',
    replayed: false,
    operationId: 'req-1',
    artifact: row({ status: 'applied', applied_operation_id: 'req-1' }),
  });
});

const renderList = () => render(<ArtifactList projectId="alpha" sessionId="s1" turnId="t1" />);

describe('artifact card', () => {
  it('opens the write only through the preview, and says where the text lands', async () => {
    const { container } = renderList();
    // No target has been read and no write computed, so there is nothing to approve yet.
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();

    fireEvent.click(screen.getByTestId('artifact-compare'));
    const apply = await screen.findByTestId('artifact-apply');
    const panel = container.querySelector('[data-testid="artifact-diff"]');

    // The card shows the placement the server will honour, not a whole-file overwrite.
    expect(panel?.textContent).toContain('替换你所引用的那一段');
    // It diffs the target against the text the server says it would write.
    expect(panel?.textContent).toContain('原来的开头');
    expect(panel?.textContent).toContain('重写后的开头');
    expect(panel?.textContent).toContain('+1 −1 行');

    fireEvent.click(apply);
    expect(applyArtifact).toHaveBeenCalledTimes(1);
    const args = vi.mocked(applyArtifact).mock.calls[0][3];
    expect(args).toMatchObject({ artifactVersion: 1, targetVersion: 'fp-new' });
    expect(args.requestId).toMatch(/[0-9a-f-]{8,}/);

    expect(await screen.findByText('已应用')).toBeTruthy();
    expect(container.textContent).toContain('写入凭据');
    // Once it is applied the card stops offering another write.
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
  });

  it('will not read a target or compute a write for an artifact with no target', async () => {
    useArtifactsStore.setState({
      rows: [row({ target_document_id: null, applicable: false, source_manifest: {} })],
    });
    const { container } = renderList();

    const compare = screen.getByTestId('artifact-compare');
    expect(compare.getAttribute('disabled')).not.toBeNull();
    fireEvent.click(compare);
    await Promise.resolve();
    // A click on a disabled control must not reach any service.
    expect(readDocument).not.toHaveBeenCalled();
    expect(previewArtifactApply).not.toHaveBeenCalled();
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
  });

  it('shows the server refusal instead of a write button', async () => {
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok',
      status: 'stale',
      detail: '目标已经不是引用时的那一版，请重新引用选段后再应用',
    });
    const { container } = renderList();
    fireEvent.click(screen.getByTestId('artifact-compare'));

    const refused = await screen.findByTestId('artifact-refused');
    expect(refused.textContent).toContain('重新引用选段');
    expect(container.querySelector('[data-testid="artifact-apply"]')).toBeNull();
    expect(applyArtifact).not.toHaveBeenCalled();
  });

  it('admits when the comparison is too large to show instead of writing anyway', async () => {
    vi.mocked(readDocument).mockResolvedValueOnce({
      kind: 'ok',
      path: '章节/第一章.md',
      content: 'a\n'.repeat(2100),
      fingerprint: 'fp-new',
      truncated: false,
    });
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok',
      status: 'ready',
      placement: 'replace',
      writtenText: 'b\n'.repeat(2100),
      targetVersion: 'fp-new',
    });
    const { container } = renderList();
    fireEvent.click(screen.getByTestId('artifact-compare'));
    const apply = await screen.findByTestId('artifact-apply');

    expect(container.textContent).toContain('差异过大');
    expect(apply.getAttribute('disabled')).not.toBeNull();
    fireEvent.click(apply);
    expect(applyArtifact).not.toHaveBeenCalled();
  });
});
