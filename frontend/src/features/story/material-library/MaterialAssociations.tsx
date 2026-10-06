import { Button } from '../../../components/ui/Button';

/**
 * 关联只读摘要（AM07）。
 *
 * 三件不许做的事：
 * - 不许按名字认领记录：对端名字一律用 `namesById` 从**稳定 ID** 查出来；
 * - 不许替作者编地点层级：这里没有任何“唯一上级/面包屑”的推导，上级不唯一就照实列；
 * - 不许把世界规则当成通用关联卡：规则只从世界归属那一面（`worldRules`）出现。
 */

export interface MaterialAssociationRow {
  id: string;
  counterpartId: string;
  label: string;
}

export function relationshipHeading(atPositionId: string | null | undefined): string {
  return atPositionId ? '此时的关系' : '已登记关系';
}

export function MaterialAssociations({
  relationships,
  namesById,
  worldRules,
  onOpenEntity,
  onManageRelationships,
  manageLabel = '打开关系管理器',
}: {
  /** 已经按稳定 ID 投影好的关联行（对端名字由调用方用 namesById 查）。 */
  relationships: readonly MaterialAssociationRow[];
  namesById: ReadonlyMap<string, string>;
  /** 世界这一面才给：归属规则（世界规则的专业入口）。 */
  worldRules?: { ownerWorldId: string | null; rules: ReadonlyArray<{ id: string; name: string }> };
  onOpenEntity: (entityId: string) => void;
  onManageRelationships?: () => void;
  manageLabel?: string;
}) {
  const unresolved = relationships.filter((row) => !namesById.has(row.counterpartId));
  return (
    <section aria-label="关联资料" className="space-y-1">
      {relationships.length === 0 ? (
        <p className="text-meta text-ink-3">还没有登记关联；关联按稳定 ID 维护，不按名字猜。</p>
      ) : (
        <ul className="space-y-1">
          {relationships.map((row) => (
            <li key={row.id} className="flex items-center gap-1" data-testid="material-association-row">
              <Button
                size="xs"
                variant="quiet"
                aria-label={`打开${namesById.get(row.counterpartId) ?? row.counterpartId}`}
                onClick={() => onOpenEntity(row.counterpartId)}
              >
                {namesById.get(row.counterpartId) ?? row.counterpartId}
              </Button>
              <span className="text-meta text-ink-3">{row.label}</span>
            </li>
          ))}
        </ul>
      )}
      {unresolved.length ? (
        <p role="status" className="text-meta text-ink-3">
          {`有 ${unresolved.length} 条关联的对端暂时读不到名字；点开仍是它们的稳定 ID。`}
        </p>
      ) : null}
      {worldRules ? (
        <div className="border-t border-line pt-1" data-testid="material-world-rules">
          <p className="text-meta text-ink-3">
            {worldRules.ownerWorldId
              ? '规则归属由世界侧维护；这里只读。'
              : '还没有规则挂在这个世界上。'}
          </p>
          <ul className="mt-1 space-y-1">
            {worldRules.rules.map((rule) => (
              <li key={rule.id}>
                <Button
                  size="xs"
                  variant="quiet"
                  aria-label={`打开${rule.name}`}
                  onClick={() => onOpenEntity(rule.id)}
                >
                  {rule.name}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {onManageRelationships ? (
        <Button size="xs" variant="quiet" onClick={onManageRelationships}>{manageLabel}</Button>
      ) : null}
    </section>
  );
}
