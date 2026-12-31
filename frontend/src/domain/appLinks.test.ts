import { describe, expect, it } from 'vitest';

import { formatAppLink, parseAppLink } from './appLinks';

describe('parseAppLink', () => {
  it('资料定位及草稿审阅仅由界面发起，不能从模型链接传入', () => {
    expect(formatAppLink({ kind: 'story-entity', entityId: 'c1' })).toBe('');
    expect(parseAppLink('yanxu://story/entity/c1')).toBeNull();
    expect(parseAppLink('yanxu://conversation/s1?artifactId=a1&turnId=t1&openDraft=true')).toBeNull();
    expect(formatAppLink({ kind: 'conversation', sessionId: 's1', turnId: 't1', artifactId: 'a1', openDraft: true }))
      .toBe('yanxu://conversation/s1');
  });
  it('parses every whitelisted route', () => {
    expect(parseAppLink('yanxu://version/proposals')).toEqual({ kind: 'version-proposals' });
    expect(parseAppLink('yanxu://version/proposals?proposal=bp_1')).toEqual({
      kind: 'version-proposals',
      proposalId: 'bp_1',
    });
    expect(parseAppLink('yanxu://blueprint/book')).toEqual({ kind: 'blueprint-book' });
    expect(parseAppLink('yanxu://blueprint/chapter/ch_1')).toEqual({
      kind: 'blueprint-chapter',
      chapterId: 'ch_1',
      tab: 'plan',
    });
    expect(parseAppLink('yanxu://blueprint/chapter/ch_1?tab=workflow')).toEqual({
      kind: 'blueprint-chapter',
      chapterId: 'ch_1',
      tab: 'workflow',
    });
    expect(parseAppLink('yanxu://delivery')).toEqual({ kind: 'delivery' });
    expect(parseAppLink('yanxu://delivery?chapter=ch_1&issue=chapter_not_completed')).toEqual({
      kind: 'delivery',
      chapterId: 'ch_1',
      issue: 'chapter_not_completed',
    });
    expect(parseAppLink('yanxu://conversation/agent_session_1')).toEqual({
      kind: 'conversation',
      sessionId: 'agent_session_1',
    });
  });

  it('rejects unknown routes, query keys, duplicate keys and empty values', () => {
    for (const raw of [
      'yanxu://',
      'yanxu://version',
      'yanxu://version/proposals/extra',
      'yanxu://version/proposals?project_id=other',
      'yanxu://version/proposals?proposal=',
      'yanxu://version/proposals?proposal=a&proposal=b',
      'yanxu://version/proposals?proposal=a&unknown=b',
      'yanxu://blueprint/book?tab=workflow',
      'yanxu://blueprint/chapter/ch_1?tab=sandbox',
      'yanxu://delivery?issue=not_a_code',
      'yanxu://delivery?chapter=ch_1&chapter=ch_2',
      'yanxu://conversation/',
      'yanxu://conversation/a/b',
    ]) {
      expect(parseAppLink(raw), raw).toBeNull();
    }
  });

  it('rejects unsafe characters, traversal, fragments, userinfo and overlong links', () => {
    for (const raw of [
      'http://version/proposals',
      'yanxu://version/proposals#frag',
      'yanxu://version/proposals?proposal=a%2fb',
      'yanxu://version/proposals?proposal=a%5cb',
      'yanxu://version/proposals?proposal=..',
      'yanxu://version/proposals?proposal=a\\b',
      'yanxu://version/proposals?proposal=a b',
      'yanxu://version/proposals?proposal=a@b',
      'yanxu://version/proposals?proposal=' + 'x'.repeat(129),
      'yanxu://version/proposals?proposal=' + 'x'.repeat(240),
    ]) {
      expect(parseAppLink(raw), raw).toBeNull();
    }
  });

  it('formats canonical links and round-trips them', () => {
    const targets = [
      { kind: 'version-proposals' as const },
      { kind: 'version-proposals' as const, proposalId: 'bp_1' },
      { kind: 'blueprint-book' as const },
      { kind: 'blueprint-chapter' as const, chapterId: 'ch_1', tab: 'plan' as const },
      { kind: 'blueprint-chapter' as const, chapterId: 'ch_1', tab: 'workflow' as const },
      { kind: 'delivery' as const },
      { kind: 'delivery' as const, chapterId: 'ch_1', issue: 'stale_result' as const },
      { kind: 'conversation' as const, sessionId: 'agent_session_1' },
    ];
    for (const target of targets) {
      expect(parseAppLink(formatAppLink(target))).toEqual(target);
    }
    expect(formatAppLink({ kind: 'delivery', chapterId: 'ch_1', issue: 'stale_result' })).toBe(
      'yanxu://delivery?chapter=ch_1&issue=stale_result',
    );
  });
});
