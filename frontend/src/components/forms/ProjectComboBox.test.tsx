import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ProjectComboBox } from './ProjectComboBox';

describe('ProjectComboBox', () => {
  it('keeps custom text while offering stable catalog IDs and associated help', () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <ProjectComboBox
        label="模型"
        value="vendor/manual-model"
        options={[{ id: 'provider/model-a', label: 'provider/model-a' }]}
        onChange={onChange}
        description="可选择目录项，也可填写服务端支持的模型名。"
      />,
    );

    const field = screen.getByRole('combobox', { name: '模型' }) as HTMLInputElement;
    expect(field.value).toBe('vendor/manual-model');
    const descriptionId = field.getAttribute('aria-describedby');
    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId ?? '')?.textContent)
      .toContain('可选择目录项，也可填写服务端支持的模型名。');

    fireEvent.change(field, { target: { value: 'vendor/new-model' } });
    expect(onChange).toHaveBeenCalledWith('vendor/new-model');

    rerender(
      <ProjectComboBox
        label="模型"
        value="provider/model-a"
        options={[{ id: 'provider/model-a', label: 'provider/model-a' }]}
        onChange={onChange}
      />,
    );
    expect((screen.getByRole('combobox', { name: '模型' }) as HTMLInputElement).value)
      .toBe('provider/model-a');
  });
});
