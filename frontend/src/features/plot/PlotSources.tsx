import { useEffect, useState } from 'react';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { fetchBlueprintCurrent, fetchBlueprintDraft, fetchBlueprintDrafts } from '../blueprint/services';
import type { BlueprintCurrent, BlueprintDraftSummary } from '../blueprint/types';
import type { PlotBuffer } from './buffer';
import { fromBlueprint } from './projection';
import { ReturnToChapter } from './ReturnToChapter';
import type { BlueprintSelection, CreatePlot } from './services';
import type { PlotContent, PlotGraph } from './types';

interface Scope { projectId: string; chapterId: string; disabled: boolean }

function selection(item: BlueprintDraftSummary | BlueprintCurrent): BlueprintSelection {
  const draft = 'scope_key' in item;
  return {
    content_hash: item.content_hash,
    adopted_revision_id: draft ? item.base_adopted_revision_id : item.adopted_revision_id,
    book_revision_id: draft ? item.base_book_revision_id : item.target_ref.book_revision_id,
    draft_revision: draft ? item.revision : null,
  };
}

function DraftChoices({ projectId, chapterId, disabled, action, choose }: Scope & {
  action: string; choose: (item: BlueprintDraftSummary) => void;
}) {
  const [items, setItems] = useState<BlueprintDraftSummary[]>([]);
  const [message, setMessage] = useState('读取本章提案…');
  useEffect(() => {
    const controller = new AbortController();
    const scope = 'chapter:' + chapterId;
    void fetchBlueprintDrafts(projectId, scope, { limit: 50 }, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (result.kind !== 'ok' || result.value.project_id !== projectId || result.value.scope_key !== scope) {
        setMessage('无法读取本章提案。');
        return;
      }
      const drafts = result.value.items.filter(d => d.status === 'proposed' || d.status === 'editing');
      setItems(drafts);
      setMessage(drafts.length ? '' : '暂无可用提案。');
    }).catch(() => { if (!controller.signal.aborted) setMessage('提案读取失败。'); });
    return () => controller.abort();
  }, [projectId, chapterId]);
  return <>
    {message && <p className="text-meta text-ink-3">{message}</p>}
    {items.map(item => <Button key={item.id} size="xs" disabled={disabled || item.freshness.state !== 'fresh'}
      title={item.id} onClick={() => choose(item)}>
      {action} · {item.origin === 'ai' ? '助手提案' : '手工副本'} V{item.revision} · {item.updated_at.slice(0, 16)}
      {item.freshness.state !== 'fresh' && '（需更新）'}
    </Button>)}
  </>;
}

export function NewGraph({ projectId, chapterId, disabled, create, compact }: Scope & {
  create: (request: Omit<CreatePlot, 'session_id'>) => void;
  compact?: boolean;
}) {
  const [title, setTitle] = useState('');
  const [message, setMessage] = useState('');
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const fromSource = async (draft?: BlueprintDraftSummary) => {
    setLoading(true);
    const scope = 'chapter:' + chapterId;
    try {
      const result = draft ? await fetchBlueprintDraft(projectId, draft.id) : await fetchBlueprintCurrent(projectId, scope);
      if (result.kind !== 'ok' || result.value.content.kind !== 'chapter'
        || ('alignment' in result.value && (result.value.alignment !== 'adopted' || result.value.project_id !== projectId
          || result.value.scope.kind !== 'chapter' || result.value.scope.chapter_id !== chapterId))
        || ('scope_key' in result.value && (result.value.scope_key !== scope || result.value.freshness.state !== 'fresh'))) {
        setMessage('没有可用的本章蓝图。可先新建空白图，起草前再绑定来源。');
        return;
      }
      if (draft && (!('scope_key' in result.value) || result.value.id !== draft.id
        || result.value.revision !== draft.revision || result.value.content_hash !== draft.content_hash
        || !['editing', 'proposed'].includes(result.value.status))) {
        setOpen(false);
        setMessage('所选蓝图草稿已更新，请重新选择。');
        return;
      }
      create({
        title, content: fromBlueprint(result.value.content),
        blueprint_draft_id: draft?.id, expected_blueprint: selection(result.value),
      });
    } catch {
      setMessage('蓝图读取失败，请重试。');
    } finally {
      setLoading(false);
    }
  };
  return <div className="grid gap-3 rounded-card border border-line bg-surface p-3">
    {!compact && <p className="text-meta text-ink-2">已有场景或大纲可以直接带过来。只写了走向，也可以从一场开始。改图不会改动原蓝图。</p>}
    <ProjectTextField label="图名" value={title} onChange={setTitle} maxLength={256} placeholder="默认沿用章名" />
    <div className="flex flex-wrap gap-2">
      <Button size="sm" variant="primary" disabled={disabled || loading} onClick={() => void fromSource()}>从章节蓝图建图</Button>
      <Button size="sm" disabled={disabled || loading} onClick={() => create({ title })}>新建空白图</Button>
      <Button size="sm" variant="quiet" onClick={() => setOpen(value => !value)}>选择蓝图提案</Button>
    </div>
    {open && <DraftChoices projectId={projectId} chapterId={chapterId} disabled={disabled || loading}
      action="据此建图" choose={item => void fromSource(item)} />}
    {message && <p role="alert" className="text-meta text-orange">{message}</p>}
  </div>;
}

export function PlotSources({ graph, content, buffer, disabled, rebindDisabled }: {
  graph: PlotGraph; content: PlotContent; buffer: PlotBuffer; disabled: boolean; rebindDisabled: boolean;
}) {
  const { project_id: projectId, chapter_id: chapterId, source } = graph;
  const [open, setOpen] = useState(false);
  const rebind = (draft?: BlueprintDraftSummary) => {
    void buffer.command({
      kind: 'save', rebind: true, content, blueprint_draft_id: draft?.id ?? '',
      expected_blueprint: draft && selection(draft),
    }).catch(() => {});
  };
  return <details className="rounded-control border border-line px-3 py-2 text-meta"
    onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer">
      蓝图来源 · {source.kind === 'adopted' ? '已采用' : source.kind === 'proposal' ? '待选提案' : '未绑定'}
    </summary>
    <div className="mt-3 grid gap-2">
      {source.blueprint && <p>{[source.blueprint.title, source.blueprint.purpose].filter(Boolean).join(' · ')}</p>}
      {source.blueprint?.direction && (
        <p className="max-h-52 overflow-y-auto whitespace-pre-wrap text-ui leading-6 [overflow-wrap:anywhere]">{source.blueprint.direction}</p>
      )}
      <p className="text-ink-3">重新绑定会核对最新底稿、前章交接和全书依赖，保留图上内容。</p>
      <Button size="sm" disabled={rebindDisabled} onClick={() => rebind()}>重新绑定当前蓝图与底稿</Button>
      {open && <DraftChoices projectId={projectId} chapterId={chapterId} disabled={rebindDisabled} action="绑定" choose={rebind} />}
      <ReturnToChapter api={buffer.api} graph={graph} routeId={content.selected_route_id} disabled={disabled} />
    </div>
  </details>;
}
