import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  applyInstallSettingsSkill,
  applySettingsSkillManage,
  fetchSettingsSkills,
  previewInstallSettingsSkill,
  previewSettingsSkillManage,
  uploadSettingsSkillArchive,
  viewSettingsSkill,
} from '../../services/skills';
import { SkillsSettingsPanel } from './SkillsSettingsPanel';

vi.mock('../../services/skills', () => ({
  fetchSettingsSkills: vi.fn(),
  viewSettingsSkill: vi.fn(),
  previewSettingsSkillManage: vi.fn(),
  applySettingsSkillManage: vi.fn(),
  uploadSettingsSkillArchive: vi.fn(),
  previewInstallSettingsSkill: vi.fn(),
  applyInstallSettingsSkill: vi.fn(),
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
  vi.mocked(uploadSettingsSkillArchive).mockResolvedValue({
    kind: 'ok',
    attachment: {
      project_id: 'alpha',
      archive_id: 'e'.repeat(32),
      filename: 'demo-skill.zip',
      sha256: 'f'.repeat(64),
      size_bytes: 42,
    },
  });
  vi.mocked(previewInstallSettingsSkill).mockResolvedValue({
    kind: 'ok',
    preview: {
      project_id: 'alpha',
      operation: 'install_attached_skill_archive',
      summary: '安装 Skill demo-skill（unclassified，1 个文件）',
      target: '.storyide/skills/demo-skill',
      skill_name: 'demo-skill',
      description: 'Installed from a settings ZIP.',
      classification: {
        category: 'unclassified',
        category_description: '尚未归类；没有足够的路由信息',
        when_to_use: [],
        avoid_when: [],
      },
      archive_id: 'e'.repeat(32),
      archive_hash: 'f'.repeat(64),
      file_count: 1,
      files: [{ path: 'SKILL.md', size_bytes: 42, sha256: 'f'.repeat(64) }],
      risk: 'high',
      before_hash: null,
      after_hash: 'f'.repeat(64),
      diff: '+SKILL.md',
      reversible: true,
    },
  });
  vi.mocked(applyInstallSettingsSkill).mockResolvedValue({
    kind: 'ok',
    result: {
      project_id: 'alpha',
      operation: 'install_attached_skill_archive',
      summary: '安装 Skill demo-skill（unclassified，1 个文件）',
      target: '.storyide/skills/demo-skill',
      skill_name: 'demo-skill',
      description: 'Installed from a settings ZIP.',
      classification: {
        category: 'unclassified',
        category_description: '尚未归类；没有足够的路由信息',
        when_to_use: [],
        avoid_when: [],
      },
      archive_id: 'e'.repeat(32),
      archive_hash: 'f'.repeat(64),
      file_count: 1,
      files: [{ path: 'SKILL.md', size_bytes: 42, sha256: 'f'.repeat(64) }],
      risk: 'high',
      before_hash: null,
      after_hash: 'f'.repeat(64),
      diff: '+SKILL.md',
      reversible: true,
      status: 'installed',
    },
  });
});

describe('SkillsSettingsPanel', () => {
  it('lists project and builtin skills and keeps builtin skills read-only', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);

    expect(await screen.findByRole('button', { name: '查看技能 story-review' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '查看技能 humanized-chinese-prose' })).toBeTruthy();

    expect(screen.getByRole('list', { name: '技能列表' }).className).toContain('@3xl:grid-cols-2');
    expect(screen.queryByRole('button', { name: '卸载技能 humanized-chinese-prose' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '查看技能 humanized-chinese-prose' }));
    expect(await screen.findByText(/内置技能只读/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '编辑' })).toBeNull();
    expect(screen.queryByRole('button', { name: '卸载技能 humanized-chinese-prose' })).toBeNull();
  });

  it('opens a skill detail view from the card and returns to the list', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '查看技能 story-review' }));

    expect(await screen.findByRole('heading', { name: 'story-review' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'SKILL.md' })).toBeTruthy();
    expect(screen.getByLabelText('技能内容').textContent).toContain('Keep the author voice');
    expect(screen.getByRole('button', { name: '返回技能列表' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '查看技能 story-review' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '返回技能列表' }));
    expect(await screen.findByRole('button', { name: '查看技能 story-review' })).toBeTruthy();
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

  it('uninstalls a project skill from its card after inline confirmation', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '卸载技能 story-review' }));

    expect(await screen.findByRole('group', { name: '确认卸载技能 story-review' })).toBeTruthy();
    expect(screen.getByText(/卸载后移入回收站/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '确认卸载' }));

    await waitFor(() => expect(previewSettingsSkillManage).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ action: 'delete', name: 'story-review' }),
    ));
    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ action: 'delete', name: 'story-review' }),
    ));
    expect(await screen.findByText('已卸载技能 story-review。')).toBeTruthy();
  });

  it('cancels an inline uninstall without calling preview or apply', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '卸载技能 story-review' }));
    expect(await screen.findByRole('group', { name: '确认卸载技能 story-review' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(screen.queryByRole('group', { name: '确认卸载技能 story-review' })).toBeNull();
    expect(previewSettingsSkillManage).not.toHaveBeenCalled();
    expect(applySettingsSkillManage).not.toHaveBeenCalled();
  });

  it('uninstalls a project skill from the detail view and returns to the list', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '查看技能 story-review' }));
    expect(await screen.findByRole('heading', { name: 'story-review' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '卸载技能 story-review' }));
    expect(await screen.findByRole('group', { name: '确认卸载技能 story-review' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '确认卸载' }));

    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ action: 'delete', name: 'story-review' }),
    ));
    expect(await screen.findByRole('button', { name: '查看技能 story-review' })).toBeTruthy();
    expect(await screen.findByText('已卸载技能 story-review。')).toBeTruthy();
  });

  it('shows an uninstall failure inside the confirmation strip', async () => {
    vi.mocked(previewSettingsSkillManage).mockResolvedValue({ kind: 'failed', detail: 'skill changed since preview (hash mismatch)' });
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '卸载技能 story-review' }));
    expect(await screen.findByRole('group', { name: '确认卸载技能 story-review' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '确认卸载' }));

    expect((await screen.findByRole('alert')).textContent).toContain('skill changed since preview');
    expect(applySettingsSkillManage).not.toHaveBeenCalled();
  });

  it('shows a catalog failure without pretending the list is empty', async () => {
    vi.mocked(fetchSettingsSkills).mockResolvedValue({ kind: 'failed', detail: '目录不可读' });
    render(<SkillsSettingsPanel projectId="alpha" />);
    expect((await screen.findByRole('alert')).textContent).toContain('目录不可读');
  });
});

