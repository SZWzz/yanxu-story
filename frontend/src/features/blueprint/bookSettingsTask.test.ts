import { expect, it } from 'vitest';
import { bookSettingsTask } from './bookSettingsTask';

it('把范围与素材分开，首行保留作者请求', () => {
  const selection = { sections: ['themes'], character_ids: [], base_revision_id: null } as const;
  const task = bookSettingsTask(selection, '只记录这句。');
  expect(task.text).toBe('请拟定全书蓝图提案，只改我选中的设定，交给我审阅。其他内容保留原样。\n\n以下是我选的素材，保留原意。\n「只记录这句。」');
  expect(task).toMatchObject({ candidateOnly: true, bookSelection: selection });
  expect(bookSettingsTask(selection).text).not.toContain('素材');
});
