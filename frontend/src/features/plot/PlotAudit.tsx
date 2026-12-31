import { CheckCircle, Clock, PageSearch, WarningCircle, Xmark } from 'iconoir-react';
import { useId, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import type { PlotBuffer } from './buffer';
import { fieldLabels } from './projection';
import { auditFields, type PlotAuditIssue, type PlotNode } from './types';
import type { usePlotAudit } from './usePlotAudit';

const roles = { logic: '情节', continuity: '人物与设定', pacing: '阅读感受' };

type Review = ReturnType<typeof usePlotAudit>;

function EditPreview({ item, node, shared, disabled, accept }: {
  item: PlotAuditIssue; node: PlotNode; shared: boolean; disabled: boolean; accept: (item: PlotAuditIssue) => void;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const changed = auditFields.filter(key => item.patch?.[key] !== undefined && item.patch[key] !== node[key]);
  if (!changed.length) return null;
  return <>
    <div className="flex items-center justify-between">
      <Button size="xs" variant="quiet" className="text-accent-ink" aria-expanded={open} aria-controls={id}
        onClick={() => setOpen(!open)}>{open ? '收起改动' : node.locked ? '查看改动（已锁定）' : '查看改动'}</Button>
    </div>
    {open && <div id={id} className="grid gap-2 text-ui leading-relaxed">
      {changed.map(key => <div key={key} className="grid gap-1 rounded-control bg-inset p-2">
        <strong className="text-meta">{key === 'knowledge_delta' ? '这一场透露的信息' : fieldLabels[key]}</strong>
        <p className="text-ink-2"><span className="mr-2 text-meta">原来</span>{node[key] || '空白'}</p>
        <p><span className="mr-2 text-meta text-accent-ink">改成</span>{item.patch?.[key]}</p>
      </div>)}
      {shared && <p className="text-orange">其他路线里的这场戏也会一起修改。</p>}
      {node.locked ? <p className="text-ink-2">此场景已锁定</p>
        : <Button size="xs" className="justify-self-end" disabled={disabled} onClick={() => accept(item)}>采纳建议</Button>}
    </div>}
  </>;
}

function label({ active, partial, status, report, issues, submitting, error }: Review) {
  if (submitting) return '正在提交…';
  if (error) return '核对审查';
  if (active) return report?.total ? '审查中 ' + report.completed + '/' + report.total : '审查中';
  if (status === 'timed_out' && report?.total) return '审查超时 ' + report.completed + '/' + report.total;
  if (partial && report) return '部分审查 ' + report.completed + '/' + report.total;
  if (status === 'completed' && !report) return '读取审查…';
  return {
    idle: '审查剧情', queued: '等待审查', running: '审查中', stale: '审查已过期',
    completed: issues.length ? issues.length + ' 条建议' : '审查完成',
    canceled: '审查已取消', failed: '审查失败', invalid_output: '审查输出无效',
    unavailable: '审查不可用', timed_out: '审查超时', outcome_unknown: '审查结果待核对',
  }[status];
}

export function PlotAuditControl({ audit, buffer, focus, setFocus, locate, scenes }: {
  audit: Review; buffer: PlotBuffer; focus: string | null; setFocus: (node: string | null) => void;
  locate: (id: string) => void; scenes: PlotNode[];
}) {
  const panel = useId();
  if (!audit.enabled) return null;
  const { report, status, issues, active, error, disabled, submit } = audit;
  const idle = status === 'idle' && !error;
  const open = focus !== null && !idle;
  const clean = status === 'completed' && report && !issues.length && !error;
  const Icon = active ? Clock : idle ? PageSearch : clean ? CheckCircle : WarningCircle;
  const title = label(audit);
  const listed = focus ? issues.filter(item => item.node_id === focus) : issues;
  const graph = buffer.snapshot().graph;

  function accept(issue: PlotAuditIssue) {
    const state = buffer.snapshot();
    if (audit.readOnly || disabled || state.dirty || state.busy || state.recovery || state.pending || status !== 'completed'
      || state.graph.revision !== report?.revision || !issue.patch || !scenes.some(n => n.id === issue.node_id && !n.locked)) return;
    const nodes = state.content.nodes.map(n => n.id !== issue.node_id || n.locked
      ? n : { ...n, ...issue.patch, modified_by: 'author' as const });
    buffer.edit({ ...state.content, nodes });
    setFocus(null);
  }

  return <>
    <Button variant="quiet" size="xs" aria-live="polite" title={idle ? '请协作助手审查当前版本' : title}
      className={cn('shrink-0 px-1.5', active ? 'text-accent-ink' : clean ? 'text-green' : !idle && 'text-orange')}
      aria-controls={open ? panel : undefined} aria-expanded={idle ? undefined : open}
      disabled={audit.submitting || (idle && disabled)} onClick={() => idle ? void submit() : setFocus(open ? null : '')}>
      <Icon aria-hidden className="size-4" />{title}
    </Button>
    {open && <section id={panel} aria-label="剧情审查"
      className="absolute inset-x-0 top-full z-30 mt-2 ml-auto grid max-h-[48dvh] w-full max-w-sm gap-2 overflow-auto overscroll-contain rounded-card bg-surface px-3 pb-3 text-meta shadow-raised [overflow-wrap:anywhere]">
      <div className="sticky top-0 z-10 flex items-center gap-2 bg-surface pt-3 pb-1">
        <strong className="mr-auto">剧情审查 · V{graph.revision}{report && report.round > 0 ? ' · 复审 ' + report.round : ''}</strong>
        {focus && <Button size="xs" variant="quiet" onClick={() => setFocus('')}>查看全部</Button>}
        <Button size="xs" variant="quiet" aria-label="收起审查" onClick={() => setFocus(null)}><Xmark aria-hidden className="size-4" /></Button>
      </div>
      {error && <p role="alert" className="text-orange">{error}</p>}
      {status === 'timed_out' && !!report?.timed_out_roles?.length && <p className="text-orange">
        超时角色：{report.timed_out_roles.map(role => roles[role]).join('、')}
      </p>}
      {report?.message && <p className="text-ink-2">{report.message}</p>}
      {audit.readOnly && <p className="text-ink-2">{graph.status === 'applied'
        ? '按写入前的剧情图和原稿审查，不会修改当前正文。' : '本次仅审查剧情图，不会修改已生成的草稿。'}</p>}
      {audit.retry && !error && <p className="text-ink-2">补审只用已有材料，每位未完成的审查员最多调用一次模型。</p>}
      {active && !audit.readOnly && <p className="text-ink-2">可继续改图，等审查结束或取消后再确认走向。</p>}
      {clean && !report.message && <p className="text-ink-2">本次没有新的建议。</p>}
      <div className="flex justify-end gap-1">
        {error || status === 'outcome_unknown'
          ? <Button size="xs" variant="quiet" onClick={audit.refresh}>重新核对</Button>
          : audit.canSubmit && <Button size="xs" variant={audit.retry ? 'accent' : 'quiet'}
            disabled={disabled} onClick={() => void submit()}>
            {active ? '取消审查' : status === 'timed_out' ? '重试超时审查' : audit.retry ? '重试补审' : '重新审查'}
          </Button>}
      </div>
      {listed.map((item, i) => {
        const index = scenes.findIndex(n => n.id === item.node_id);
        const node = scenes[index];
        return <article key={JSON.stringify([report?.id, focus, item.node_id, i])}
          className="grid gap-2 border-t border-line py-2 text-ui leading-relaxed">
          <div className="flex items-center justify-between gap-2 text-meta">
            {node && <Button size="xs" variant="quiet" className="min-w-0 text-accent-ink" onClick={() => locate(node.id)}>
              <span className="truncate">第 {index + 1} 场 · {node.title || '未命名'}</span></Button>}
            <span className={cn('shrink-0', item.severity === 'high' ? 'text-orange' : 'text-ink-2')}>
              {item.severity === 'high' && '重要 · '}{roles[item.role]}</span>
          </div>
          <p className="font-medium text-ink">{item.message}</p>
          <p className="text-ink-2"><span className="mr-2 text-meta font-medium text-accent-ink">可以试试</span>{item.suggestion}</p>
          {!audit.readOnly && status === 'completed' && node && item.patch && <EditPreview item={item} node={node}
            shared={graph.routes.filter(route => route.node_ids.includes(node.id)).length > 1}
            disabled={disabled} accept={accept} />}
        </article>;
      })}
    </section>}
  </>;
}
