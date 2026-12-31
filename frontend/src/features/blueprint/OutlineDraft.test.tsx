import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { expect, it, vi } from 'vitest';
import { OutlineDraft, type OutlineViewMode } from './OutlineDraft';

function setup(initial: string) {
  const prepare = vi.fn();
  const explore = vi.fn();
  function Harness() {
    const [value, setValue] = useState(initial);
    const [mode, setMode] = useState<OutlineViewMode>('list');
    return <>
      <button onClick={() => setMode('list')}>文档</button>
      <button onClick={() => setMode('board')}>故事板</button>
      <button onClick={() => setMode('threads')}>故事线</button>
      <button onClick={() => setValue('丙丁')}>换稿</button>
      <OutlineDraft value={value} onChange={setValue} mode={mode} onMode={setMode} organizing
        onPrepareChapter={prepare} onExplore={explore} />
    </>;
  }
  render(<Harness />);
  return { prepare, explore };
}

const area = () => screen.getByRole('textbox', { name: '大纲原文' }) as HTMLTextAreaElement;
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
const click = (name: string) => fireEvent.click(button(name));
const select = (start: number, end: number) => {
  area().setSelectionRange(start, end);
  fireEvent.select(area());
};

it('换视图、重排或换稿不会把旧选区套到另一段，撤销只撤最近一次整理', () => {
  setup('甲\n\n乙');
  select(0, 1);
  expect(button('用选段建章')).toBeTruthy();
  click('故事板');
  click('下移 甲');
  click('文档');
  expect(area().value).toBe('乙\n\n甲');
  expect(screen.queryByText('用选段建章')).toBeNull();
  click('撤销上次整理');
  expect(area().value).toBe('甲\n\n乙');
  expect(screen.queryByText('撤销上次整理')).toBeNull();
  select(0, 1);
  click('故事线');
  click('文档');
  expect(screen.queryByText('用选段建章')).toBeNull();
  select(0, 1);
  click('换稿');
  expect(screen.queryByText('用选段建章')).toBeNull();
});

it('旧稿的回车换行不影响预填和从卡片返回原句，保留选段中的缩进', () => {
  const { prepare, explore } = setup('甲\r\n\r\n  乙。\r\n丙。');
  select(3, 7);
  click('用选段建章');
  expect(prepare).toHaveBeenCalledWith('  乙。');
  click('试写这一场');
  expect(explore.mock.calls[0][0]).toContain('「乙。」');
  click('故事板');
  click('乙。 丙。');
  expect(area().value.slice(area().selectionStart, area().selectionEnd)).toBe('  乙。\n丙。');
});

it('切换标记只替换当前行的标记，保留缩进、选区和前后文字', () => {
  setup('开场\n  ##  天光\n结尾');
  select(9, 11);
  click('场景');
  expect(area().value).toBe('开场\n  ###  天光\n结尾');
  expect(area().value.slice(area().selectionStart, area().selectionEnd)).toBe('天光');
  click('章');
  expect(area().value).toBe('开场\n  ##  天光\n结尾');
  click('撤销上次整理');
  expect(area().value).toBe('开场\n  ###  天光\n结尾');
});

it('场景只能在本章内移动，拖到别章也不会被拆走', () => {
  setup('## 甲\n### 一\n### 二\n## 乙\n### 三');
  click('故事板');
  expect(button('上移 一').disabled).toBe(true);
  expect(button('下移 二').disabled).toBe(true);
  const source = button('一').closest('li')!;
  fireEvent.dragStart(source, { dataTransfer: { setData: vi.fn() } });
  fireEvent.drop(button('三').closest('li')!);
  expect(screen.queryByText('撤销上次整理')).toBeNull();
  click('上移 二');
  click('文档');
  expect(area().value).toBe('## 甲\n### 二\n### 一\n## 乙\n### 三');
});

it('不能在标记内拆段，遇到已有换行只补一个空行', () => {
  setup('## 甲\n乙');
  select(1, 1);
  expect(button('从这里拆开').disabled).toBe(true);
  select(5, 5);
  click('从这里拆开');
  expect(area().value).toBe('## 甲\n\n乙');
  expect(area().selectionStart).toBe(6);
});

it('故事线按需展开未分线的片段，点选后确实回到对应原句', () => {
  const { prepare } = setup('甲 #家\n\n还没想好');
  click('故事线');
  const toggle = screen.getByText(/未分线/);
  expect(toggle.closest('details')?.open).toBe(false);
  fireEvent.click(toggle);
  click('还没想好');
  click('用选段建章');
  expect(prepare).toHaveBeenCalledWith('还没想好');
});

it('回到同一份原文时恢复插入点与滚动，不复用其他作品或变动前的位置', () => {
  const show = (projectId = 'return', value = '早市\n\n晚饭') =>
    render(<OutlineDraft projectId={projectId} value={value} onChange={vi.fn()} mode="list" onMode={vi.fn()} organizing={false} />);
  const original = show();
  select(5, 5);
  area().scrollTop = 80;
  fireEvent.scroll(area());
  original.unmount();
  const another = show('other');
  expect(area().scrollTop).toBe(0);
  another.unmount();
  const restored = show();
  expect([area().selectionStart, area().selectionEnd, area().scrollTop]).toEqual([5, 5, 80]);
  restored.unmount();
  show('return', '新的开头');
  expect(area().scrollTop).toBe(0);
});
