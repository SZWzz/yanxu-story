import { useEffect, useMemo, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { withMaterial } from '../blueprint/BlueprintAgentActions';
import { useChapterActions } from '../chapters/ChapterActions';
import {
  checkMaterials, materialSuggestions, materialsRequest, materialsVersion, selectedMaterialsRequest, type CheckedItem,
} from './materialReview';

export function MaterialChecklist({ projectId, sessionId, prompt, text }: {
  projectId: string; sessionId: string; prompt: string; text: string;
}) {
  const actions = useChapterActions();
  const version = materialsVersion(prompt);
  const suggested = useMemo(() => materialSuggestions(text), [text]);
  const [items, setItems] = useState<CheckedItem[] | null>(null);
  const [selection, setSelection] = useState<number[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const open = actions?.openBookTask;
  if (!version || !open || actions.projectId !== projectId || actions.sessionId !== sessionId) return null;

  const selected = (rows: CheckedItem[]) => rows.filter((_, i) => selection.includes(i));
  const task = selectedMaterialsRequest(version, selected(items ?? []));
  const reformat = withMaterial(materialsRequest(version), text);
  const check = async (handoff = false) => {
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const next = await checkMaterials(projectId, sessionId, version, text, controller.signal);
      if (controller.signal.aborted) return;
      if (!next.items) { setError(next.error); return; }
      setItems(next.items);
      if (!handoff) return;
      // A renamed, archived or newly matched item needs the author's decision again.
      const fresh = selectedMaterialsRequest(version, selected(next.items));
      if (fresh.text !== task.text) {
        setSelection([]);
        setNotice('资料已变化，请重新勾选。');
        return;
      }
      open(fresh);
    } catch {
      if (!controller.signal.aborted) setError('暂时无法核对资料。');
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  };
  if (!items && !error && !busy) return <div className="flex flex-wrap items-center gap-2">
    <Button size="sm" variant="quiet" onClick={() => void check()}>核对资料清单</Button>
    {suggested.some(item => item.status === '已有') &&
      <span className="text-meta text-ink-2">回答中的「已有」尚未核对，以资料库记录为准。</span>}
  </div>;
  const corrected = items?.filter((item, i) => item.status === '未定' && suggested[i]?.status === '已有').length ?? 0;
  return <section aria-label="核对资料清单" className="grid min-w-0 gap-2 rounded-card border border-line-soft p-3 text-ui">
    <div className="flex flex-wrap items-center gap-2">
      <strong>开篇资料清单</strong>
      <span className="text-meta text-ink-2">{busy ? '正在核对蓝图与资料…' : '按名称和别名匹配，未勾选的留待以后处理。'}</span>
    </div>
    {error && <div role="alert">{error}<Button size="xs" variant="quiet" onClick={() => void check()}>重试核对</Button></div>}
    {notice && <p role="status">{notice}</p>}
    {!busy && !error && corrected > 0 && <p role="status" className="text-meta text-ink-2">
      {corrected} 项标为「已有」的建议未匹配到唯一有效的资料，已改列为「未定」。
    </p>}
    {items?.map((item, index) => <label key={index} className="flex min-w-0 items-start gap-2">
      <input type="checkbox" disabled={busy || !!error} className="mt-1 shrink-0" checked={selection.includes(index)}
        onChange={e => setSelection(e.target.checked ? [...selection, index] : selection.filter(i => i !== index))} />
      <span className="min-w-0 [overflow-wrap:anywhere]">
        <strong>{item.status} · {item.name}</strong>　{item.detail}
        {item.match && <span className="block text-meta text-ink-2">匹配到{item.match.type_label}《{item.match.name}》 · {item.match.summary}</span>}
        {item.reason && <span className="block text-meta text-ink-2">{item.reason}</span>}
      </span>
    </label>)}
    {items && !items.length && <p>这次回答里没有可直接核对的条目。可以请助手按清单格式重新整理。</p>}
    {items && items.length > 0 && <div className="flex flex-wrap items-center gap-2">
      <Button variant="secondary" size="sm" disabled={busy || !!error || !selection.length || task.text.length > 20000}
        onClick={() => void check(true)}>{'candidateOnly' in task ? '请助手拟资料提案' : '只讨论未定项'}</Button>
      <span className="text-meta text-ink-2">{task.text.length > 20000 ? '选中内容过长，请分批处理。' :
        '先填入对话，发送后再处理。资料提案需另行确认。'}</span>
    </div>}
    <div className="flex flex-wrap gap-2">
      {items && !error && reformat.length <= 20000 && <Button size="xs" variant="quiet" disabled={busy}
        onClick={() => open({ title: '重新整理资料清单', text: reformat, readOnly: true })}>请助手重新整理</Button>}
      <Button size="xs" variant="quiet" disabled={busy} onClick={() => { setItems(null); setError(''); setNotice(''); }}>收起清单</Button>
    </div>
  </section>;
}
