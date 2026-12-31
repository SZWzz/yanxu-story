import { useEffect, useState } from 'react';

import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { authorErrorDetail, memoryKindLabel } from '../../lib/authorLabels';
import { useMemoryStore } from '../../state/memory';
import type { LayerName, MemoryLayer } from '../../services/memory';

/**
 * The agent-memory face (T18 第 3 步；2026-12-10 改成三层).
 *
 * Three piles, because the boundary has to stay visible:
 *
 * - 作者偏好 / 项目约定 are **always-on**: bounded lists injected on every turn, no
 *   retrieval, no similarity threshold. 作者偏好 goes into every scope (a POV chapter is
 *   still written in the author's voice); 项目约定 is author-scope only, because it can
 *   mention a spoiler.
 * - 已采用 / 候选 is the plot layer: the only one that needs a record reference and the
 *   POV gate, and the only one where proposing is not adopting.
 */

const KINDS = ['preference', 'workflow', 'lesson', 'constraint', 'summary'];

function LayerSection({
  layer,
  title,
  hint,
  placeholder,
  testId,
  onAdd,
  onUpdate,
  onRemove,
}: {
  layer: MemoryLayer | null;
  title: string;
  hint: string;
  placeholder: string;
  testId: string;
  onAdd: (text: string) => Promise<unknown>;
  onUpdate: (entryId: string, text: string) => Promise<unknown>;
  onRemove: (entryId: string) => Promise<unknown>;
}) {
  const [text, setText] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const entries = layer?.entries ?? [];
  const used = layer?.used_chars ?? 0;
  const max = layer?.max_chars ?? 0;
  const stale = layer?.audit?.stale.length ?? 0;
  const duplicates = layer?.audit?.duplicates.length ?? 0;
  const staleAfter = layer?.audit?.stale_after_days ?? 90;

  const submit = async () => {
    const value = text.trim();
    if (!value) return;
    if (editing) {
      await onUpdate(editing, value);
    } else {
      await onAdd(value);
    }
    setText('');
    setEditing(null);
  };

  return (
    <section aria-label={`${title}（常驻层）`} data-testid={testId}>
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-ui font-semibold text-ink-2">{title}</h2>
        <span className="text-meta text-ink-3" data-testid={`${testId}-usage`}>
          {used}/{max}
        </span>
      </div>
      <p className="text-meta text-ink-3">{hint}</p>
      {stale > 0 || duplicates > 0 ? (
        <p className="text-meta text-orange" data-testid={`${testId}-audit`}>
          {stale > 0 ? `${stale} 条超过 ${staleAfter} 天没更新` : ''}
          {stale > 0 && duplicates > 0 ? '；' : ''}
          {duplicates > 0 ? `${duplicates} 组重复` : ''}
          。确认一下还准不准。
        </p>
      ) : null}
      <ul>
        {entries.length === 0 ? (
          <li className="py-2 text-ink-3">{layer ? '还没有条目。' : '读取中'}</li>
        ) : (
          entries.map((entry) => (
            <li
              key={entry.id}
              data-testid={`${testId}-row`}
              className="flex items-start gap-2 border-b border-line py-1.5"
            >
              <p className="min-w-0 flex-1 text-ui">{entry.text}</p>
              <Button
                size="xs"
                variant="ghost"
                onClick={() => {
                  setEditing(entry.id);
                  setText(entry.text);
                }}
              >
                改
              </Button>
              <Button size="xs" variant="ghost" onClick={() => void onRemove(entry.id)}>
                删
              </Button>
            </li>
          ))
        )}
      </ul>
      <div className="flex items-end gap-2 border-t border-line pt-2">
        <ProjectTextField
          label={title}
          ariaLabel={`${title}条目`}
          labelClassName="sr-only"
          className="min-w-0 flex-1"
          inputClassName="rounded-chip bg-inset px-2 py-1"
          value={text}
          onChange={setText}
          placeholder={placeholder}
        />
        <Button size="sm" onClick={() => void submit()} disabled={!text.trim()}>
          {editing ? '保存' : '添加'}
        </Button>
        {editing ? (
          <Button
            size="xs"
            variant="ghost"
            onClick={() => {
              setEditing(null);
              setText('');
            }}
          >
            取消
          </Button>
        ) : null}
      </div>
    </section>
  );
}

