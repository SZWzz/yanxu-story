import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ProjectTextField } from './ProjectTextField';

describe('ProjectTextField', () => {
  it('associates its label and description and reports controlled string changes', () => {
    const onChange = vi.fn();
    render(
      <ProjectTextField
        label="项目名字"
        name="name"
        value=""
        description="作者在轨道顶部看到的就是它。"
        onChange={onChange}
      />,
    );

    const input = screen.getByRole('textbox', { name: '项目名字' }) as HTMLInputElement;
    expect(input.value).toBe('');
    const descriptionId = input.getAttribute('aria-describedby');
    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId!)?.textContent).toContain('作者在轨道顶部看到的就是它。');

    fireEvent.change(input, { target: { value: '新名字' } });
    expect(onChange).toHaveBeenCalledWith('新名字');
  });

  it('announces validation errors and preserves disabled state', () => {
    render(
      <ProjectTextField
        label="项目名字"
        value="非法名字"
        error="名字暂时不能保存。"
        disabled
        onChange={vi.fn()}
      />,
    );

    const input = screen.getByRole('textbox', { name: '项目名字' }) as HTMLInputElement;
    expect(input.disabled).toBe(true);
    expect(input.getAttribute('aria-invalid')).toBe('true');
    const describedBy = input.getAttribute('aria-describedby')?.split(/\s+/) ?? [];
    expect(describedBy.some((id) => document.getElementById(id)?.textContent?.includes('名字暂时不能保存。'))).toBe(true);
  });

  it('supports an uncontrolled initial value for blur-saved settings', () => {
    const onBlur = vi.fn();
    render(
      <ProjectTextField
        label="服务地址"
        defaultValue="https://old.example"
        onBlur={onBlur}
      />,
    );

    const input = screen.getByRole('textbox', { name: '服务地址' }) as HTMLInputElement;
    expect(input.value).toBe('https://old.example');
    fireEvent.change(input, { target: { value: 'https://new.example' } });
    fireEvent.blur(input);
    expect(onBlur.mock.calls[0]?.[0]?.target?.value).toBe('https://new.example');
  });

  it('keeps a field status and trailing action beside its input', () => {
    render(
      <ProjectTextField
        label="上下文窗口"
        value="32768"
        onChange={vi.fn()}
        beforeInput={<span data-testid="field-status">模型默认</span>}
        inputTrailing={<button type="button">恢复模型默认</button>}
        description="修改后保存为手动覆盖。"
      />,
    );

    const input = screen.getByRole('textbox', { name: '上下文窗口' });
    const inputRow = input.parentElement;
    expect(inputRow?.querySelector('[data-testid="field-status"]')).toBeNull();
    expect(inputRow?.querySelector('button')?.textContent).toBe('恢复模型默认');
    expect(screen.getByTestId('field-status').textContent).toBe('模型默认');
  });
});
