import { beforeEach, describe, expect, it } from 'vitest';
import { useWritingPreferences } from './writingPreferences';

beforeEach(() => { localStorage.clear(); useWritingPreferences.getState().reset(); });
describe('本机阅读偏好', () => {
  it('只持久化经过校验的阅读值，重新读取后保持选择', () => {
    useWritingPreferences.getState().update({ fontSize: 20, lineHeight: 2.2, width: 896 });
    useWritingPreferences.getState().reset();
    useWritingPreferences.getState().hydrate();
    expect(useWritingPreferences.getState().preferences).toEqual({
      fontSize: 20, lineHeight: 2.2, width: 896,
      indentFirstLine: false, paragraphGap: 'none', typewriter: false, focusParagraph: false,
    });
    expect(localStorage.getItem('storyide.writing-preferences.v1')).not.toContain('project');
  });
  it('损坏或越界的偏好不会破坏文稿布局', () => {
    localStorage.setItem('storyide.writing-preferences.v1', JSON.stringify({ fontSize: 900, lineHeight: 0, width: 'wide' }));
    useWritingPreferences.getState().hydrate();
    expect(useWritingPreferences.getState().preferences).toEqual({
      fontSize: 16, lineHeight: 1.9, width: 768,
      indentFirstLine: false, paragraphGap: 'none', typewriter: false, focusParagraph: false,
    });
  });
});
