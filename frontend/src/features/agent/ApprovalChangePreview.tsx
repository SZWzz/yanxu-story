import { Button } from '../../components/ui/Button';

const FIELD_LABELS: Record<string, string> = {
  content: '正文', summary: '简介', title: '标题', name: '名称', aliases: '别名',
  status: '状态', metadata: '补充资料', relation_type: '关系类型', description: '说明',
};
const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
function valueText(value: unknown): string {
  if (value === null) return '（空）';
  if (typeof value === 'string') return value || '（空）';
  return JSON.stringify(value) ?? '（空）';
}
function Excerpt({ text }: { text: string }) {
  return <p className="whitespace-pre-wrap break-words text-ui text-ink-2">{text.slice(0, 2000)}{text.length > 2000 ? <span className="block pt-2 text-meta text-ink-3">此处为节选，请展开完整预览核对。</span> : null}</p>;
}

/** Displays only server-supplied facts. Missing baselines never become invented diffs. */
export function ApprovalChangePreview({ preview, target, onOpenTarget }: {
  preview: unknown;
  target: string | null;
  onOpenTarget?: () => void;
}) {
  const data = record(preview);
  const rawSummary = typeof preview === 'string' ? (preview.trim().length <= 240 ? preview.trim() : '预览内容较长，请展开完整预览核对。') : typeof data.summary === 'string' ? data.summary.trim() : '';
  const summary = rawSummary.replace(/^将replace写入 /, '将替换文件：').replace(/^将append写入 /, '将追加到文件：');
  const before = record(data.before);
  const after = record(data.after);
  const requested = Array.isArray(data.changed_fields) ? data.changed_fields.filter((field): field is string => typeof field === 'string') : Object.keys(after);
  const fields = [...new Set(requested)].filter(field => Object.hasOwn(after, field) && (!Object.hasOwn(before, field) || JSON.stringify(before[field]) !== JSON.stringify(after[field])));
  const diff = typeof data.diff === 'string' ? data.diff : '';
  const diffLines = diff.slice(0, 12000).split('\n').slice(0, 300);
  const diffExcerpt = diff.length > 12000 || diff.split('\n').length > 300;
  if (!summary && !target && !fields.length && !diff) return null;
  return (
    <section aria-label="变更摘要" className="flex min-w-0 flex-col gap-2">
      {summary ? <p className="whitespace-pre-wrap break-words text-body text-ink">{summary.slice(0, 240)}{summary.length > 240 ? '…（展开完整预览查看）' : ''}</p> : null}
      {target ? <div className="flex min-w-0 flex-wrap items-center gap-2 text-ui"><span className="min-w-0 break-all text-ink-2">目标：{target}</span>{onOpenTarget ? <Button size="xs" variant="quiet" onClick={onOpenTarget}>查看当前文稿</Button> : null}</div> : null}
      {fields.length ? <details className="rounded-control bg-field p-3">
        <summary className="cursor-pointer text-ui font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">查看修改对比（{fields.length} 项）</summary>
        <ol className="mt-3 flex flex-col gap-3" aria-label="逐项修改对比">
          {fields.slice(0, 30).map(field => <li key={field}>
            <h4 className="mb-2 text-ui font-medium text-ink">{FIELD_LABELS[field] ?? field}</h4>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="min-w-0"><p className="mb-1 text-meta text-ink-3">修改前</p><Excerpt text={Object.hasOwn(before, field) ? valueText(before[field]) : '未提供修改前内容'} /></div>
              <div className="min-w-0"><p className="mb-1 text-meta text-ink-3">修改后</p><Excerpt text={valueText(after[field])} /></div>
            </div>
          </li>)}
        </ol>
        {fields.length > 30 ? <p className="mt-2 text-ui text-ink-2">其余修改请展开完整预览核对。</p> : null}
      </details> : null}
      {diff ? <details className="rounded-control bg-field p-3">
        <summary className="cursor-pointer text-ui font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">查看正文差异</summary>
        <p className="mt-2 text-meta text-ink-3">服务端提供的差异预览，＋为新增，−为移除。</p>
        <ol aria-label="正文差异预览" className="mt-2 max-h-72 overflow-auto text-ui">
          {diffLines.map((line, index) => {
            const added = line.startsWith('+') && !line.startsWith('+++');
            const removed = line.startsWith('-') && !line.startsWith('---');
            return <li key={index} className={`whitespace-pre-wrap break-words px-2 py-1 ${added ? 'bg-green-tint text-ink' : removed ? 'bg-red-tint text-ink' : 'text-ink-2'}`}><span className="sr-only">{added ? '新增：' : removed ? '移除：' : ''}</span>{line || ' '}</li>;
          })}
        </ol>
        {diffExcerpt ? <p className="mt-2 text-ui text-ink-2">此处为节选，请展开完整预览核对。</p> : null}
      </details> : null}
    </section>
  );
}
