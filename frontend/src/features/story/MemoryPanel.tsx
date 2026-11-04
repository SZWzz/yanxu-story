import { useEffect, useState } from 'react';

import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { useMemoryStore } from '../../state/memory';

/**
 * The agent-memory face (T18 第 3 步).
 *
 * Two piles, because the plan requires the boundary to stay visible: 已采用 is what the
 * agent reads into context, 候选 is what waits for the author's 采用. Proposing is never
 * adopting — the row's own status, from the server, decides which pile it lands in.
 */

const KINDS = ['preference', 'workflow', 'lesson', 'constraint', 'summary'];

export function MemoryPanel({ projectId }: { projectId: string }) {
  const active = useMemoryStore((state) => state.active);
  const candidates = useMemoryStore((state) => state.candidates);
  const shortTerm = useMemoryStore((state) => state.shortTerm);
  const loading = useMemoryStore((state) => state.loading);
  const detail = useMemoryStore((state) => state.detail);
  const notice = useMemoryStore((state) => state.notice);
  const load = useMemoryStore((state) => state.load);
  const forgetProject = useMemoryStore((state) => state.forgetProject);
  const propose = useMemoryStore((state) => state.propose);
  const activate = useMemoryStore((state) => state.activate);
  const forget = useMemoryStore((state) => state.forget);
  const writeShortTerm = useMemoryStore((state) => state.writeShortTerm);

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

  const list = (rows: typeof active, pile: 'active' | 'candidate') =>
    rows.length === 0 ? (
      <li className="py-2 text-ink-3">{loading ? '读取中' : pile === 'active' ? '还没有已采用的记忆。' : '没有等待你采用的候选。'}</li>
    ) : (
      rows.map((row) => (
        <li key={row.id} data-testid={`memory-${pile}-row`} className="flex items-start gap-2 border-b border-line py-1.5">
          <div className="min-w-0 flex-1">
            <p className="truncate text-ui">{row.content || row.title}</p>
            <p className="text-meta text-ink-3">
              {row.kind} · 第 {row.revision} 版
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
          读不到记忆面：{detail}
        </p>
      ) : null}
      {notice ? (
        <p role="status" className="text-ink-2">
          {notice}
        </p>
      ) : null}

      <section aria-label="已采用的记忆">
        <h2 className="text-ui font-semibold text-ink-2">已采用（Agent 会读进上下文）</h2>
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
          options={KINDS.map((item) => ({ id: item, label: item }))}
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
          placeholder="记一条：只有你采用后 Agent 才会读到"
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
