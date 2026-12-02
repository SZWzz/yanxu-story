import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { useProjectSetup } from './useProjectSetup';
import { fetchReadiness, type ProjectReadiness } from './service';

vi.mock('./service', () => ({ fetchReadiness: vi.fn() }));
beforeEach(() => { vi.clearAllMocks(); localStorage.clear(); });
const facts = (id: string, named = false): ProjectReadiness => ({ project_id: id, scope: `hook-setup:${id}`, exists: named, is_implicit: !named, name: named ? id : '', eligible: !named, saved_chapter_path: null });

it('ignores a late old-project response and keeps the new project setup state isolated', async () => {
  let finish!: (value: ProjectReadiness) => void;
  vi.mocked(fetchReadiness).mockImplementation(id => id === 'alpha' ? new Promise(resolve => { finish = resolve; }) : Promise.resolve(facts(id, true)));
  const hook = renderHook(({ id }) => useProjectSetup(id, '/vault'), { initialProps: { id: 'alpha' } });
  hook.rerender({ id: 'beta' });
  await waitFor(() => expect(hook.result.current.facts?.project_id).toBe('beta'));
  await act(async () => { finish(facts('alpha')); });
  expect(hook.result.current.facts?.project_id).toBe('beta');
  expect(hook.result.current.visible).toBe(false);
});

it('does not auto-interrupt a workspace with configured projects but can be opened explicitly', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue(facts('default'));
  const hook = renderHook(() => useProjectSetup('default', '/vault', false));
  await waitFor(() => expect(hook.result.current.facts).not.toBeNull());
  expect(hook.result.current.visible).toBe(false);
  act(() => hook.result.current.open());
  expect(hook.result.current.visible).toBe(true);
});

it('retains dismissal after re-read and cannot mark a missing project complete', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue(facts('default'));
  const hook = renderHook(() => useProjectSetup('default', '/vault'));
  await waitFor(() => expect(hook.result.current.visible).toBe(true));
  act(() => hook.result.current.complete());
  expect(hook.result.current.progress.status).toBe('idle');
  act(() => hook.result.current.dismiss());
  act(() => hook.result.current.retry());
  await waitFor(() => expect(fetchReadiness).toHaveBeenCalledTimes(2));
  expect(hook.result.current.visible).toBe(false);
});

it('skips only the initial directory step after the desktop confirms this exact ready workspace', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue(facts('default'));
  window.yanxuDesktop = { isDesktop: true, getStatus: async () => ({ phase: 'ready', workspaceRoot: '/vault', serverOrigin: location.origin }) } as unknown as Window['yanxuDesktop'];
  try {
    const hook = renderHook(() => useProjectSetup('default', '/vault'));
    await waitFor(() => expect(hook.result.current.progress.step).toBe('project'));
    expect(hook.result.current.visible).toBe(true);
    act(() => hook.result.current.dismiss());
    act(() => hook.result.current.open());
    expect(hook.result.current.progress.step).toBe('workspace');
    hook.unmount();
  } finally { delete window.yanxuDesktop; }
});

it('does not skip directory confirmation for another root or an unready desktop', async () => {
  vi.mocked(fetchReadiness).mockResolvedValue(facts('default'));
  for (const status of [{ phase: 'ready', workspaceRoot: '/other' }, { phase: 'starting', workspaceRoot: '/vault' }]) {
    window.yanxuDesktop = { isDesktop: true, getStatus: async () => ({ ...status, serverOrigin: location.origin }) } as unknown as Window['yanxuDesktop'];
    const hook = renderHook(() => useProjectSetup('default', '/vault'));
    await waitFor(() => expect(hook.result.current.visible).toBe(true));
    expect(hook.result.current.progress.step).toBe('workspace');
    hook.unmount();
  }
  delete window.yanxuDesktop;
});

it('keeps the directory step when manually opened before readiness resolves', async () => {
  let finish!: (value: ProjectReadiness) => void;
  vi.mocked(fetchReadiness).mockReturnValue(new Promise(resolve => { finish = resolve; }));
  window.yanxuDesktop = { isDesktop: true, getStatus: async () => ({ phase: 'ready', workspaceRoot: '/vault', serverOrigin: location.origin }) } as unknown as Window['yanxuDesktop'];
  try {
    const hook = renderHook(() => useProjectSetup('default', '/vault'));
    act(() => hook.result.current.open());
    await act(async () => { finish(facts('default')); });
    expect(hook.result.current.visible).toBe(true);
    expect(hook.result.current.progress.step).toBe('workspace');
    hook.unmount();
  } finally { delete window.yanxuDesktop; }
});
