import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

function editorCategoryTrigger(): HTMLElement {
  const trigger = screen
    .getAllByRole('button', { name: /技能分类/ })
    .find((candidate) => candidate.getAttribute('aria-haspopup') === 'listbox');
  if (!trigger) throw new Error('No category listbox trigger found');
  return trigger;
}

async function chooseEditorCategory(optionLabel: string) {
  fireEvent.click(editorCategoryTrigger());
  fireEvent.click(await screen.findByRole('option', { name: optionLabel }));
}

describe('SkillsSettingsPanel manage classification', () => {
  it('creates a skill with a category and routing cues, and applies the previewed payload', async () => {
    vi.mocked(previewSettingsSkillManage).mockImplementation(async (_projectId, payload) => ({
      kind: 'ok',
      preview: {
        ...PREVIEW,
        action: payload.action,
        skill_name: payload.name,
        summary: `${payload.action} Skill ${payload.name}`,
        target: `.storyide/skills/${payload.name}/SKILL.md`,
        classification: {
          category: payload.category ?? 'unclassified',
          category_description: '审阅与校对',
          when_to_use: payload.when_to_use ?? [],
          avoid_when: payload.avoid_when ?? [],
        },
      },
    }));
    render(<SkillsSettingsPanel projectId="alpha" />);
    await screen.findByRole('button', { name: '查看技能 story-review' });

    fireEvent.click(screen.getByRole('button', { name: '新建技能' }));
    const content = '---\nname: chapter-check\ndescription: 逐步检查正文\n---\n\n正文\n';
    fireEvent.change(screen.getByLabelText('技能名称'), { target: { value: 'chapter-check' } });
    fireEvent.change(screen.getByLabelText('SKILL.md 内容'), { target: { value: content } });
    await chooseEditorCategory('审阅与校对');
    fireEvent.change(screen.getByLabelText('什么时候使用'), {
      target: { value: '检查正文\n核对事实，检查人物' },
    });
    fireEvent.change(screen.getByLabelText('什么时候不用'), {
      target: { value: '改写正文、润色全文' },
    });
    fireEvent.click(screen.getByRole('button', { name: '预览变更' }));

    expect(await screen.findByText('create Skill chapter-check')).toBeTruthy();
    const payload = {
      action: 'create',
      name: 'chapter-check',
      content,
      category: 'story-review',
      when_to_use: ['检查正文', '核对事实', '检查人物'],
      avoid_when: ['改写正文', '润色全文'],
    };
    expect(previewSettingsSkillManage).toHaveBeenCalledWith('alpha', payload);
    const previewSection = screen.getByRole('region', { name: '技能变更预览' });
    expect(within(previewSection).getByText('审阅与校对')).toBeTruthy();
    expect(within(previewSection).getByText('检查正文；核对事实；检查人物')).toBeTruthy();
    expect(within(previewSection).getByText('改写正文；润色全文')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '确认应用' }));
    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith('alpha', payload));
  });

  it('previews and applies unclassified defaults for a new skill without routing cues', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    await screen.findByRole('button', { name: '查看技能 story-review' });

    fireEvent.click(screen.getByRole('button', { name: '新建技能' }));
    const content = '---\nname: plain-skill\ndescription: 默认分类\n---\n\n正文\n';
    fireEvent.change(screen.getByLabelText('技能名称'), { target: { value: 'plain-skill' } });
    fireEvent.change(screen.getByLabelText('SKILL.md 内容'), { target: { value: content } });
    expect(editorCategoryTrigger().textContent).toContain('未归类');
    expect((screen.getByLabelText('什么时候使用') as HTMLTextAreaElement).value).toBe('');
    expect((screen.getByLabelText('什么时候不用') as HTMLTextAreaElement).value).toBe('');

    fireEvent.click(screen.getByRole('button', { name: '预览变更' }));
    expect(await screen.findByText('create Skill plain-skill')).toBeTruthy();
    const payload = {
      action: 'create',
      name: 'plain-skill',
      content,
      category: 'unclassified',
      when_to_use: [],
      avoid_when: [],
    };
    expect(previewSettingsSkillManage).toHaveBeenCalledWith('alpha', payload);

    fireEvent.click(screen.getByRole('button', { name: '确认应用' }));
    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith('alpha', payload));
  });

  it('loads existing classification when editing and previews updated values', async () => {
    const existingContent = '---\nname: story-review\ndescription: 审阅正文\n---\n\n# Review\n\n保持作者声音。\n';
    vi.mocked(viewSettingsSkill).mockResolvedValue({
      kind: 'ok',
      skill: {
        ...PROJECT_VIEW,
        content: existingContent,
        metadata: {
          ...PROJECT_VIEW.metadata,
          category: 'story-review',
          when_to_use: ['检查正文'],
          avoid_when: ['改写正文'],
        },
      },
    });
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '查看技能 story-review' }));
    expect(await screen.findByRole('heading', { name: 'story-review' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));

    expect(editorCategoryTrigger().textContent).toContain('审阅与校对');
    expect((screen.getByLabelText('什么时候使用') as HTMLTextAreaElement).value).toBe('检查正文');
    expect((screen.getByLabelText('什么时候不用') as HTMLTextAreaElement).value).toBe('改写正文');

    await chooseEditorCategory('正文写作');
    fireEvent.change(screen.getByLabelText('什么时候使用'), {
      target: { value: '核对事实、检查正文\n校对错字' },
    });
    fireEvent.change(screen.getByLabelText('什么时候不用'), {
      target: { value: '改写正文\n代写全文' },
    });
    fireEvent.click(screen.getByRole('button', { name: '预览变更' }));

    expect(await screen.findByText('update Skill story-review')).toBeTruthy();
    const payload = {
      action: 'update',
      name: 'story-review',
      content: existingContent,
      expected_hash: FINGERPRINT,
      category: 'story-writing',
      when_to_use: ['核对事实', '检查正文', '校对错字'],
      avoid_when: ['改写正文', '代写全文'],
    };
    expect(previewSettingsSkillManage).toHaveBeenCalledWith('alpha', payload);

    fireEvent.click(screen.getByRole('button', { name: '确认应用' }));
    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith('alpha', payload));
  });

  it('offers a dynamic option when editing a skill with a custom category', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '查看技能 story-review' }));
    expect(await screen.findByRole('heading', { name: 'story-review' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));

    const trigger = editorCategoryTrigger();
    expect(trigger.textContent).toContain('自定义：review');
    fireEvent.click(trigger);
    expect(await screen.findByRole('option', { name: '自定义：review' })).toBeTruthy();
    expect((screen.getByLabelText('什么时候使用') as HTMLTextAreaElement).value).toBe('');
    expect((screen.getByLabelText('什么时候不用') as HTMLTextAreaElement).value).toBe('');
  });

  it('falls back to unclassified and empty hints when the viewed skill has no metadata', async () => {
    vi.mocked(viewSettingsSkill).mockResolvedValue({
      kind: 'ok',
      skill: { ...PROJECT_VIEW, metadata: undefined },
    });
    render(<SkillsSettingsPanel projectId="alpha" />);
    fireEvent.click(await screen.findByRole('button', { name: '查看技能 story-review' }));
    expect(await screen.findByRole('heading', { name: 'story-review' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));

    expect(editorCategoryTrigger().textContent).toContain('未归类');
    expect((screen.getByLabelText('什么时候使用') as HTMLTextAreaElement).value).toBe('');
    expect((screen.getByLabelText('什么时候不用') as HTMLTextAreaElement).value).toBe('');
    fireEvent.click(screen.getByRole('button', { name: '预览变更' }));
    expect(await screen.findByText('update Skill story-review')).toBeTruthy();
    expect(previewSettingsSkillManage).toHaveBeenCalledWith('alpha', {
      action: 'update',
      name: 'story-review',
      content: PROJECT_VIEW.content,
      expected_hash: FINGERPRINT,
      category: 'unclassified',
      when_to_use: [],
      avoid_when: [],
    });
  });

  it('keeps a preview stale through any field edit until the change is re-previewed', async () => {
    render(<SkillsSettingsPanel projectId="alpha" />);
    await screen.findByRole('button', { name: '查看技能 story-review' });

    fireEvent.click(screen.getByRole('button', { name: '新建技能' }));
    const firstContent = '---\nname: stale-skill\ndescription: v1\n---\n\n正文一\n';
    fireEvent.change(screen.getByLabelText('技能名称'), { target: { value: 'stale-skill' } });
    fireEvent.change(screen.getByLabelText('SKILL.md 内容'), { target: { value: firstContent } });
    fireEvent.click(screen.getByRole('button', { name: '预览变更' }));
    expect(await screen.findByText('create Skill stale-skill')).toBeTruthy();

    const confirm = () => screen.getByRole('button', { name: '确认应用' }) as HTMLButtonElement;
    const staleText = '分类、提示或内容已修改，请更新预览后再保存。';
    expect(confirm().disabled).toBe(false);
    expect(screen.queryByText(staleText)).toBeNull();

    let previewCalls = 1;
    const repreview = async () => {
      fireEvent.click(screen.getByRole('button', { name: '预览变更' }));
      previewCalls += 1;
      await waitFor(() => expect(previewSettingsSkillManage).toHaveBeenCalledTimes(previewCalls));
      await waitFor(() => expect(confirm().disabled).toBe(false));
      expect(screen.queryByText(staleText)).toBeNull();
    };
    const expectStale = async () => {
      expect(await screen.findByText(staleText)).toBeTruthy();
      expect(confirm().disabled).toBe(true);
      fireEvent.click(confirm());
      expect(applySettingsSkillManage).not.toHaveBeenCalled();
    };

    await chooseEditorCategory('正文写作');
    await expectStale();
    await repreview();

    fireEvent.change(screen.getByLabelText('什么时候使用'), { target: { value: '检查正文' } });
    await expectStale();
    await repreview();

    fireEvent.change(screen.getByLabelText('什么时候不用'), { target: { value: '改写正文' } });
    await expectStale();
    await repreview();

    const secondContent = '---\nname: stale-skill\ndescription: v2\n---\n\n正文二\n';
    fireEvent.change(screen.getByLabelText('SKILL.md 内容'), { target: { value: secondContent } });
    await expectStale();
    await repreview();

    fireEvent.change(screen.getByLabelText('技能名称'), { target: { value: 'stale-skill-2' } });
    await expectStale();
    await repreview();
    expect(await screen.findByText('create Skill stale-skill-2')).toBeTruthy();

    fireEvent.click(confirm());
    await waitFor(() => expect(applySettingsSkillManage).toHaveBeenCalledWith('alpha', {
      action: 'create',
      name: 'stale-skill-2',
      content: secondContent,
      category: 'story-writing',
      when_to_use: ['检查正文'],
      avoid_when: ['改写正文'],
    }));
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
