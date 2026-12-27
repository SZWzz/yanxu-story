import { useEffect, useMemo, useRef, useState } from 'react';

import {
  fetchEntities,
  fetchEntity,
  type StoryEntityRow,
} from '../../services/story';

/**
 * Resolve entity names independently for story sub-faces (e.g. facts) so authors
 * who navigate straight to facts never see raw `ent_*` IDs or an empty subject list.
 */
export function useEntityNameIndex({
  projectId,
  active,
  loadedEntities,
  referencedIds,
}: {
  projectId: string;
  active: boolean;
  loadedEntities: readonly StoryEntityRow[];
  referencedIds: readonly string[];
}) {
  const [initialEntities, setInitialEntities] = useState<StoryEntityRow[]>([]);
  const [resolvedNames, setResolvedNames] = useState<Record<string, string>>({});
  const [loadingInitial, setLoadingInitial] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);

  const requestedIdsRef = useRef<Set<string>>(new Set());
  const projectRef = useRef(projectId);

  useEffect(() => {
    if (projectRef.current === projectId) return;
    projectRef.current = projectId;
    requestedIdsRef.current = new Set();
    setInitialEntities([]);
    setResolvedNames({});
    setLoadingInitial(false);
    setLoadFailed(false);
  }, [projectId]);

  const initialRequestedRef = useRef<string | null>(null);
  useEffect(() => {
    if (!active) return;
    if (loadedEntities.length > 0) {
      setLoadingInitial(false);
      return;
    }
    if (initialRequestedRef.current === projectId) return;
    initialRequestedRef.current = projectId;
    let live = true;
    setLoadingInitial(true);
    setLoadFailed(false);
    void fetchEntities(projectId, { status: 'active', limit: 50, offset: 0 })
      .then((result) => {
        if (!live || projectRef.current !== projectId) return;
        setLoadingInitial(false);
        if (result.kind === 'ok') {
          setInitialEntities(result.entities);
        } else {
          setLoadFailed(true);
        }
      })
      .catch(() => {
        if (!live || projectRef.current !== projectId) return;
        setLoadingInitial(false);
        setLoadFailed(true);
      });
    return () => {
      live = false;
    };
  }, [active, loadedEntities.length, projectId]);

  const baseNameMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const row of initialEntities) map.set(row.id, row.name);
    for (const row of loadedEntities) map.set(row.id, row.name);
    for (const [id, name] of Object.entries(resolvedNames)) map.set(id, name);
    return map;
  }, [initialEntities, loadedEntities, resolvedNames]);

  const missingIdsKey = useMemo(() => {
    if (!active) return '';
    const missing = new Set<string>();
    for (const id of referencedIds) {
      const clean = id?.trim();
      if (!clean) continue;
      if (baseNameMap.has(clean)) continue;
      if (requestedIdsRef.current.has(`${projectId}:${clean}`)) continue;
      missing.add(clean);
    }
    return [...missing].sort().join('\u0000');
  }, [active, baseNameMap, projectId, referencedIds]);

  useEffect(() => {
    if (!active || !missingIdsKey) return;
    if (typeof fetchEntity !== 'function') return;
    const ids = missingIdsKey.split('\u0000').filter(Boolean);
    for (const id of ids) requestedIdsRef.current.add(`${projectId}:${id}`);
    let live = true;
    void Promise.allSettled(ids.map((id) => fetchEntity(projectId, id))).then((results) => {
      if (!live || projectRef.current !== projectId) return;
      const patch: Record<string, string> = {};
      results.forEach((entry, index) => {
        if (entry.status !== 'fulfilled') return;
        const result = entry.value;
        if (result.kind === 'ok' && result.entity?.name) {
          patch[ids[index]] = result.entity.name;
        }
      });
      if (Object.keys(patch).length > 0) {
        setResolvedNames((current) => ({ ...current, ...patch }));
      }
    });
    return () => {
      live = false;
    };
  }, [active, missingIdsKey, projectId]);

  const entities = useMemo(
    () => (loadedEntities.length > 0 ? [...loadedEntities] : initialEntities),
    [initialEntities, loadedEntities],
  );

  return {
    nameById: baseNameMap,
    entities,
    loadingInitial,
    loadFailed,
  };
}
