import { useState } from 'react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import { fetchDeliveryAudit } from '../../services/delivery';

export function AuditReport({ projectId, issue }: {
  projectId: string;
  issue: { audit_id?: string | null; finding_id?: string | null };
}) {
  return <Report key={JSON.stringify([projectId, issue.audit_id, issue.finding_id])} projectId={projectId}
    auditId={issue.audit_id} findingId={issue.finding_id} />;
}

function Report({ projectId, auditId, findingId }: {
  projectId: string; auditId?: string | null; findingId?: string | null;
}) {
  const [report, setReport] = useState<Awaited<ReturnType<typeof fetchDeliveryAudit>> | 'loading'>();
  if (!auditId || !findingId) return null;
  const open = report && report !== 'loading' && report.kind === 'ok';
  return <>
    <Button size="xs" variant="quiet" disabled={report === 'loading'} aria-expanded={!!open} onClick={() => {
      if (open) return setReport(undefined);
      setReport('loading');
      void fetchDeliveryAudit(projectId, auditId, findingId).then(setReport).catch(() => setReport({ kind: 'failed' }));
    }}>{open ? '收起报告' : report === 'loading' ? '正在读取…' : '查看审稿报告'}</Button>
    {report && report !== 'loading' && (report.kind === 'failed'
      ? <p role="alert">无法核对这份审稿报告，请重新检查交付范围。</p>
      : <section aria-label="审稿报告" className="basis-full space-y-1 rounded-control bg-inset p-3 text-ui">
          {!report.fresh && <p className="text-orange">报告依据已变化，请重新检查。</p>}
          {report.summary && <p>{report.summary}</p>}
          {report.findings.map(row => <div key={row.id} aria-current={row.id === findingId || undefined}
            className={cn('p-1', row.id === findingId && 'bg-accent-tint text-ink')}>
            {row.id === findingId && <strong>对应问题 · </strong>}{row.message}
            {row.suggestion && <p className="text-ink-2">{row.suggestion}</p>}
          </div>)}
        </section>)}
  </>;
}
