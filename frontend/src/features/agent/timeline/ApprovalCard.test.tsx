import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ApprovalItem, approvalPreviewText } from './ApprovalCard';

describe('approval preview text', () => {
  it('shows why a skill is being proposed', () => {
    const text = approvalPreviewText({
      summary: 'create Skill new-skill',
      target: '.storyide/skills/new-skill/SKILL.md',
      reason: '这个流程这一会话已经走过两次。',
      diff: '+ 正文',
    });

    expect(text).toContain('为什么：这个流程这一会话已经走过两次。');
  });

  it('omits the reason line when the preview carries none', () => {
    const text = approvalPreviewText({ summary: 'create Skill x', target: 'y' });

    expect(text).not.toContain('为什么：');
  });

  it('includes skill classification and high-risk tool summary when installing a skill archive', () => {
    const text = approvalPreviewText({
      summary: '安装 Skill demo-skill（story-review，2 个文件）',
      target: '.storyide/skills/demo-skill',
      classification: {
        category: 'story-review',
        when_to_use: ['核对时间线'],
        avoid_when: ['续写正文'],
      },
      tool_summary: {
        allowed_tools: ['read_chapter', 'write_file'],
        requires_tools: ['read_chapter'],
        high_risk_tools: ['write_file'],
      },
    });

    expect(text).toContain('分类：story-review');
    expect(text).toContain('什么时候使用：核对时间线');
    expect(text).toContain('允许工具声明：read_chapter、write_file');
    expect(text).toContain('依赖工具声明：read_chapter');
    expect(text).toContain('高风险工具声明：write_file');
  });

  it('renders an explicit install skill title instead of a generic action label', () => {
    render(
      <ApprovalItem
        item={{
          interaction_id: 'int-1',
          tool_name: 'install_attached_skill_archive',
          args: { path: '.storyide/skills/demo-skill' },
          preview: { summary: '安装 Skill demo-skill', target: '.storyide/skills/demo-skill' },
        }}
        waitingKind="approval"
        queueIndex={1}
        queueTotal={1}
        expiresAt={null}
        onAction={vi.fn()}
        resolvingInteractionId={null}
        interactionErrors={{}}
        interactionResults={{}}
      />,
    );

    expect(screen.getByRole('heading', { name: '允许 Agent 安装 Agent 技能「demo-skill」吗？' })).toBeTruthy();
  });
});
