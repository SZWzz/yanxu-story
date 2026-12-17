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
    expect((await screen.findByRole('alert')).textContent).toContain('请选择 ZIP 格式的 Skill 压缩包');
    expect(uploadSettingsSkillArchive).not.toHaveBeenCalled();
  });
});
