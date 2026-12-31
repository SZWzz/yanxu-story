import type { DiffResult } from '../../domain/diff';
import { cn } from '../../lib/utils';

export function DraftDiffLines({ diff }: { diff: DiffResult }) {
  return (
    <ul className="max-h-[50dvh] overflow-y-auto rounded-control bg-inset px-3 py-2 text-ui leading-relaxed">
      {diff.rows.map(({ kind, text, count }, index) => (
        <li key={index} className={cn(
          'whitespace-pre-wrap [overflow-wrap:anywhere]',
          kind === 'add' && 'text-green',
          kind === 'del' && 'text-red',
          kind === 'same' && 'text-ink-3',
        )}>
          {kind === 'same' && count && count > 1
            ? `… ${count} 行未改动`
            : (kind === 'add' ? '+ ' : kind === 'del' ? '− ' : '') + (text || '\u00a0')}
        </li>
      ))}
    </ul>
  );
}
