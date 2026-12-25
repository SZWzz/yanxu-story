import { render, screen } from '@testing-library/react';
import { beforeEach, expect, it } from 'vitest';

import { useLicensingStore } from '../../state/licensing';
import { LicensePanel } from './LicensePanel';

const ACTIVE = {
  state: 'active' as const,
  plan: 'buyout',
  license_id: 'yxb_1',
  holder: '作者甲',
  features: ['agent.plans', 'tools.mcp'],
  verified: true,
  reason: '',
};

beforeEach(() => {
  useLicensingStore.setState({ enforced: false, loaded: true, status: null, error: '' });
});

it('hides the license section when enforcement is off', () => {
  const { container } = render(<LicensePanel />);

  expect(container.firstChild).toBeNull();
});

it('shows the holder and the unlocked capabilities when a buyout license is active', () => {
  useLicensingStore.setState({ enforced: true, loaded: true, status: ACTIVE, error: '' });
  render(<LicensePanel />);

  expect(screen.getByTestId('license-state').textContent).toBe('已授权（买断）');
  expect(screen.getByTestId('license-holder').textContent).toBe('作者甲');
  const features = screen.getByTestId('license-features').textContent ?? '';
  expect(features).toContain('执行计划');
  expect(features).toContain('外部工具（MCP）');
});

it('describes an invalid file with its reason and never claims it expired', () => {
  useLicensingStore.setState({
    enforced: true,
    loaded: true,
    status: { ...ACTIVE, state: 'invalid', verified: false, features: [], holder: '', reason: 'signature' },
    error: '',
  });
  render(<LicensePanel />);

  expect(screen.getByTestId('license-state').textContent).toBe('授权文件无法验证');
  expect(screen.getByTestId('license-reason').textContent).toContain('签名校验不通过');
  expect(screen.queryByText(/过期/)).toBeNull();
});

it('reports a read failure as a failure, not as a missing license', () => {
  useLicensingStore.setState({ enforced: true, loaded: true, status: null, error: 'http 500' });
  render(<LicensePanel />);

  expect(screen.getByTestId('license-state').textContent).toBe('授权状态读取失败');
  expect(screen.getByTestId('license-error').textContent).toContain('不等于没有授权');
});
