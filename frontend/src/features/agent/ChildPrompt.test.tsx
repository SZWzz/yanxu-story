import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PromptBar } from '../../components/ui/PromptBar';
import { ChildPrompt } from './ChildPrompt';
import { UserPrompt } from './timeline/UserPrompt';

function props() {
  return {
    value: '请补充证据', onChange: vi.fn(), onSubmit: vi.fn(), submitting: false,
    canSend: true, placeholder: '继续追问…', hint: '只读追问',
  };
}

describe('子代理对话与主对话共用的消息和输入区', () => {
  it('保留原始提问的换行，空白消息不产生空气泡', () => {
    const { container, rerender } = render(<UserPrompt text="" />);
    expect(container.firstChild).toBeNull();
    rerender(<UserPrompt text={'第一行\n<em>第二行</em>'} />);
    expect(container.textContent).toBe('第一行\n<em>第二行</em>');
    expect(container.querySelector('em')).toBeNull();
    expect(container.firstElementChild?.className).toContain('bg-accent-tint');
  });

  it('并排输入和发送互不影响，子代理不挂载主任务的模型和补全控件', () => {
    const child = props();
    const mainSubmit = vi.fn();
    render(<>
      <PromptBar value="主对话草稿" onChange={vi.fn()} onSubmit={mainSubmit} contexts={[]}
        onRemoveContext={vi.fn()} modelSummary={{ label: '当前模型', tone: 'ok' }} onOpenSettings={vi.fn()} />
      <ChildPrompt {...child} />
    </>);
    const box = screen.getByLabelText('追问协作助手') as HTMLTextAreaElement;
    const action = screen.getByRole('button', { name: '发送追问' });
    expect(action.textContent).toBe('发送');
    expect(action.className).toBe(screen.getByRole('button', { name: '发送' }).className);
    expect(box.className).toBe(screen.getByLabelText('创作要求').className);
    expect(box.closest('.composer-pill-ring')).not.toBeNull();
    expect(box.maxLength).toBe(4000);
    expect(box.placeholder).toBe(child.placeholder);
    expect(screen.getAllByLabelText('打开模型设置')).toHaveLength(1);
    Object.defineProperty(box, 'scrollHeight', { configurable: true, value: 110 });
    fireEvent.change(box, { target: { value: '@资料' } });
    expect(child.onChange).toHaveBeenCalledWith('@资料');
    expect(box.style.height).toBe('110px');
    expect(screen.queryByRole('listbox')).toBeNull();
    fireEvent.click(action);
    expect(child.onSubmit).toHaveBeenCalledTimes(1);
    expect(mainSubmit).not.toHaveBeenCalled();
  });

  it('中文输入法选词与换行不提交，普通回车发送', () => {
    const child = props();
    render(<ChildPrompt {...child} />);
    const box = screen.getByLabelText('追问协作助手');
    fireEvent.compositionStart(box);
    fireEvent.keyDown(box, { key: 'Enter' });
    fireEvent.compositionEnd(box);
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true });
    fireEvent.keyDown(box, { key: 'Enter', keyCode: 229 });
    fireEvent.keyDown(box, { key: 'Enter', shiftKey: true });
    expect(child.onSubmit).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(child.onSubmit).toHaveBeenCalledTimes(1);
  });

  it('运行中可编辑草稿，等待发送确认时锁定内容，失败时显示可关联的错误', () => {
    const child = props();
    const { rerender } = render(<ChildPrompt {...child} canSend={false} />);
    const box = screen.getByLabelText('追问协作助手') as HTMLTextAreaElement;
    expect(box.readOnly).toBe(false);
    for (const state of [{ canSend: false }, { submitting: true }, { value: '  ' }]) {
      rerender(<ChildPrompt {...child} {...state} />);
      expect((screen.getByRole('button', { name: '发送追问' }) as HTMLButtonElement).disabled).toBe(true);
      expect(box.readOnly).toBe(Boolean(state.submitting));
      fireEvent.keyDown(box, { key: 'Enter' });
    }
    expect(child.onSubmit).not.toHaveBeenCalled();
    rerender(<ChildPrompt {...child} value={'问'.repeat(4000)} error="网络连接中断" />);
    expect(screen.getByText('4000/4000')).toBeTruthy();
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('网络连接中断');
    expect(box.getAttribute('aria-describedby')).toContain(alert.id);
  });
});
