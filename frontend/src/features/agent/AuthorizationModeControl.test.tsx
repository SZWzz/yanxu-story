import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { AuthorizationModeControl } from './AuthorizationModeControl';

describe('AuthorizationModeControl', () => {
  it('opens an icon menu with the current mode selected and reports a new choice', () => {
    const onChange = vi.fn();
    render(<AuthorizationModeControl value="ask" disabled={false} onChange={onChange} />);

    const trigger = screen.getByRole('button', { name: '授权模式：请求批准' });
    expect(trigger.getAttribute('aria-haspopup')).toBe('dialog');
    fireEvent.click(trigger);

    const menu = screen.getByRole('dialog', { name: '授权模式' });
    const selectedOption = within(menu).getAllByRole('button').find((button) => button.getAttribute('aria-pressed') === 'true');
    expect(selectedOption?.textContent).toContain('请求批准');
    fireEvent.click(within(menu).getByRole('button', { name: /^帮我批准/ }));

    expect(onChange).toHaveBeenCalledWith('auto');
    expect(screen.queryByRole('dialog', { name: '授权模式' })).toBeNull();
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
    expect(menu).toBeTruthy();
  });

  it('keeps keyboard focus on the help control when its explanation expands', () => {
    render(<AuthorizationModeControl value="ask" disabled={false} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '授权模式：请求批准' }));

    const help = screen.getByRole('button', { name: '了解更多' });
    help.focus();
    fireEvent.click(help);

    expect(screen.getByRole('note').textContent).toContain('仅作用于当前任务');
    expect(document.activeElement).toBe(help);
  });

  it('keeps the menu inside the viewport and constrains its height on a narrow screen', () => {
    const originalWidth = window.innerWidth;
    const originalHeight = window.innerHeight;
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 320 });
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 440 });

    try {
      render(<AuthorizationModeControl value="ask" disabled={false} onChange={vi.fn()} />);
      const trigger = screen.getByRole('button', { name: '授权模式：请求批准' });
      trigger.getBoundingClientRect = () => ({
        x: 280, y: 400, left: 280, top: 400, right: 312, bottom: 432,
        width: 32, height: 32, toJSON: () => ({}),
      });
      fireEvent.click(trigger);

      const menu = screen.getByRole('dialog', { name: '授权模式' });
      expect(Number.parseFloat((menu as HTMLElement).style.left)).toBeGreaterThanOrEqual(8);
      expect(Number.parseFloat((menu as HTMLElement).style.left) + Number.parseFloat((menu as HTMLElement).style.width))
        .toBeLessThanOrEqual(312);
      expect(Number.parseFloat((menu as HTMLElement).style.maxHeight)).toBeLessThanOrEqual(424);
      expect((menu as HTMLElement).style.overflowY).toBe('auto');
    } finally {
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth });
      Object.defineProperty(window, 'innerHeight', { configurable: true, value: originalHeight });
    }
  });
});
