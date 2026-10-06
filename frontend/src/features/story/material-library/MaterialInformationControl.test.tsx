import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { MATERIAL_INFORMATION_AXES, MaterialInformationControl } from './MaterialInformationControl';

describe('MaterialInformationControl', () => {
  it('三条轴各自成行，不合并成一句话', () => {
    render(
      <MaterialInformationControl cognitionCount={2} disclosureCount={1} modelReadable={false} />,
    );

    expect(MATERIAL_INFORMATION_AXES.map((axis) => axis.label)).toEqual([
      '人物知情', '读者揭示', '模型范围',
    ]);
    expect(screen.getByTestId('material-axis-cognition').textContent).toContain('已登记 2 条');
    expect(screen.getByTestId('material-axis-disclosure').textContent).toContain('已登记 1 条');
    expect(screen.getByTestId('material-axis-model_scope').textContent).toContain('仅作者查阅');
  });

  it('没登记就说没登记，不说“已知”“公开”', () => {
    render(<MaterialInformationControl cognitionCount={0} disclosureCount={0} modelReadable={false} />);

    expect(screen.getAllByText('还没有登记')).toHaveLength(2);
    expect(screen.queryByText(/已公开|已知|人人可见/)).toBeNull();
    expect(screen.getByTestId('material-axis-cognition').textContent).toContain('未登记不等于他知道');
  });

  it('这一面还没读就说“未读取”，不说“还没有登记”', () => {
    render(<MaterialInformationControl cognitionCount={null} disclosureCount={null} modelReadable={null} />);

    expect(screen.getAllByText('未读取')).toHaveLength(3);
    expect(screen.queryByText('还没有登记')).toBeNull();
  });

  it('模型可读时才说模型可读', () => {
    render(<MaterialInformationControl cognitionCount={0} disclosureCount={0} modelReadable />);

    expect(screen.getByTestId('material-axis-model_scope').textContent).toContain('模型可读');
  });

  it('每条轴各自给入口，互不代替', () => {
    const onOpenCognitions = vi.fn();
    const onOpenDisclosures = vi.fn();
    const onOpenScope = vi.fn();
    render(
      <MaterialInformationControl
        cognitionCount={1}
        disclosureCount={1}
        modelReadable={false}
        onOpenCognitions={onOpenCognitions}
        onOpenDisclosures={onOpenDisclosures}
        onOpenScope={onOpenScope}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '维护人物知情' }));
    fireEvent.click(screen.getByRole('button', { name: '维护读者揭示' }));
    fireEvent.click(screen.getByRole('button', { name: '维护模型范围' }));

    expect(onOpenCognitions).toHaveBeenCalledTimes(1);
    expect(onOpenDisclosures).toHaveBeenCalledTimes(1);
    expect(onOpenScope).toHaveBeenCalledTimes(1);
  });
});
