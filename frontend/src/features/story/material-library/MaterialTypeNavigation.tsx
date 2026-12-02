import type { MaterialType } from '../../../services/storyMaterials';
import { cn } from '../../../lib/utils';

/** Reuses the server-side material filter; counts are intentionally not inferred from a loaded page. */
export function MaterialTypeNavigation({ types, value, onChange }: {
  types: readonly MaterialType[];
  value: string | null;
  onChange: (typeId: string | null) => void;
}) {
  if (!types.length) return null;
  return (
    <nav aria-label="资料类型" className="flex max-h-28 min-w-0 flex-wrap items-center gap-1 overflow-y-auto">
      {[{ id: null, label: '全部类型' }, ...types.map((type) => ({
        id: type.id, label: type.active ? type.label : `${type.label}（已停用）`,
      }))].map((type) => (
        <button
          key={type.id ?? 'all'}
          type="button"
          aria-pressed={value === type.id}
          title={type.label}
          onClick={() => onChange(type.id)}
          className={cn(
            'min-h-8 min-w-0 max-w-full rounded-control px-3 py-1 text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent motion-reduce:transition-none',
            value === type.id ? 'bg-accent-tint font-medium text-accent-ink' : 'text-ink-2 hover:bg-hover hover:text-ink',
          )}
        >
          <span className="block truncate">{type.label}</span>
        </button>
      ))}
    </nav>
  );
}
