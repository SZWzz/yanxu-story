/** Display progress only; never an authority for project creation or model access. */
export type SetupStep = 'workspace' | 'project' | 'model';
export interface SetupProgress {
  status: 'idle' | 'active' | 'dismissed' | 'completed';
  step: SetupStep;
}
export const DEFAULT_SETUP: SetupProgress = { status: 'idle', step: 'workspace' };
const fallback = new Map<string, SetupProgress>();
const storageKey = (scope: string) => `yanxu:project-setup:v1:${scope}`;

export function readSetup(scope: string): SetupProgress {
  try {
    const raw = localStorage.getItem(storageKey(scope));
    if (!raw) return fallback.get(scope) ?? DEFAULT_SETUP;
    const value = JSON.parse(raw) as SetupProgress;
    if (!['idle', 'active', 'dismissed', 'completed'].includes(value.status) || !['workspace', 'project', 'model'].includes(value.step)) return DEFAULT_SETUP;
    return { status: value.status, step: value.step };
  } catch { return fallback.get(scope) ?? DEFAULT_SETUP; }
}

export function writeSetup(scope: string, value: SetupProgress): void {
  const progress = { status: value.status, step: value.step };
  if (fallback.size >= 100 && !fallback.has(scope)) fallback.delete(fallback.keys().next().value!);
  try { localStorage.setItem(storageKey(scope), JSON.stringify(progress)); fallback.delete(scope); }
  catch { fallback.set(scope, progress); }
}

export function shouldOpenSetup(facts: { exists: boolean; is_implicit: boolean } | null, value: SetupProgress): boolean {
  if (!facts) return false;
  if (value.status === 'active') return true;
  return value.status === 'idle' && (!facts.exists || facts.is_implicit);
}
