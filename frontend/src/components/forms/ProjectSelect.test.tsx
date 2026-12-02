import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ProjectSelect } from './ProjectSelect';

describe('ProjectSelect', () => {
  it('shows an unknown saved value without replacing it or writing it back', () => {
    const onChange = vi.fn();
    render(
      <ProjectSelect
        label="检索方式"
        value="future-mode"
        options={[{ id: 'lexical', label: '词面' }, { id: 'hybrid', label: '混合' }]}
        description="选择当前项目的检索方式。"
        onChange={onChange}
      />,
    );

    const trigger = screen.getByRole('button', { name: /未识别的当前值（future-mode）/ });
    expect(trigger.textContent).toContain('未识别的当前值（future-mode）');
    expect(onChange).not.toHaveBeenCalled();
    const descriptionId = trigger.getAttribute('aria-describedby');
    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId!)?.textContent).toContain('选择当前项目的检索方式。');
  });

  it('uses an explicit placeholder for an empty value and maps a choice to its stable id', async () => {
    const onChange = vi.fn();
    render(
      <ProjectSelect
        label="检索方式"
        value={null}
        placeholder="请选择"
        options={[{ id: 'lexical', label: '词面' }, { id: 'hybrid', label: '混合' }]}
        onChange={onChange}
      />,
    );

    const trigger = screen.getByRole('button', { name: /检索方式/ });
    expect(screen.getByText('请选择')).toBeTruthy();
    fireEvent.click(trigger);
    fireEvent.click(await screen.findByRole('option', { name: '混合' }));

    expect(onChange).toHaveBeenCalledWith('hybrid');
  });

  it('keeps disabled options visible but unselectable', async () => {
    const onChange = vi.fn();
    render(
      <ProjectSelect
        label="数据来源"
        value={null}
        options={[{ id: 'active', label: '当前来源' }, { id: 'retired', label: '已停用来源', disabled: true }]}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /数据来源/ }));
    const retired = await screen.findByRole('option', { name: '已停用来源' });
    expect(retired.getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(retired);

    expect(onChange).not.toHaveBeenCalled();
  });
});
