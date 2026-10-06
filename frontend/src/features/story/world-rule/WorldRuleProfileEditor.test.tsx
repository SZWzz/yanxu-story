import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchEntity,
  fetchWorldRuleProfile,
  patchWorldRuleProfile,
  type StoryEntityRow,
} from '../../../services/story';
import { WorldRuleProfileEditor } from './WorldRuleProfileEditor';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntity: vi.fn(),
  fetchWorldRuleProfile: vi.fn(),
  patchWorldRuleProfile: vi.fn(),
}));

const RULE: StoryEntityRow = {
  id: 'ent_rule', project_id: 'alpha', kind: 'world_rule', name: '灵气规则', summary: '世界的简介',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_rule_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchWorldRuleProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: RULE.id,
    profile: { scope: '示例世界', conditions: '灵气潮汐低落时' },
    revision_id: RULE.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...RULE, revision_id: 'rev_rule_2' } });
});

describe('WorldRuleProfileEditor', () => {
  it('loads and saves independent rule fields, then refreshes the entity revision', async () => {
    vi.mocked(patchWorldRuleProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: RULE.id,
      profile: { scope: '示例世界', conditions: '灵气潮汐低落时', effect: '术法威力下降' },
      revision_id: 'rev_rule_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<WorldRuleProfileEditor projectId="alpha" entity={RULE} onEntityReloaded={onEntityReloaded} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    expect(await screen.findByRole('textbox', { name: '适用范围' })).toHaveProperty('value', '示例世界');
    expect(screen.getByRole('textbox', { name: '生效条件' })).toHaveProperty('value', '灵气潮汐低落时');
    fireEvent.change(screen.getByRole('textbox', { name: '规则效果' }), { target: { value: '术法威力下降' } });
    fireEvent.click(screen.getByRole('button', { name: '保存规则设定' }));

    await waitFor(() => expect(patchWorldRuleProfile).toHaveBeenCalledWith(
      'alpha', RULE.id,
      { scope: '示例世界', conditions: '灵气潮汐低落时', effect: '术法威力下降' },
      RULE.revision_id,
    ));
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_rule_2' })));
    expect((await screen.findByRole('status')).textContent).toContain('规则设定已保存');
  });

  it('keeps edits visible when the server refuses a stale revision', async () => {
    vi.mocked(patchWorldRuleProfile).mockResolvedValue({ kind: 'refused', message: '版本已变化，请重新读取。' });
    render(<WorldRuleProfileEditor projectId="alpha" entity={RULE} onEntityReloaded={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    const effect = await screen.findByRole('textbox', { name: '规则效果' });
    fireEvent.change(effect, { target: { value: '术法威力下降' } });
    fireEvent.click(screen.getByRole('button', { name: '保存规则设定' }));

    expect((await screen.findByRole('alert')).textContent).toContain('版本已变化');
    expect(effect).toHaveProperty('value', '术法威力下降');
  });

  it('reconciles an unknown save outcome without overwriting the author draft', async () => {
    vi.mocked(patchWorldRuleProfile)
      .mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'response_lost' })
      .mockResolvedValueOnce({ kind: 'refused', message: '版本已变化，请重新读取。' });
    vi.mocked(fetchWorldRuleProfile)
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: RULE.id,
        profile: { scope: '示例世界', conditions: '灵气潮汐低落时' },
        revision_id: 'rev_rule_1',
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: RULE.id,
        profile: { scope: '仙界', conditions: '日食时' },
        revision_id: 'rev_rule_2',
      } });
    render(<WorldRuleProfileEditor projectId="alpha" entity={RULE} onEntityReloaded={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    const effect = await screen.findByRole('textbox', { name: '规则效果' });
    fireEvent.change(effect, { target: { value: '术法威力下降' } });
    fireEvent.click(screen.getByRole('button', { name: '保存规则设定' }));

    expect(await screen.findByText('已读取服务器最新版本；你的草稿仍保留，请核对后再保存。')).toBeTruthy();
    expect(effect).toHaveProperty('value', '术法威力下降');
    expect(fetchWorldRuleProfile).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: '保存规则设定' }));
    await waitFor(() => expect(patchWorldRuleProfile).toHaveBeenNthCalledWith(
      2,
      'alpha', RULE.id,
      { scope: '示例世界', conditions: '灵气潮汐低落时', effect: '术法威力下降' },
      'rev_rule_2',
    ));
    expect(effect).toHaveProperty('value', '术法威力下降');
  });

  it('preserves a dirty draft and surfaces a revision conflict after the entity changes', async () => {
    vi.mocked(fetchWorldRuleProfile)
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: RULE.id,
        profile: { scope: '示例世界' },
        revision_id: 'rev_rule_1',
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: RULE.id,
        profile: { scope: '新范围' },
        revision_id: 'rev_rule_2',
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: RULE.id,
        profile: { scope: '新范围' },
        revision_id: 'rev_rule_2',
      } });
    vi.mocked(patchWorldRuleProfile)
      .mockResolvedValueOnce({ kind: 'refused', code: 'revision_conflict', message: '版本已变化，请重新读取。' })
      .mockResolvedValueOnce({ kind: 'refused', code: 'revision_conflict', message: '版本已变化，请重新读取。' });
    const { rerender } = render(<WorldRuleProfileEditor projectId="alpha" entity={RULE} onEntityReloaded={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    const effect = await screen.findByRole('textbox', { name: '规则效果' });
    fireEvent.change(effect, { target: { value: '尚未保存的规则效果' } });
    rerender(<WorldRuleProfileEditor
      projectId="alpha"
      entity={{ ...RULE, revision_id: 'rev_rule_2' }}
      onEntityReloaded={vi.fn()}
    />);

    expect(await screen.findByText('资料版本已变化；未保存草稿已保留，保存时会检测版本冲突。')).toBeTruthy();
    expect(effect).toHaveProperty('value', '尚未保存的规则效果');
    fireEvent.click(screen.getByRole('button', { name: '保存规则设定' }));
    await waitFor(() => expect(patchWorldRuleProfile).toHaveBeenCalledWith(
      'alpha', RULE.id,
      { scope: '示例世界', effect: '尚未保存的规则效果' },
      'rev_rule_1',
    ));
    expect(await screen.findByRole('button', { name: '使用最新版本并保留草稿' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '使用最新版本并保留草稿' }));
    expect(effect).toHaveProperty('value', '尚未保存的规则效果');
    fireEvent.click(screen.getByRole('button', { name: '保存规则设定' }));
    await waitFor(() => expect(patchWorldRuleProfile).toHaveBeenNthCalledWith(
      2,
      'alpha', RULE.id,
      { scope: '示例世界', effect: '尚未保存的规则效果' },
      'rev_rule_2',
    ));
    expect(effect).toHaveProperty('value', '尚未保存的规则效果');
  });
});
