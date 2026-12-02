import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import { SegmentedControl } from './SegmentedControl';

const OPTIONS = ['ask', 'auto', 'full'] as const;

const attr = (node: Element, name: string) => node.getAttribute(name);

describe('SegmentedControl', () => {
  it('can associate each tab with its corresponding panel', () => {
    render(<SegmentedControl ariaLabel="连接设置分类" options={OPTIONS} value="ask" onChange={vi.fn()} idPrefix="connection" />);
    const tab = screen.getByRole('tab', { name: 'ask' });
    expect(tab.id).toBe('connection-tab-ask');
    expect(tab.getAttribute('aria-controls')).toBe('connection-panel-ask');
  });

  it('fires onChange from a click and from arrow keys', () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl ariaLabel="授权模式" options={OPTIONS} value="ask" onChange={onChange} />,
    );

    fireEvent.click(screen.getByRole('tab', { name: 'auto' }));
    expect(onChange).toHaveBeenLastCalledWith('auto');

    // Only the selected tab is in the tab order; the rest are reached by arrow keys.
    expect(attr(screen.getByRole('tab', { name: 'ask' }), 'tabindex')).toBe('0');
    expect(attr(screen.getByRole('tab', { name: 'auto' }), 'tabindex')).toBe('-1');
    expect(attr(screen.getByRole('tab', { name: 'ask' }), 'aria-selected')).toBe('true');
    fireEvent.keyDown(screen.getByRole('tab', { name: 'ask' }), { key: 'ArrowRight' });
    expect(onChange).toHaveBeenLastCalledWith('auto');
    fireEvent.keyDown(screen.getByRole('tab', { name: 'ask' }), { key: 'ArrowLeft' });
    expect(onChange).toHaveBeenLastCalledWith('full');
  });

  it('is inert while disabled: no click, no key, and assistive tech sees it disabled', () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        ariaLabel="授权模式"
        options={OPTIONS}
        value="ask"
        onChange={onChange}
        disabled
      />,
    );

    expect(attr(screen.getByRole('tablist'), 'aria-disabled')).toBe('true');
    for (const option of OPTIONS) {
      const tab = screen.getByRole('tab', { name: option });
      // A disabled control that still answered clicks would let the author set a mode
      // for a session that does not exist yet.
      fireEvent.click(tab);
      fireEvent.keyDown(tab, { key: 'ArrowRight' });
      expect(attr(tab, 'aria-disabled')).toBe('true');
      // Disabled tabs must not sit in the tab order — the author would otherwise stop
      // on a control that answers nothing.
      expect(attr(tab, 'tabindex')).toBe('-1');
    }
    expect(onChange).not.toHaveBeenCalled();
  });

  it('routes around one unavailable option instead of landing on it', () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        ariaLabel="任务类型"
        options={OPTIONS}
        value="ask"
        onChange={onChange}
        disabledOptions={['auto']}
      />,
    );

    const blocked = screen.getByRole('tab', { name: 'auto' });
    fireEvent.click(blocked);
    fireEvent.keyDown(screen.getByRole('tab', { name: 'ask' }), { key: 'ArrowRight' });
    // The arrow key has to pass over the unavailable option, not stop the author on a
    // tab that answers nothing.
    expect(onChange).toHaveBeenLastCalledWith('full');
    fireEvent.keyDown(screen.getByRole('tab', { name: 'ask' }), { key: 'ArrowLeft' });
    expect(onChange).toHaveBeenLastCalledWith('full');
    expect(attr(blocked, 'aria-disabled')).toBe('true');
    expect(attr(blocked, 'tabindex')).toBe('-1');
    // The rest of the set stays usable and visible: only this one option is inert.
    expect(attr(screen.getByRole('tab', { name: 'full' }), 'aria-disabled')).toBeNull();
    expect(attr(screen.getByRole('tablist'), 'aria-disabled')).toBeNull();
  });
});
