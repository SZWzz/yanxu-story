import { describe, expect, it } from 'vitest';

import {
  changedFieldValues,
  draftFromValues,
  invalidFieldDrafts,
  numberDraftToValue,
  textDraftToValue,
} from './materialFieldDraft';

describe('materialFieldDraft', () => {
  it('空与零不是一回事', () => {
    expect(numberDraftToValue('0')).toEqual({ kind: 'valid', value: '0' });
    expect(numberDraftToValue('')).toEqual({ kind: 'empty' });
    expect(numberDraftToValue('   ')).toEqual({ kind: 'empty' });
    expect(numberDraftToValue('1e3').kind).toBe('invalid');
    expect(numberDraftToValue('abc').kind).toBe('invalid');
    expect(numberDraftToValue('1.500')).toEqual({ kind: 'valid', value: '1.500' });

    expect(textDraftToValue('  旧铜  ')).toBe('旧铜');
    expect(textDraftToValue('   ')).toBeNull();
  });

  it('只提交改过的字段；缺键表示保留原值', () => {
    const payload = changedFieldValues(
      { f1: '旧铜', f2: '开锁', f3: '' },
      { f1: '旧铜', f2: '开锁' },
      { f1: 'text', f2: 'text', f3: 'text' },
    );

    // 全都没改（f3 本来就是“没有值”，草稿也是空）→ 一个字段都不提交。
    expect(payload).toEqual({});
  });

  it('原来有值、现在清空 → 提交 null（清除值但保留绑定）', () => {
    const payload = changedFieldValues(
      { f1: '   ' },
      { f1: '旧铜' },
      { f1: 'text' },
    );

    expect(payload).toEqual({ f1: null });
  });

  it('非法的数字不进 payload，并被单独列出来', () => {
    const drafts = { n1: '1e3', n2: '0' };
    const types = { n1: 'number', n2: 'number' };

    expect(invalidFieldDrafts(drafts, types)).toEqual(['n1']);
    expect(changedFieldValues(drafts, {}, types)).toEqual({ n2: '0' });
  });

  it('读回的值能直接变成草稿', () => {
    expect(draftFromValues({ f1: '0', f2: null, f3: '渡船' })).toEqual({
      f1: '0', f2: '', f3: '渡船',
    });
  });
});
