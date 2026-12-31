import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApprovalItem, approvalPreviewText } from './ApprovalCard';

afterEach(() => {
  vi.useRealTimers();
});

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
    expect(text).toContain('技能列出的可用工具：读取章节正文（read_chapter）、写入文件（write_file）');
    expect(text).toContain('技能需要的工具：读取章节正文（read_chapter）');
    expect(text).toContain('技能列出的高风险工具：写入文件（write_file）');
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

    expect(screen.getByRole('heading', { name: '允许 AI 助手安装技能包「demo-skill」吗？' })).toBeTruthy();
  });

  it('ticks expiration countdown every second and disables approve/reject once expired', () => {
    vi.useFakeTimers();
    const base = Date.parse('2026-12-27T12:00:00Z');
    vi.setSystemTime(base);
    const expiresAt = new Date(base + 2_000).toISOString();
    const onAction = vi.fn();

    render(
      <ApprovalItem
        item={{
          interaction_id: 'int-exp',
          tool_name: 'write_file',
          args: { path: 'chapters/ch1.md', content: 'abc' },
        }}
        waitingKind="approval"
        queueIndex={1}
        queueTotal={1}
        expiresAt={expiresAt}
        onAction={onAction}
        resolvingInteractionId={null}
        interactionErrors={{}}
        interactionResults={{}}
      />,
    );

    expect(screen.getByTestId('interaction-expires').textContent).toBe('2 秒后过期');
    expect((screen.getByRole('button', { name: '批准' }) as HTMLButtonElement).disabled).toBe(false);

    act(() => {
      vi.advanceTimersByTime(1_000);
    });
    expect(screen.getByTestId('interaction-expires').textContent).toBe('1 秒后过期');

    act(() => {
      vi.advanceTimersByTime(1_000);
    });
    expect(screen.getByText('确认请求已过期')).toBeTruthy();
    expect((screen.getByRole('button', { name: '批准' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '拒绝' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '批准' }));
    expect(onAction).not.toHaveBeenCalled();
  });

  it('formats nested object and array restArgs without [object Object] or raw JSON', () => {
    render(
      <ApprovalItem
        item={{
          interaction_id: 'int-args',
          tool_name: 'write_material_change',
          args: {
            tags: ['悬疑', '港口'],
            meta: { priority: 'high', confirmed: true },
          },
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

    const details = screen.getByText('技术详情').closest('details')!;
    const text = details.textContent ?? '';
    expect(text).not.toContain('[object Object]');
    expect(text).not.toContain('{"priority"');
    expect(text).toContain('悬疑');
    expect(text).toContain('港口');
    expect(text).toContain('是');
  });
});
