import { beforeEach, expect, it } from 'vitest';
import { useQuotedPassagesStore } from './quotedPassages';

const quotes = useQuotedPassagesStore.getState;
beforeEach(() => quotes().reset());

function quote(sessionId: string | null) {
  quotes().selectScope('a', sessionId);
  quotes().quoteForRewrite({ documentId: 'doc', path: '一.md', text: '灯亮了', fingerprint: 'base',
    start: 0, end: 3, dirty: false, characters: 3 });
}

it('手动从首页新建对话时把尚未归属任务的选段交给新对话一次', () => {
  quote(null);
  quotes().bindHomeQuotes('a', 'new');
  quotes().selectScope('a', 'new');
  expect(quotes().passages[0]?.text).toBe('灯亮了');
  expect(quotes().pendingWorkflow).toBe('rewrite_selection');
  quotes().selectScope('a', null);
  expect(quotes().passages).toEqual([]);
});

it('切换任务、异项目与已绑定的选段不可跟随新建', () => {
  quote(null);
  quotes().bindHomeQuotes('b', 'new');
  quotes().selectScope('a', 'existing');
  expect(quotes().passages).toEqual([]);
  quote('existing');
  quotes().bindHomeQuotes('a', 'new');
  quotes().selectScope('a', 'new');
  expect(quotes().passages).toEqual([]);
  quotes().selectScope('a', 'existing');
  expect(quotes().passages[0]?.text).toBe('灯亮了');
});
