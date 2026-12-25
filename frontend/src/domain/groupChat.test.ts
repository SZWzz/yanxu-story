import { describe, expect, it } from 'vitest';
import type { SimulationStageEvent } from '../services/simulations';
import {
  GROUP_CHAT_TAB_PREFIX,
  actorMentionIds,
  groupChatRoomIdFromTab,
  groupChatTabId,
  visibleGroupMessages,
} from './groupChat';

function event(key: string, type: string | undefined, text?: string): SimulationStageEvent {
  return {
    key, revision: 1, actor_id: 'actor', visibility: 'public', created_at: 1,
    value: { event_type: type, public_text: text },
  };
}

describe('group chat tab identity', () => {
  it('namespaces rooms so a room id is never mistaken for an Agent session id', () => {
    const tab = groupChatTabId('sim_42');
    expect(tab).toBe(`${GROUP_CHAT_TAB_PREFIX}sim_42`);
    expect(groupChatRoomIdFromTab(tab)).toBe('sim_42');
    expect(groupChatRoomIdFromTab('agent_session_42')).toBeNull();
    expect(groupChatRoomIdFromTab(`${GROUP_CHAT_TAB_PREFIX}   `)).toBeNull();
  });
});

describe('group chat mentions', () => {
  const cast = [
    { actor_id: 'a', name: '审校' },
    { actor_id: 'b', name: '审校助理' },
    { actor_id: 'c', name: '节奏编辑' },
  ];
  it('resolves longest names and ids, only from this room, once in order', () => {
    expect(actorMentionIds('先 @审校助理，再 @审校；重复 @c；@c', cast)).toEqual(['b', 'a', 'c']);
    expect(actorMentionIds('@节奏编辑，这里 @不在本房 和 @审校助理。', cast)).toEqual(['c', 'b']);
    expect(actorMentionIds('节奏编辑 没有 @', cast)).toEqual([]);
    expect(actorMentionIds('@节奏', cast)).toEqual([]);
  });
});

describe('visible group chat events', () => {
  it('keeps spoken rows and terminal notices, but never control rows or empty replies', () => {
    const events = [
      event('a', 'author_message', '一起检查。'),
      event('b', 'actor_message', '先核对时间线。'),
      event('c', 'actor_message', '   '),
      event('d', 'run_started', ''),
      event('e', 'run_completed', '成功'),
      event('f', 'run_failed'),
      event('g', 'run_cancelled'),
      event('h', 'member_retry', '正在重试'),
      event('i', 'member_skipped'),
      event('j', 'room_renamed', '改名通知'),
      event('k', 'room_updated', '目标通知'),
    ];
    expect(visibleGroupMessages(events).map(row => row.key)).toEqual(['a', 'b', 'f', 'g']);
  });
});
