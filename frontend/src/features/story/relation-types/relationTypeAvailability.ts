import type { StoryRelationTypeOption } from '../../../services/story';

function matchesKinds(allowed: readonly string[] | undefined, kind: string | undefined): boolean {
  return !kind || !allowed?.length || allowed.includes(kind);
}

function symmetricPairMatches(
  type: StoryRelationTypeOption,
  sourceKind: string | undefined,
  targetKind: string | undefined,
): boolean {
  const sourceKinds = type.source_kinds ?? [];
  const targetKinds = type.target_kinds ?? [];
  if (sourceKind && targetKind) {
    const direct = matchesKinds(sourceKinds, sourceKind) && matchesKinds(targetKinds, targetKind);
    const reverse = matchesKinds(sourceKinds, targetKind) && matchesKinds(targetKinds, sourceKind);
    return direct || reverse;
  }
  const knownKind = sourceKind ?? targetKind;
  if (!knownKind || (!sourceKinds.length && !targetKinds.length)) return true;
  return sourceKinds.includes(knownKind) || targetKinds.includes(knownKind)
    || !sourceKinds.length || !targetKinds.length;
}

/** Types accepted for a selected pair; incomplete selections retain possible candidates. */
export function availableRelationTypes(
  types: readonly StoryRelationTypeOption[],
  sourceKind?: string,
  targetKind?: string,
): StoryRelationTypeOption[] {
  return types.filter((type) => {
    if (type.active === false) return false;
    if (type.direction === 'symmetric') return symmetricPairMatches(type, sourceKind, targetKind);
    return matchesKinds(type.source_kinds, sourceKind) && matchesKinds(type.target_kinds, targetKind);
  });
}
