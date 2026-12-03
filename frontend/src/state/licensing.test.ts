import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchLicense } from '../services/license';
import { useCapability, useLicensingStore } from './licensing';

vi.mock('../services/license', () => ({ fetchLicense: vi.fn() }));

const ACTIVE = {
  state: 'active' as const,
  plan: 'buyout',
  license_id: 'yxb_1',
  holder: '作者甲',
  features: ['agent.plans'],
  verified: true,
  reason: '',
};

beforeEach(() => {
  vi.mocked(fetchLicense).mockReset();
  useLicensingStore.setState({ enforced: false, loaded: false, status: null, error: '' });
});

describe('licensing store', () => {
  it('never asks the server while enforcement is off', async () => {
    await act(async () => {
      await useLicensingStore.getState().hydrate(false);
    });

    expect(fetchLicense).not.toHaveBeenCalled();
    expect(useLicensingStore.getState().enforced).toBe(false);
    expect(useLicensingStore.getState().loaded).toBe(true);
  });

  it('reads the license once enforcement is on', async () => {
    vi.mocked(fetchLicense).mockResolvedValue(ACTIVE);

    await act(async () => {
      await useLicensingStore.getState().hydrate(true);
    });

    expect(fetchLicense).toHaveBeenCalledTimes(1);
    expect(useLicensingStore.getState().status?.state).toBe('active');
  });

  it('keeps a read failure separate from "no license"', async () => {
    vi.mocked(fetchLicense).mockRejectedValue(new Error('http 500'));

    await act(async () => {
      await useLicensingStore.getState().hydrate(true);
    });

    const state = useLicensingStore.getState();
    expect(state.status).toBeNull();
    expect(state.error).toBe('http 500');
  });
});

describe('useCapability', () => {
  it('allows everything while the gate is off', () => {
    const { result } = renderHook(() => useCapability('agent.plans'));
    expect(result.current).toBe(true);
  });

  it('follows the active license feature list when the gate is on', () => {
    useLicensingStore.setState({ enforced: true, loaded: true, status: ACTIVE, error: '' });
    const plans = renderHook(() => useCapability('agent.plans'));
    const mcp = renderHook(() => useCapability('tools.mcp'));
    expect(plans.result.current).toBe(true);
    expect(mcp.result.current).toBe(false);
  });

  it('treats an unreadable license as unlicensed but reports the error separately', () => {
    useLicensingStore.setState({ enforced: true, loaded: true, status: null, error: 'http 500' });
    const { result } = renderHook(() => useCapability('agent.plans'));
    // 与后端一致：校验不过就挡；界面另有一条"读取失败"提示，不冒充"没有授权"。
    expect(result.current).toBe(false);
    expect(useLicensingStore.getState().error).toBe('http 500');
  });
});
