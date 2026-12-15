import { describe, expect, it } from 'vitest';

import { approvalPreviewText } from './ApprovalCard';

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
});
