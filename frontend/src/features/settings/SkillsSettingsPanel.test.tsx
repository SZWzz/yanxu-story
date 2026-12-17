import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  applySettingsSkillManage,
  fetchSettingsSkills,
  previewSettingsSkillManage,
  viewSettingsSkill,
} from '../../services/skills';
import { SkillsSettingsPanel } from './SkillsSettingsPanel';

vi.mock('../../services/skills', () => ({
  fetchSettingsSkills: vi.fn(),
  viewSettingsSkill: vi.fn(),
  previewSettingsSkillManage: vi.fn(),
  applySettingsSkillManage: vi.fn(),
}));

const FINGERPRINT = 'a'.repeat(64);

const CATALOG = {
  project_id: 'alpha',
  skills: [
    {
      name: 'story-review',
      description: 'A reusable workflow for reviewing story material.',
      path: '.storyide/skills/story-review',
      source: 'project',
      fingerprint: FINGERPRINT,
      category: 'review',
      allowed_tools: ['read_chapter'],
      requires_tools: [],
    },
    {
      name: 'humanized-chinese-prose',
      description: 'Keep Chinese prose natural and specific.',
      path: 'builtin/humanized-chinese-prose',
      source: 'builtin',
      fingerprint: 'b'.repeat(64),
      category: 'writing',
      allowed_tools: [],
      requires_tools: [],
    },
  ],
  skipped: [],
  count: 2,
  audit: { stale: [], stale_after_days: 90, count: 2 },
  fingerprint: 'c'.repeat(64),
};

const PROJECT_VIEW = {
  project_id: 'alpha',
  name: 'story-review',
  description: 'A reusable workflow for reviewing story material.',
  path: 'SKILL.md',
  skill_path: '.storyide/skills/story-review',
  source: 'project',
  fingerprint: FINGERPRINT,
  content: '---\nname: story-review\ndescription: A reusable workflow for reviewing story material.\n---\n\n# Review\n\nKeep the author voice.\n',
  kind: 'skill',
  metadata: {
    name: 'story-review',
    description: 'A reusable workflow for reviewing story material.',
    path: '.storyide/skills/story-review',
    source: 'project',
    fingerprint: FINGERPRINT,
    category: 'review',
    allowed_tools: ['read_chapter'],
    requires_tools: [],
  },
};

const BUILTIN_VIEW = {
  ...PROJECT_VIEW,
  name: 'humanized-chinese-prose',
  description: 'Keep Chinese prose natural and specific.',
  skill_path: 'builtin/humanized-chinese-prose',
  source: 'builtin',
  fingerprint: 'b'.repeat(64),
  content: '---\nname: humanized-chinese-prose\ndescription: Keep Chinese prose natural and specific.\n---\n\n# Prose\n',
  metadata: {
    ...PROJECT_VIEW.metadata,
    name: 'humanized-chinese-prose',
    description: 'Keep Chinese prose natural and specific.',
    path: 'builtin/humanized-chinese-prose',
    source: 'builtin',
    fingerprint: 'b'.repeat(64),
    category: 'writing',
    allowed_tools: [],
  },
};

const PREVIEW = {
  project_id: 'alpha',
  operation: 'manage_skill',
  summary: 'create Skill new-skill',
  target: '.storyide/skills/new-skill/SKILL.md',
  skill_name: 'new-skill',
  action: 'create',
  risk: 'high',
  before_hash: null,
  after_hash: 'd'.repeat(64),
  diff: '--- /dev/null\n+++ SKILL.md\n@@ -0,0 +1,3 @@\n+---\n+name: new-skill\n+---\n',
  reason: '',
  reversible: true,
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchSettingsSkills).mockResolvedValue({ kind: 'ok', catalog: CATALOG });
  vi.mocked(viewSettingsSkill).mockImplementation(async (_projectId, name) => ({
    kind: 'ok',
    skill: name === 'humanized-chinese-prose' ? BUILTIN_VIEW : PROJECT_VIEW,
  }));
  vi.mocked(previewSettingsSkillManage).mockImplementation(async (_projectId, payload) => ({
    kind: 'ok',
    preview: {
      ...PREVIEW,
      action: payload.action,
      skill_name: payload.name,
      summary: `${payload.action} Skill ${payload.name}`,
      target: `.storyide/skills/${payload.name}/SKILL.md`,
    },
  }));
  vi.mocked(applySettingsSkillManage).mockImplementation(async (_projectId, payload) => ({
    kind: 'ok',
    result: {
      ...PREVIEW,
      action: payload.action,
      skill_name: payload.name,
      target: `.storyide/skills/${payload.name}/SKILL.md`,
      status: payload.action === 'delete' ? 'deleted' : 'applied',
    },
  }));
});

describe('SkillsSettingsPanel', () => {
  it('lists project and builtin skills and keeps builtin skills read-only', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);

    expect(await screen.findByRole('button', { name: '查看技能 story-review' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '查看技能 humanized-chinese-prose' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '查看技能 humanized-chinese-prose' }));
    expect(await screen.findByText(/内置技能只读/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '编辑' })).toBeNull();
    expect(screen.queryByRole('button', { name: '删除' })).toBeNull();
  });

  it('previews and applies a new project skill', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    await screen.findByRole('button', { name: '查看技能 story-review' });

    fireEvent.click(screen.getByRole('button', { name: '新建技能' }));
    fireEvent.change(screen.getByLabelText('技能名称'), { target: { value: 'new-skill' } });
    fireEvent.change(screen.getByLabelText('SKILL.md 内容'), {
      target: { value: '---\nname: new-skill\ndescription: 新技能\n---\n\n正文\n' },
    });
    fireEvent.click(screen.getByRole('button', { name: '预览变更' }));

    expect(await screen.findByText('create Skill new-skill')).toBeTruthy();
    expect(screen.getByLabelText('变更预览').textContent).toContain('new-skill');
    fireEvent.click(screen.getByRole('button', { name: '确认应用' }));

    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ action: 'create', name: 'new-skill' }),
    ));
    await waitFor(() => expect(fetchSettingsSkills).toHaveBeenCalledTimes(2));
  });

  it('previews and deletes a project skill', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '查看技能 story-review' }));
    expect(await screen.findByText(/Keep the author voice/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    expect(await screen.findByText('delete Skill story-review')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));

    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ action: 'delete', name: 'story-review' }),
    ));
  });

  it('shows a catalog failure without pretending the list is empty', async () => {
    vi.mocked(fetchSettingsSkills).mockResolvedValue({ kind: 'failed', detail: '目录不可读' });
    render(<SkillsSettingsPanel projectId="alpha" />);
    expect((await screen.findByRole('alert')).textContent).toContain('目录不可读');
  });
});