describe('SkillsSettingsPanel install', () => {
  it('uploads a ZIP, previews it and confirms installation', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    await screen.findByRole('button', { name: '查看技能 story-review' });

    const file = new File([new Uint8Array(42)], 'demo-skill.zip', { type: 'application/zip' });
    fireEvent.change(screen.getByLabelText('选择技能压缩包'), { target: { files: [file] } });

    await waitFor(() => expect(uploadSettingsSkillArchive).toHaveBeenCalledWith('alpha', file));
    expect(await screen.findByText('安装技能：demo-skill')).toBeTruthy();
    expect((screen.getByLabelText('安装预览')).textContent).toContain('SKILL.md');
    expect(previewInstallSettingsSkill).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({
        archive_id: 'e'.repeat(32),
        sha256: 'f'.repeat(64),
        category: 'unclassified',
      }),
    );

    fireEvent.click(screen.getByRole('button', { name: '确认安装' }));
    await waitFor(() => expect(applyInstallSettingsSkill).toHaveBeenCalledWith(
      'alpha',
      expect.objectContaining({ archive_id: 'e'.repeat(32), sha256: 'f'.repeat(64) }),
    ));
    expect(await screen.findByText('已安装技能 demo-skill。')).toBeTruthy();
  });

  it('rejects non-ZIP files before uploading', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    await screen.findByRole('button', { name: '查看技能 story-review' });

    const file = new File(['not a zip'], 'notes.txt', { type: 'text/plain' });
    fireEvent.change(screen.getByLabelText('选择技能压缩包'), { target: { files: [file] } });
    expect((await screen.findByRole('alert')).textContent).toContain('请选择 ZIP 格式的技能压缩包');
    expect(uploadSettingsSkillArchive).not.toHaveBeenCalled();
  });

  it('requires a fresh preview after changing install classification', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    await screen.findByRole('button', { name: '查看技能 story-review' });

    const file = new File([new Uint8Array(42)], 'demo-skill.zip', { type: 'application/zip' });
    fireEvent.change(screen.getByLabelText('选择技能压缩包'), { target: { files: [file] } });
    expect(await screen.findByText('安装技能：demo-skill')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('什么时候使用'), { target: { value: '检查正文' } });
    expect(await screen.findByText('分类或提示已修改，请更新预览后再安装。')).toBeTruthy();
    expect(screen.getByRole('button', { name: '确认安装' }).hasAttribute('disabled')).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: '更新预览' }));
    await waitFor(() => expect(previewInstallSettingsSkill).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByRole('button', { name: '确认安装' }).hasAttribute('disabled')).toBe(false));
  });
});
