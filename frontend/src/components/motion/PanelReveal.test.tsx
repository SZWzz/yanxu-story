import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { PanelReveal } from './PanelReveal';

describe('PanelReveal', () => {
  it('is open and visible when open', () => {
    const { container } = render(
      <PanelReveal open>
        <p>正文</p>
      </PanelReveal>,
    );
    const node = container.querySelector('[data-panel-reveal]');
    expect(node?.getAttribute('data-open')).toBe('true');
    expect(node?.getAttribute('aria-hidden')).toBeNull();
  });

  it('hides but keeps children mounted when closed', () => {
    render(
      <PanelReveal open={false}>
        <input aria-label="草稿" defaultValue="未保存的正文" />
      </PanelReveal>,
    );
    const input = screen.getByLabelText('草稿') as HTMLInputElement;
    // Collapsing the panel must not discard the draft (main plan §3.2).
    expect(input.value).toBe('未保存的正文');
    const root = input.closest('[data-panel-reveal]');
    expect(root?.getAttribute('data-open')).toBe('false');
    expect(root?.getAttribute('aria-hidden')).toBe('true');
  });

  it('is inert while closed so hidden controls are not reachable', () => {
    render(
      <PanelReveal open={false}>
        <button type="button">保存</button>
      </PanelReveal>,
    );
    const root = screen.getByText('保存').closest('[data-panel-reveal]');
    expect(root?.hasAttribute('inert')).toBe(true);
  });

  it('uses the CSS transition rather than a scroll trigger or animation library', () => {
    const { container } = render(
      <PanelReveal open>
        <p>正文</p>
      </PanelReveal>,
    );
    expect(container.querySelector('.panel-reveal')).toBeTruthy();
  });
});
