import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ProjectSwitch } from './ProjectSwitch';

describe('ProjectSwitch', () => {
  it('exposes a controlled switch with its description and disabled state', () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <ProjectSwitch
        label="启用自动索引"
        checked={false}
        description="保存后后台开始整理资料。"
        onChange={onChange}
      />,
    );

    const control = screen.getByRole('switch', { name: '启用自动索引' }) as HTMLInputElement;
    expect(control.checked).toBe(false);
    expect(control.getAttribute('aria-describedby')).toBeTruthy();
    expect(document.getElementById(control.getAttribute('aria-describedby') ?? '')?.textContent)
      .toContain('保存后后台开始整理资料。');

    fireEvent.click(control);
    expect(onChange).toHaveBeenCalledWith(true);

    rerender(
      <ProjectSwitch
        label="启用自动索引"
        checked
        description="保存后后台开始整理资料。"
        onChange={onChange}
        disabled
      />,
    );
    const selectedControl = screen.getByRole('switch', { name: '启用自动索引' }) as HTMLInputElement;
    expect(selectedControl.checked).toBe(true);
    expect(selectedControl.disabled).toBe(true);
  });
});
