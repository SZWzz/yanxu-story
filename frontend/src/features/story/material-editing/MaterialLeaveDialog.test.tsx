import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { MaterialLeaveDialog } from './MaterialLeaveDialog';

describe('MaterialLeaveDialog', () => {
  it('四档选择逐一对应协调器的取值', () => {
    const onChoose = vi.fn();
    render(<MaterialLeaveDialog reason="switch-entity" onChoose={onChoose} />);

    for (const [label, choice] of [
      ['保存并离开', 'save'],
      ['保留草稿并离开', 'keep'],
      ['放弃修改', 'discard'],
      ['取消', 'cancel'],
    ] as const) {
      fireEvent.click(screen.getByRole('button', { name: label }));
      expect(onChoose).toHaveBeenLastCalledWith(choice);
    }
    expect(onChoose).toHaveBeenCalledTimes(4);
  });

  it('是个带名字的模态框，说出要做什么和哪一区没保存', () => {
    render(
      <MaterialLeaveDialog
        reason="switch-project"
        entityName="顾宁"
        sectionTitle="人物设定"
        onChoose={vi.fn()}
      />,
    );

    const dialog = screen.getByRole('alertdialog', { name: '还有未保存的输入' });
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(dialog.textContent).toContain('要切换到另一个项目。');
    expect(dialog.textContent).toContain('顾宁 · 人物设定');
  });

  it('Escape 走最保守的取消，不替作者丢字', () => {
    const onChoose = vi.fn();
    render(<MaterialLeaveDialog reason="close-detail" onChoose={onChoose} />);

    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' });

    expect(onChoose).toHaveBeenCalledWith('cancel');
  });

  it('焦点先落在保存上，键盘可以直接决定', () => {
    render(<MaterialLeaveDialog reason="switch-section" onChoose={vi.fn()} />);

    expect(document.activeElement).toBe(screen.getByRole('button', { name: '保存并离开' }));
  });
});
