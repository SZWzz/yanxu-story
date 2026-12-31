import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { AuthorizationModeControl } from './AuthorizationModeControl';

describe('AuthorizationModeControl', () => {
  it('exposes ask, auto, and full as one selection group with the existing explanations', async () => {
    render(<AuthorizationModeControl value="auto" disabled={false} onChange={vi.fn()} />);
    const trigger = screen.getByRole('button', { name: '授权模式：帮我批准' });
    expect(trigger.textContent).toContain('授权');
    expect(trigger.textContent).toContain('帮我批准');
    fireEvent.click(trigger);

    const group = await screen.findByRole('radiogroup', { name: '授权模式' }, { timeout: 5000 });
    const radios = within(group).getAllByRole('radio');
    expect(radios).toHaveLength(3);
    expect((within(group).getByRole('radio', { name: /帮我批准/ }) as HTMLInputElement).checked).toBe(true);
    expect(group.textContent).toContain('新任务默认使用。可直接修改普通故事资料，改正文或进行高风险操作前仍会请你确认。');
    expect(group.textContent).toContain('助手可以直接使用所有可用工具，包括改稿和删除内容。Yanxu Story 的安全限制仍然有效。');
  });

  it('opens an icon menu with the current mode selected and reports a new choice', async () => {
    const onChange = vi.fn();
    render(<AuthorizationModeControl value="ask" disabled={false} onChange={onChange} />);

    const trigger = screen.getByRole('button', { name: '授权模式：请求批准' });
    expect(trigger.getAttribute('aria-haspopup')).toBe('dialog');
    fireEvent.click(trigger);

    const menu = await screen.findByRole('dialog', { name: '授权模式' });
    expect((within(menu).getByRole('radio', { name: '请求批准' }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(menu).getByRole('radio', { name: '帮我批准' }));

    expect(onChange).toHaveBeenCalledWith('auto');
    expect(screen.queryByRole('dialog', { name: '授权模式' })).toBeNull();
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
    expect(menu).toBeTruthy();
  });

  it('keeps keyboard focus on the help control when its explanation expands', async () => {
    render(<AuthorizationModeControl value="ask" disabled={false} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '授权模式：请求批准' }));

    const help = await screen.findByRole('button', { name: '了解更多' });
    help.focus();
    fireEvent.click(help);

    expect(screen.getByRole('note').textContent).toContain('只对当前任务生效');
    expect(document.activeElement).toBe(help);
  });

  it('点击说明文字同样选择对应模式，且只报告一次修改', async () => {
    const onChange = vi.fn();
    render(<AuthorizationModeControl value="ask" disabled={false} onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: '授权模式：请求批准' }));
    fireEvent.click(await screen.findByText('新任务默认使用。可直接修改普通故事资料，改正文或进行高风险操作前仍会请你确认。'));
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('auto');
    expect(screen.queryByRole('dialog', { name: '授权模式' })).toBeNull();
  });

  it('constrains the menu to a narrow viewport and keeps its contents scrollable', async () => {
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

      const menu = await screen.findByRole('dialog', { name: '授权模式' });
      expect(menu.className).toContain('max-h-[calc(100dvh-16px)]');
      expect(menu.className).toContain('overflow-y-auto');
    } finally {
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth });
      Object.defineProperty(window, 'innerHeight', { configurable: true, value: originalHeight });
    }
  });

  it('方向键仅移动焦点不自动提交关闭，按 Enter/Space 才确认并关闭', async () => {
    const onChange = vi.fn();
    render(<AuthorizationModeControl value="ask" disabled={false} onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: '授权模式：请求批准' }));

    const menu = await screen.findByRole('dialog', { name: '授权模式' });
    const askRadio = within(menu).getByRole('radio', { name: '请求批准' });
    askRadio.focus();
    fireEvent.keyDown(askRadio, { key: 'ArrowDown' });

    // 仍在菜单中，未误提交或关闭
    expect(screen.getByRole('dialog', { name: '授权模式' })).toBeTruthy();
    expect(onChange).not.toHaveBeenCalled();

    const autoRadio = within(menu).getByRole('radio', { name: '帮我批准' });
    expect(document.activeElement).toBe(autoRadio);
    fireEvent.keyDown(autoRadio, { key: 'Enter' });

    expect(onChange).toHaveBeenCalledWith('auto');
    expect(screen.queryByRole('dialog', { name: '授权模式' })).toBeNull();
  });
});
