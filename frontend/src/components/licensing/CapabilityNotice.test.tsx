import { render, screen } from '@testing-library/react';
import { beforeEach, expect, it } from 'vitest';

import { useLicensingStore } from '../../state/licensing';
import { CapabilityGate, CapabilityNotice } from './CapabilityNotice';

beforeEach(() => {
  useLicensingStore.setState({ enforced: false, loaded: true, status: null, error: '' });
});

it('renders children while the gate is off', () => {
  render(<CapabilityGate feature="agent.plans"><p>计划面板</p></CapabilityGate>);
  expect(screen.getByText('计划面板')).toBeTruthy();
});

it('replaces the entry with an explanation when the capability is not licensed', () => {
  useLicensingStore.setState({ enforced: true, loaded: true, status: null, error: '' });
  render(<CapabilityGate feature="agent.plans"><p>计划面板</p></CapabilityGate>);

  expect(screen.queryByText('计划面板')).toBeNull();
  expect(screen.getByTestId('capability-locked-agent.plans')).toBeTruthy();
  expect(screen.getByText(/「执行计划」需要买断授权/)).toBeTruthy();
});

it('keeps already-existing data usable in the message', () => {
  useLicensingStore.setState({ enforced: true, loaded: true, status: null, error: '' });
  render(<CapabilityNotice feature="tools.mcp" />);
  expect(screen.getByTestId('capability-locked-tools.mcp').textContent).toContain('查看已有内容');
});
