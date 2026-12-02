import { beforeEach, expect, it, vi } from 'vitest';
import { DEFAULT_SETUP, readSetup, writeSetup, shouldOpenSetup } from './projectSetup';

beforeEach(() => localStorage.clear());

it('opens only for a known missing or unnamed project, not merely missing AI', () => {
  expect(shouldOpenSetup({ exists: false, is_implicit: true }, DEFAULT_SETUP)).toBe(true);
  expect(shouldOpenSetup({ exists: true, is_implicit: true }, DEFAULT_SETUP)).toBe(true);
  expect(shouldOpenSetup({ exists: true, is_implicit: false }, DEFAULT_SETUP)).toBe(false);
  expect(shouldOpenSetup(null, DEFAULT_SETUP)).toBe(false);
});

it('keeps dismissal and interrupted optional setup separate, scoped by project lifetime', () => {
  writeSetup('vault-a:instance-a', { status: 'dismissed', step: 'project' });
  expect(readSetup('vault-a:instance-a').status).toBe('dismissed');
  expect(readSetup('vault-b:instance-a')).toEqual(DEFAULT_SETUP);
  expect(readSetup('vault-a:instance-b')).toEqual(DEFAULT_SETUP);
  expect(shouldOpenSetup({ exists: false, is_implicit: true }, readSetup('vault-a:instance-a'))).toBe(false);
  expect(shouldOpenSetup({ exists: true, is_implicit: false }, { status: 'active', step: 'model' })).toBe(true);
});

it('does not inherit the removed homepage guide or keep form text in progress', () => {
  localStorage.setItem('yanxu:onboarding:v1:test', JSON.stringify({ status: 'completed', path: 'write' }));
  expect(readSetup('test')).toEqual(DEFAULT_SETUP);
  writeSetup('test', { status: 'active', step: 'model' });
  expect(JSON.parse(localStorage.getItem('yanxu:project-setup:v1:test')!)).toEqual({ status: 'active', step: 'model' });
});

it('survives corrupt or blocked storage', () => {
  localStorage.setItem('yanxu:project-setup:v1:bad', '{');
  expect(readSetup('bad')).toEqual(DEFAULT_SETUP);
  const fail = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked'); });
  writeSetup('blocked-modal', { status: 'dismissed', step: 'workspace' });
  expect(readSetup('blocked-modal').status).toBe('dismissed');
  fail.mockRestore();
});
