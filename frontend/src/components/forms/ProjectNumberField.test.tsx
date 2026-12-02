import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ProjectNumberField } from './ProjectNumberField';

describe('ProjectNumberField', () => {
  it('associates help and commits a clamped value only after editing ends', () => {
    const onChange = vi.fn();
    render(
      <ProjectNumberField
        ariaLabel="最大结果"
        label="单次返回条数"
        value={5}
        minValue={1}
        maxValue={10}
        description="范围 1–10。"
        onChange={onChange}
      />,
    );

    const field = screen.getByLabelText('单次返回条数');
    const descriptionId = field.getAttribute('aria-describedby');
    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId ?? '')?.textContent).toContain('范围 1–10');

    fireEvent.change(field, { target: { value: '20' } });
    expect((field as HTMLInputElement).value).toBe('20');
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.blur(field);
    expect(onChange).toHaveBeenLastCalledWith(10);

    fireEvent.change(field, { target: { value: '' } });
    fireEvent.blur(field);
    expect(onChange).toHaveBeenLastCalledWith(undefined);
  });

  it('supports an uncontrolled blur-saved value', () => {
    const onBlur = vi.fn();
    render(
      <ProjectNumberField
        ariaLabel="超时"
        label="超时（秒）"
        defaultValue={15}
        minValue={1}
        maxValue={120}
        onBlur={onBlur}
      />,
    );

    const field = screen.getByLabelText('超时（秒）') as HTMLInputElement;
    expect(field.value).toBe('15');
    fireEvent.change(field, { target: { value: '21' } });
    fireEvent.blur(field);
    expect(onBlur).toHaveBeenCalledTimes(1);
    expect(field.value).toBe('21');
  });

  it('runs blur handlers after the committed value is normalized', () => {
    const onBlur = vi.fn();
    render(
      <ProjectNumberField
        ariaLabel="最大值"
        label="范围值"
        defaultValue={5}
        minValue={1}
        maxValue={10}
        onBlur={onBlur}
      />,
    );

    const field = screen.getByLabelText('范围值') as HTMLInputElement;
    fireEvent.change(field, { target: { value: '20' } });
    expect(field.value).toBe('20');
    fireEvent.blur(field);

    expect(field.value).toBe('10');
    expect(onBlur.mock.calls[0]?.[0].target.value).toBe('10');
  });
});
