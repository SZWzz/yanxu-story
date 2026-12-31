import { useEffect } from 'react';

import type { ModelSettings } from '../../services/settings';
import type { SettingsStatus } from '../../state/settings';
import { prefetchModelCatalog } from './modelCatalogCache';

/**
 * Warm the model picker after the saved connection is known.
 *
 * The first open used to wait for a provider `/models` round trip (and the lazy
 * picker chunk). Prefetching in the background makes that first open instant;
 * the picker shares the same in-flight request, so clicking early never starts
 * a duplicate provider call.
 */
export function useModelCatalogPrefetch(
  projectId: string,
  status: SettingsStatus,
  settings: ModelSettings | null,
): void {
  const { provider, baseUrl, model, status: connectionStatus } = settings ?? {};
  const available = status === 'ready' && connectionStatus !== 'offline' && Boolean(model?.trim());

  useEffect(() => {
    if (!available || provider === undefined || baseUrl === undefined) return;
    prefetchModelCatalog(projectId, provider, baseUrl);
  }, [available, projectId, provider, baseUrl, model, connectionStatus]);

  useEffect(() => {
    if (!available) return;
    const timer = window.setTimeout(() => {
      void import('./ModelPickerDialog');
    }, 0);
    return () => window.clearTimeout(timer);
  }, [available]);
}
