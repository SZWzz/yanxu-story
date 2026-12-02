import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';
import { PROFILE_EDITORS, profileEditorFor } from './profileEditorRegistry';

/**
 * 2026-11-23 审计 P3-2：五个 profile 编辑器是同一份 28 行 wrapper 抄了五遍。
 *
 * 它们只差 `title` / `description` / `fields` / `fetch` / `patch`，逻辑全在
 * `StructuredProfileEditor` 里。这里钉住合并后的配置表：五类都在、文案不串、
 * 且 `character` / `term` 这两个有额外交互的**不并进来**。
 */

const ENTITY: StoryEntityRow = {
  id: 'ent_1', project_id: 'alpha', kind: 'faction', name: '逐日盟', summary: '',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_1', source_stamp: null,
  created_at: '', updated_at: '',
};

describe('profile 编辑器配置表', () => {
  it('五类都在，且各有自己的标题与保存文案', () => {
    expect(Object.keys(PROFILE_EDITORS).sort()).toEqual(['faction', 'object', 'organization', 'place', 'world']);
    const titles = Object.values(PROFILE_EDITORS).map((entry) => entry.title);
    expect(new Set(titles).size, '标题有重复').toBe(titles.length);
    for (const entry of Object.values(PROFILE_EDITORS)) {
      expect(entry.saveLabel).toContain(entry.title.replace('档案', '').replace('资料', ''));
    }
  });

  it('character 与 term 不在表里（它们有额外交互，保持独立）', () => {
    expect(PROFILE_EDITORS).not.toHaveProperty('character');
    expect(PROFILE_EDITORS).not.toHaveProperty('term');
  });

  it('按 kind 取到对应编辑器，未知 kind 返回 null', () => {
    expect(profileEditorFor('faction')).toBe(PROFILE_EDITORS.faction);
    expect(profileEditorFor('character')).toBeNull();
    expect(profileEditorFor('')).toBeNull();
  });

  it('渲染出来的标题与配置表一致（不是各 wrapper 自己写死的）', () => {
    const entry = PROFILE_EDITORS.place;
    const Editor = entry.component;
    render(<Editor projectId="alpha" entity={{ ...ENTITY, kind: 'place' }} onEntityReloaded={vi.fn()} />);
    expect(screen.getByText(entry.title)).toBeTruthy();
  });
});
