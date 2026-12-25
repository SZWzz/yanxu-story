import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentSoulEditor } from './AgentSoulEditor';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('AgentSoulEditor guards and accessibility', () => {
  it('preserves unsaved edits when parent re-renders with a new initialSections object', () => {
    const { rerender } = render(
      <AgentSoulEditor
        initialMarkdown="## 职责目标\n原始职责"
        initialSections={{ mission: '原始职责', constraints: '', tone: '', output_format: '', examples: '', extra: '' }}
        onSave={vi.fn()}
      />,
    );

    const mission = screen.getByLabelText('职责目标') as HTMLTextAreaElement;
    fireEvent.change(mission, { target: { value: '未保存的新职责' } });

    rerender(
      <AgentSoulEditor
        initialMarkdown="## 职责目标\n原始职责"
        initialSections={{ mission: '原始职责', constraints: '', tone: '', output_format: '', examples: '', extra: '' }}
        onSave={vi.fn()}
      />,
    );

    expect(mission.value).toBe('未保存的新职责');
  });

  it('shows an error alert when importing a markdown file fails', async () => {
    const { container } = render(
      <AgentSoulEditor initialMarkdown="" onSave={vi.fn()} />,
    );
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const badFile = {
      name: 'bad.md',
      text: vi.fn().mockRejectedValue(new Error('permission denied')),
    } as unknown as File;

    Object.defineProperty(input, 'files', { value: [badFile], configurable: true });
    fireEvent.change(input);

    await waitFor(() => {
      expect(screen.getByRole('alert').textContent).toContain('permission denied');
    });
  });

  it('supports arrow-key tab switching with tabpanel linkage', () => {
    render(<AgentSoulEditor initialMarkdown="## 职责目标\n测试" onSave={vi.fn()} />);

    const tablist = screen.getByRole('tablist', { name: 'SOUL.md 编辑模式' });
    const formTab = screen.getByRole('tab', { name: '结构化表单' });
    const mdTab = screen.getByRole('tab', { name: 'Markdown 源码' });

    const formPanelId = formTab.getAttribute('aria-controls');
    expect(formPanelId).toBeTruthy();
    expect(screen.getByRole('tabpanel').id).toBe(formPanelId);

    fireEvent.keyDown(tablist, { key: 'ArrowRight' });
    expect(mdTab.getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tabpanel').id).toBe(mdTab.getAttribute('aria-controls'));
  });
});
