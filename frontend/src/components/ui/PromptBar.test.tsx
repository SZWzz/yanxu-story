import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { PromptBar, type PromptBarProps } from './PromptBar';

function renderBar(overrides: Partial<PromptBarProps> = {}) {
  const props: PromptBarProps = {
    value: '',
    onChange: vi.fn(),
    onSubmit: vi.fn(),
    contexts: [],
    onRemoveContext: vi.fn(),
    models: [{ id: 'm1', label: 'deepseek-chat' }],
    selectedModelId: 'm1',
    onModelChange: vi.fn(),
    ...overrides,
  };
  render(<PromptBar {...props} />);
  return props;
}

describe('PromptBar', () => {
  it('refuses to send an empty or whitespace draft', () => {
    const props = renderBar({ value: '   ' });
    const send = screen.getByRole('button', { name: '发送' });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(send);
    expect(props.onSubmit).not.toHaveBeenCalled();
  });

  it('sends the trimmed draft and keeps it, leaving clearing to the caller', () => {
    const props = renderBar({ value: '  把结尾改得更克制  ' });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));
    expect(props.onSubmit).toHaveBeenCalledWith('把结尾改得更克制');
  });

  it('sends on Enter but not while an IME composition is open', () => {
    const props = renderBar({ value: '续写' });
    const box = screen.getByLabelText('创作要求');

    // Chinese input: Enter confirms a candidate, it must not fire the turn.
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true });
    expect(props.onSubmit).not.toHaveBeenCalled();

    fireEvent.keyDown(box, { key: 'Enter' });
    expect(props.onSubmit).toHaveBeenCalledWith('续写');
  });

  it('Shift+Enter inserts a newline instead of sending', () => {
    const props = renderBar({ value: '续写' });
    fireEvent.keyDown(screen.getByLabelText('创作要求'), { key: 'Enter', shiftKey: true });
    expect(props.onSubmit).not.toHaveBeenCalled();
  });

  it('removes a context chip by id', () => {
    const props = renderBar({ contexts: [{ id: 'c1', label: '第八章' }] });
    fireEvent.click(screen.getByRole('button', { name: '移除上下文 第八章' }));
    expect(props.onRemoveContext).toHaveBeenCalledWith('c1');
  });

  it('shows a server failure as text tied to the field', () => {
    renderBar({ error: '上一轮请求失败：provider_unavailable' });
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('provider_unavailable');
    expect(screen.getByLabelText('创作要求').getAttribute('aria-invalid')).toBe('true');
  });

  it('explains why it is disabled instead of pretending to work', () => {
    renderBar({ disabled: true, disabledReason: '尚未配置模型' });
    expect(screen.getByRole('button', { name: '发送' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('尚未配置模型')).toBeTruthy();
  });

  it('marks the button busy during a turn', () => {
    renderBar({ value: '续写', submitting: true });
    const send = screen.getByRole('button', { name: '提交中' });
    expect(send.getAttribute('aria-busy')).toBe('true');
    expect(send.hasAttribute('disabled')).toBe(true);
  });

  it('offers no model choice when none is configured', () => {
    renderBar({ models: [], selectedModelId: null });
    const select = screen.getByLabelText('模型') as HTMLSelectElement;
    expect(select.disabled).toBe(true);
    expect(select.options[0].textContent).toBe('未配置模型');
  });
});