export function MemoryPanel({ projectId }: { projectId: string }) {
  const active = useMemoryStore((state) => state.active);
  const candidates = useMemoryStore((state) => state.candidates);
  const shortTerm = useMemoryStore((state) => state.shortTerm);
  const layers = useMemoryStore((state) => state.layers);
  const loading = useMemoryStore((state) => state.loading);
  const detail = useMemoryStore((state) => state.detail);
  const notice = useMemoryStore((state) => state.notice);
  const load = useMemoryStore((state) => state.load);
  const forgetProject = useMemoryStore((state) => state.forgetProject);
  const propose = useMemoryStore((state) => state.propose);
  const activate = useMemoryStore((state) => state.activate);
  const forget = useMemoryStore((state) => state.forget);
  const writeShortTerm = useMemoryStore((state) => state.writeShortTerm);
  const addLayer = useMemoryStore((state) => state.addLayer);
  const updateLayer = useMemoryStore((state) => state.updateLayer);
  const removeLayer = useMemoryStore((state) => state.removeLayer);

  const [content, setContent] = useState('');
  const [kind, setKind] = useState('preference');
  const [note, setNote] = useState(shortTerm?.content ?? '');

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  useEffect(() => {
    setNote(shortTerm?.content ?? '');
  }, [shortTerm?.content]);

  const submit = async () => {
    if (!content.trim()) return;
    await propose({ kind, content: content.trim() });
    setContent('');
  };

  const layerOf = (name: LayerName) => layers?.[name] ?? null;

  const list = (rows: typeof active, pile: 'active' | 'candidate') =>
    rows.length === 0 ? (
      <li className="py-2 text-ink-3">{loading ? '读取中' : pile === 'active' ? '还没有已采用的记忆。' : '没有等待你采用的候选。'}</li>
    ) : (
      rows.map((row) => (
        <li key={row.id} data-testid={`memory-${pile}-row`} className="flex items-start gap-2 border-b border-line py-1.5">
          <div className="min-w-0 flex-1">
            <p className="truncate text-ui">{row.content || row.title}</p>
            <p className="text-meta text-ink-3">
              {memoryKindLabel(row.kind)} · 第 {row.revision} 版
            </p>
          </div>
          {pile === 'candidate' ? (
            <Button size="xs" variant="secondary" onClick={() => void activate(row.id)}>
              采用
            </Button>
          ) : null}
          <Button size="xs" variant="ghost" onClick={() => void forget(row.id)}>
            忘掉
          </Button>
        </li>
      ))
    );

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto text-ui" data-testid="memory-panel">
      {detail ? (
        <p role="alert" className="text-orange">
          暂时无法读取记忆：{authorErrorDetail(detail)}
        </p>
      ) : null}
      {notice ? (
        <p role="status" className="text-ink-2">
          {notice}
        </p>
      ) : null}

      <LayerSection
        layer={layerOf('author')}
        title="作者偏好"
        hint="项目故事记忆 · 跨书跟随你；每轮都在，所有视角的生成都会读到。只写语气与偏好，不写剧情。"
        placeholder="记一条：短句优先，少用形容词"
        testId="memory-layer-author"
        onAdd={(text) => addLayer('author', text)}
        onUpdate={(entryId, text) => updateLayer('author', entryId, text)}
        onRemove={(entryId) => removeLayer('author', entryId)}
      />

      <LayerSection
        layer={layerOf('project')}
        title="项目约定"
        hint="在这里记录本书的写作偏好和约定。人物关系、事件等影响剧情的事实，请记在「故事资料」里。"
        placeholder="记一条：这本书每章三千字"
        testId="memory-layer-project"
        onAdd={(text) => addLayer('project', text)}
        onUpdate={(entryId, text) => updateLayer('project', entryId, text)}
        onRemove={(entryId) => removeLayer('project', entryId)}
      />

      <section aria-label="已采用的记忆">
        <h2 className="text-ui font-semibold text-ink-2">已采用（助手会参考）</h2>
        <ul>{list(active, 'active')}</ul>
      </section>

      <section aria-label="候选记忆">
        <h2 className="text-ui font-semibold text-ink-2">候选（等你决定）</h2>
        <ul>{list(candidates, 'candidate')}</ul>
      </section>

      <div className="flex items-end gap-2 border-t border-line pt-2 text-ui">
        <ProjectSelect
          label="记忆类型"
          ariaLabel="记忆类型"
          labelClassName="sr-only"
          className="w-auto shrink-0"
          triggerClassName="rounded-chip bg-inset px-2 py-1"
          value={kind}
          options={KINDS.map((item) => ({ id: item, label: memoryKindLabel(item) }))}
          onChange={(next) => { if (next) setKind(next); }}
        />
        <ProjectTextField
          label="新记忆内容"
          ariaLabel="新记忆内容"
          labelClassName="sr-only"
          className="min-w-0 flex-1"
          inputClassName="rounded-chip bg-inset px-2 py-1"
          value={content}
          onChange={setContent}
          placeholder="记下写作偏好，采用后助手才会参考"
        />
        <Button size="sm" onClick={() => void submit()} disabled={!content.trim()}>
          记为候选
        </Button>
      </div>

      <div className="flex flex-col gap-1 border-t border-line pt-2 text-ui">
        <ProjectTextAreaField
          id="memory-short-term"
          label="本轮短期记要（整篇替换）"
          ariaLabel="短期记要"
          rows={3}
          textareaClassName="h-16 rounded-chip bg-inset px-2 py-1"
          value={note}
          onChange={setNote}
        />
        <div>
          <Button size="xs" variant="secondary" onClick={() => void writeShortTerm(note)}>
            替换短期记要
          </Button>
        </div>
      </div>
    </div>
  );
}
