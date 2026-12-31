import { useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { newOperationId } from '../../lib/operationId';
import { readStorageJson, removeStorageItem, writeStorageJson } from '../../lib/storage';
import { fetchBlueprintDraft, fetchBlueprintOperation } from '../blueprint/services';
import type { BlueprintSceneBeat } from '../blueprint/types';
import { PlotError, type ChapterPreview, type ChapterProjection, type PlotApi } from './services';
import type { PlotGraph } from './types';

function Scenes({ title, rows }: { title: string; rows: BlueprintSceneBeat[] }) {
  return <div className="min-w-0 rounded-control bg-inset p-3">
    <strong>{title} · {rows.length} 场</strong>
    <ol className="mt-2 grid list-inside list-decimal gap-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
      {rows.map(row => <li key={row.id}>
        <span className="text-ui font-medium">{row.title || '未定场景'}</span>
        <p className="text-ink-2">{[row.action, row.outcome, row.emotion, row.subtext, row.hook_label].filter(Boolean).join(' · ')}</p>
      </li>)}
    </ol>
  </div>;
}

interface Props { graph: PlotGraph; api: PlotApi; routeId: string; disabled: boolean }
interface PendingDraft { id: string; revision: number }

export function ReturnToChapter(props: Props) {
  const { graph, routeId } = props;
  return <DraftPreview key={JSON.stringify([graph.project_id, graph.id, graph.revision, routeId])} {...props} />;
}

function DraftPreview({ graph, api, routeId, disabled }: Props) {
  const key = 'storyide:plot-to-blueprint:' + JSON.stringify([graph.project_id, graph.chapter_id, graph.id, routeId]);
  const [pending, setPending] = useState(() => readStorageJson<PendingDraft>(key));
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [mode, setMode] = useState<ChapterProjection['mode']>('append');
  const [preview, setPreview] = useState<ChapterPreview | null>(null);
  const saving = useRef(false);
  const request = (choice: ChapterProjection['mode']) => ({
    expected_revision: graph.revision, route_id: routeId, mode: choice,
  });
  const show = async (choice: ChapterProjection['mode']) => {
    setVisible(true);
    setPreview(null);
    setMode(choice);
    setNotice('');
    setBusy(true);
    try {
      const current = await api.read(graph.id);
      if (current.status === 'stale') throw Error('这张图的来源已变化，请核对并重新绑定后再同步。');
      if (graph.revision !== current.revision || graph.content_hash !== current.content_hash) {
        throw Error('剧情图已在别处更新，请刷新后再同步。');
      }
      setPreview(await api.previewChapter(graph.id, request(choice)));
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '无法查看差异，请重试。');
    } finally { setBusy(false); }
  };
  const save = async () => {
    if (saving.current || (!preview && !pending)) return;
    saving.current = true;
    setBusy(true);
    setNotice('');
    const id = pending?.id ?? newOperationId();
    const clear = () => { removeStorageItem(key); setPending(null); };
    try {
      if (pending) {
        const saved = await api.operation(id);
        const result = await fetchBlueprintOperation(graph.project_id, id);
        const operation = result.kind === 'ok' ? result.value : null;
        const receipt = operation?.receipt as Record<string, unknown> | undefined;
        if (saved.kind !== 'return_chapter' || saved.graphId !== graph.id || saved.revision !== pending.revision
          || operation?.project_id !== graph.project_id || operation.operation_id !== id || operation.status !== 'applied'
          || operation?.kind !== 'save_draft' || receipt?.scope_key !== 'chapter:' + graph.chapter_id
          || receipt.project_id !== graph.project_id || receipt.operation_id !== id || typeof receipt.draft_id !== 'string'
          || !receipt.content_hash || receipt.revision !== 1 || receipt.status !== 'editing') {
          setNotice('暂未查到匹配的章节草稿，请稍后再核对。');
          return;
        }
        const draft = await fetchBlueprintDraft(graph.project_id, receipt.draft_id);
        if (draft.kind !== 'ok' || draft.value.id !== receipt.draft_id || draft.value.revision !== receipt.revision
          || draft.value.status !== receipt.status || draft.value.scope_key !== receipt.scope_key
          || draft.value.content_hash !== receipt.content_hash) {
          setNotice('草稿已变化或暂时无法核对，请在本章的其他草稿中查看。');
          return;
        }
      } else if (preview) {
        const previous = readStorageJson<PendingDraft>(key);
        if (previous) { setPending(previous); return; }
        const marker = { id, revision: graph.revision };
        writeStorageJson(key, marker);
        if (readStorageJson<PendingDraft>(key)?.id !== id) {
          setNotice('本机无法记录保存进度。请检查存储权限后再试。');
          return;
        }
        setPending(marker);
        await api.returnChapter(graph.id, request(mode), preview.preview_hash, id);
      }
      clear();
      setVisible(false);
      setPreview(null);
      setNotice('已保存为独立蓝图副本。可在本章的其他草稿中查看。');
    } catch (error) {
      if (!pending && error instanceof PlotError && error.kind !== 'unknown') {
        clear();
        setPreview(null);
        setNotice(error.message);
      } else setNotice('保存结果待核对，请勿重复提交。');
    } finally {
      saving.current = false;
      setBusy(false);
    }
  };
  return <div className="grid min-w-0 gap-2 text-meta text-ink">
    {pending ? <Button size="sm" className="min-h-11" disabled={busy} onClick={() => void save()}>核对蓝图副本</Button>
      : !visible ? <Button size="sm" className="min-h-11" disabled={busy || disabled || graph.status === 'stale'}
        onClick={() => void show('append')}>带回章节构思</Button>
        : <>
          <div className="flex flex-wrap gap-1">
            <Button size="sm" className="min-h-11" variant={mode === 'append' ? 'primary' : 'quiet'}
              aria-pressed={mode === 'append'} disabled={busy || disabled} onClick={() => void show('append')}>追加场景</Button>
            <Button size="sm" className="min-h-11" variant={mode === 'replace' ? 'primary' : 'quiet'}
              aria-pressed={mode === 'replace'} disabled={busy || disabled} onClick={() => void show('replace')}>替换原有场景</Button>
            <Button size="sm" className="min-h-11" variant="quiet" disabled={busy}
              onClick={() => { setVisible(false); setPreview(null); setNotice(''); }}>取消</Button>
          </div>
          <p>以{graph.source.kind === 'proposal' ? '这张图绑定的草稿' : '本章现有构思'}为底稿，带回场景、首位人物和潜台词。其他出场人物、关系和转场备注留在原图。</p>
          {busy && <p role="status">正在核对…</p>}
          {preview && <div className="grid min-w-0 gap-2 @xl:grid-cols-2">
            <Scenes title="原有" rows={preview.before} />
            <Scenes title="新草稿" rows={preview.after} />
          </div>}
          {preview && <Button size="sm" className="min-h-11" variant="accent" disabled={busy || disabled}
            onClick={() => void save()}>另存章节草稿</Button>}
          <p className="text-ink-2">保留已采用的版本、其他草稿和正文。</p>
        </>}
    {notice && <p role="status" className="text-ink-2">{notice}</p>}
  </div>;
}
