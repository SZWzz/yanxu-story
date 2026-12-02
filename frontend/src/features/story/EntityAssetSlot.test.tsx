import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  attachStoryAsset,
  fetchStoryAssets,
  removeStoryAsset,
  uploadStoryMedia,
  type StoryAssetRow,
} from '../../services/story';
import { EntityAssetSlot } from './EntityAssetSlot';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchStoryAssets: vi.fn(),
  attachStoryAsset: vi.fn(),
  removeStoryAsset: vi.fn(),
  uploadStoryMedia: vi.fn(),
}));

/**
 * 槽位的合同有四条：
 * 1. 一个类型一个比例，空态固定 72×96 —— 卡片不能因为「这张还没配图」而忽宽忽窄；
 * 2. 上传与挂靠是两步，失败的话要说清是哪一步（文件还在不在，作者得知道）；
 * 3. 一个槽只有一张：换图是替换，不是多挂一张；
 * 4. 没有形象图这一栏的类型不画槽，不假装有一个位置。
 */
function asset(over: Partial<StoryAssetRow> = {}): StoryAssetRow {
  return {
    id: 'asset_1', project_id: 'alpha', record_type: 'entity', record_id: 'ent_1',
    role: 'portrait', media_path: 'attachments/立绘.png', label: '立绘',
    created_at: '', updated_at: '', ...over,
  };
}

function mount(entityKind = 'character', refreshToken = 0) {
  return render(
    <EntityAssetSlot
      projectId="alpha"
      recordType="entity"
      recordId="ent_1"
      entityKind={entityKind}
      refreshToken={refreshToken}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchStoryAssets).mockResolvedValue({ kind: 'ok', assets: [], hasMore: false });
});

describe('EntityAssetSlot', () => {
  it('can use a compact empty portrait in the dossier without changing uploaded image proportions', async () => {
    render(<EntityAssetSlot projectId="alpha" recordType="entity" recordId="ent_1" entityKind="character" refreshToken={0} compactEmpty />);
    const empty = await screen.findByTestId('entity-asset-empty');
    expect(empty.style.height).toBe('64px');
    expect(empty.style.width).toBe('64px');
    expect(screen.getByLabelText('上传立绘')).toBeTruthy();
  });
  it('asks for the slot the kind owns and keeps the empty box at 72×96', async () => {
    mount('character');
    await waitFor(() => expect(fetchStoryAssets).toHaveBeenCalledWith('alpha', {
      recordType: 'entity', recordId: 'ent_1',
    }));
    await screen.findByTestId('entity-asset-empty');

    // 空槽本身就是上传入口（设计 204）：名字首字与「＋ 立绘」都在这一格里面。
    const box = screen.getByTestId('entity-asset-empty');
    expect(box?.getAttribute('style')).toContain('width: 72px');
    expect(box?.getAttribute('style')).toContain('height: 96px');
  });

  it('uses the kind’s own ratio and wording for a place (3:2 场景图)', async () => {
    vi.mocked(fetchStoryAssets).mockResolvedValue({
      kind: 'ok', hasMore: false,
      assets: [asset({ role: 'scene', label: '场景图', media_path: 'attachments/驿站.png' })],
    });
    mount('place');

    const image = await screen.findByRole('img', { name: /场景图：场景图/ });
    expect(image.getAttribute('src')).toContain('attachments');
    // 3:2 ⇒ 高 48（宽仍 72）：高度随类型，宽度不随。
    const box = screen.getByTestId('entity-asset-slot').querySelector('div');
    expect(box?.getAttribute('style')).toContain('height: 48px');
    expect(screen.getByRole('button', { name: '换场景图' })).toBeTruthy();
  });

  it('uploads then attaches, and replaces the image in the same slot', async () => {
    vi.mocked(uploadStoryMedia).mockResolvedValue({ kind: 'ok', path: 'attachments/新立绘.png', mediaType: 'image' });
    vi.mocked(attachStoryAsset).mockResolvedValue({
      kind: 'ok', asset: asset({ media_path: 'attachments/新立绘.png' }),
    });
    mount('character');
    await screen.findByTestId('entity-asset-empty');

    const file = new File(['png'], 'new.png', { type: 'image/png' });
    fireEvent.change(screen.getByLabelText('上传立绘'), { target: { files: [file] } });

    await waitFor(() => expect(uploadStoryMedia).toHaveBeenCalledWith('alpha', file));
    await waitFor(() => expect(attachStoryAsset).toHaveBeenCalledWith('alpha', {
      recordType: 'entity', recordId: 'ent_1', role: 'portrait',
      mediaPath: 'attachments/新立绘.png', label: '立绘',
    }));
    expect(await screen.findByTestId('asset-notice')).toBeTruthy();
  });

  it('says which step failed when the upload lands but the attachment is refused', async () => {
    vi.mocked(uploadStoryMedia).mockResolvedValue({ kind: 'ok', path: 'attachments/新立绘.png', mediaType: 'image' });
    vi.mocked(attachStoryAsset).mockResolvedValue({
      kind: 'refused', code: 'story_state_error', message: 'entity is not in this project',
    });
    mount('character');
    await screen.findByTestId('entity-asset-empty');

    fireEvent.change(screen.getByLabelText('上传立绘'), {
      target: { files: [new File(['png'], 'new.png', { type: 'image/png' })] },
    });

    // 不能说成「加图失败」：文件已经在了，槽还空着。
    const notice = await screen.findByTestId('asset-notice');
    expect(notice.textContent).toContain('图上传了，但挂靠没有被收下');
    expect(notice.textContent).toContain('not in this project');
  });

  it('detaches the image without pretending it was never there', async () => {
    vi.mocked(fetchStoryAssets).mockResolvedValue({ kind: 'ok', hasMore: false, assets: [asset()] });
    vi.mocked(removeStoryAsset).mockResolvedValue({ kind: 'ok', asset: asset() });
    mount('character');

    fireEvent.click(await screen.findByRole('button', { name: '摘掉' }));
    await waitFor(() => expect(removeStoryAsset).toHaveBeenCalledWith('alpha', 'asset_1'));
    expect((await screen.findByTestId('asset-notice')).textContent).toContain('已摘掉');
    await screen.findByTestId('entity-asset-empty');
  });

  it('draws no slot for a kind that has no portrait column', async () => {
    mount('object');
    expect(screen.queryByTestId('entity-asset-slot')).toBeNull();
    expect(fetchStoryAssets).not.toHaveBeenCalled();
  });
});
