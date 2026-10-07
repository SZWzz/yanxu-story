import { useEffect, useMemo, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchEntity, fetchStoryThread } from '../../services/story';
import type { BlueprintReference, BookBlueprintContent, ChapterBlueprintContent } from './types';

/**
 * 蓝图里的引用与故事线规划（B07）。
 *
 * 两条硬规矩：
 * 1. **只按 id 核对**。被引用的资料/故事线删掉之后，这里显示「已删除（缺失）」并带上原 id，
 *    绝不拿另一条同名记录顶上 —— 按名字找回来会让作者以为规划还挂着那一份。
 * 2. **核对不到就说核对不到**。服务端没到达时显示「没能到达服务端」，不把「读不到」画成「空」。
 *
 * 点进既有管理面（故事资料 / 图谱）而不是在这里再长一套管理界面：蓝图只管规划。
 */

type Resolution =
  | { state: 'checking' }
  | { state: 'resolved'; label: string }
  | { state: 'missing' }
  | { state: 'unreachable' };

const identity = (kind: string, id: string) => `${kind}:${id}`;

export function BlueprintReferences({
  projectId,
  content,
  chapters,
  onOpenStory,
  onRemoveMissingReference,
  hideEmpty = false,
}: {
  projectId: string;
  content: BookBlueprintContent | ChapterBlueprintContent;
  /** 真实章节目录（id + 标题）：章备注按 id 核对，删掉的那一章显示缺失。 */
  chapters: readonly { id: string; title: string }[];
  /** 跳到既有管理面：故事资料 / 图谱。 */
  onOpenStory?: (section: 'story' | 'graph') => void;
  /** 从作者本地工作副本移除一条已核实缺失的资料引用。 */
  onRemoveMissingReference?: (reference: BlueprintReference) => void;
  hideEmpty?: boolean;
}) {
  const references = content.references;
  const threadPlans = content.thread_plans;
  const chapterNotes = content.kind === 'book' ? content.chapter_notes : [];
  const [resolved, setResolved] = useState<Record<string, Resolution>>({});

  // 数组身份每次读蓝图都会变，所以签名化之后再当依赖，免得核对循环触发。
  const signature = useMemo(
    () =>
      JSON.stringify([
        references.map((row) => [row.kind, row.id]),
        threadPlans.map((row) => row.thread_id),
      ]),
    [references, threadPlans],
  );

  useEffect(() => {
    let active = true;
    const targets = [
      ...references.map((row) => ({ kind: row.kind, id: row.id })),
      ...threadPlans.map((row) => ({ kind: 'thread' as const, id: row.thread_id })),
    ];
    if (targets.length === 0) {
      setResolved({});
      return () => {
        active = false;
      };
    }
    setResolved(Object.fromEntries(targets.map((row) => [identity(row.kind, row.id), { state: 'checking' } as Resolution])));
    void Promise.all(
      targets.map(async (target) => {
        const key = identity(target.kind, target.id);
        if (target.kind === 'entity') {
          const answer = await fetchEntity(projectId, target.id).catch(() => null);
          if (answer === null || (answer.kind !== 'ok' && answer.kind !== 'not-found')) {
            return [key, { state: 'unreachable' } as Resolution] as const;
          }
          return [
            key,
            answer.kind === 'ok'
              ? ({ state: 'resolved', label: answer.entity.name } as Resolution)
              : ({ state: 'missing' } as Resolution),
          ] as const;
        }
        const answer = await fetchStoryThread(projectId, target.id).catch(() => null);
        if (answer === null || (answer.kind !== 'ok' && answer.kind !== 'not-found')) {
          return [key, { state: 'unreachable' } as Resolution] as const;
        }
        return [
          key,
          answer.kind === 'ok'
            ? ({ state: 'resolved', label: answer.thread.title } as Resolution)
            : ({ state: 'missing' } as Resolution),
        ] as const;
      }),
    ).then((rows) => {
      if (active) setResolved(Object.fromEntries(rows));
    });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, signature]);

  const chapterTitle = useMemo(() => new Map(chapters.map((row) => [row.id, row.title])), [chapters]);
  const empty = references.length === 0 && threadPlans.length === 0 && chapterNotes.length === 0;
  if (hideEmpty && empty) return null;

  return (
    <section aria-label="蓝图引用" data-testid="blueprint-references" className="mt-3 grid gap-1">
      <h3 className="text-ui font-medium text-ink-2">引用与故事线</h3>
      {empty ? <p className="text-ui text-ink-3">还没有引用任何资料或故事线。</p> : null}
      <ul className="grid gap-1 text-ui text-ink-2">
        {references.map((row) => (
          <li key={identity(row.kind, row.id)} className="flex flex-wrap items-center gap-2">
            <span className="text-ink-3">{row.kind === 'entity' ? '资料' : '故事线'}</span>
            <ReferenceLabel resolution={resolved[identity(row.kind, row.id)]} fallbackId={row.id} />
            {resolved[identity(row.kind, row.id)]?.state === 'resolved' && onOpenStory ? (
              <Button
                size="xs"
                variant="quiet"
                onClick={() => onOpenStory(row.kind === 'entity' ? 'story' : 'graph')}
                aria-label={row.kind === 'entity' ? `到故事资料 ${row.id}` : `到图谱 ${row.id}`}
              >
                {row.kind === 'entity' ? '到故事资料' : '到图谱'}
              </Button>
            ) : null}
            {row.kind === 'entity' && resolved[identity(row.kind, row.id)]?.state === 'missing'
              && onRemoveMissingReference ? (
                <Button
                  size="xs"
                  variant="quiet"
                  onClick={() => onRemoveMissingReference(row)}
                  aria-label={`移除缺失引用 ${row.id}`}
                >
                  移除缺失引用
                </Button>
              ) : null}
          </li>
        ))}
        {threadPlans.map((row) => (
          <li key={identity('thread', row.thread_id)} className="flex flex-wrap items-center gap-2">
            <span className="text-ink-3">故事线</span>
            <ReferenceLabel resolution={resolved[identity('thread', row.thread_id)]} fallbackId={row.thread_id} />
            {row.note ? <span className="text-ink-3">{row.note}</span> : null}
            {resolved[identity('thread', row.thread_id)]?.state === 'resolved' && onOpenStory ? (
              <Button
                size="xs"
                variant="quiet"
                onClick={() => onOpenStory('graph')}
                aria-label={`到图谱 ${row.thread_id}`}
              >
                到图谱
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
      {chapterNotes.length ? (
        <ul data-testid="blueprint-chapter-notes" className="grid gap-1 text-ui text-ink-2">
          {chapterNotes.map((row) => (
            <li key={row.chapter_id} className="flex flex-wrap items-center gap-2">
              <span className="text-ink-3">章节备注</span>
              {chapterTitle.has(row.chapter_id) ? (
                <span className="text-ink">{chapterTitle.get(row.chapter_id)}</span>
              ) : (
                // 章没了就是没了：显示缺失与原 id，不按标题去认领另一个同名章。
                <span className="text-orange">已删除（缺失）：{row.chapter_id}</span>
              )}
              <span className="text-ink-3">{row.note}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function ReferenceLabel({ resolution, fallbackId }: { resolution?: Resolution; fallbackId: string }) {
  if (!resolution || resolution.state === 'checking') return <span className="text-ink-3">正在核对…</span>;
  if (resolution.state === 'resolved') return <span className="text-ink">{resolution.label}</span>;
  if (resolution.state === 'unreachable') return <span className="text-orange">没能到达服务端，引用没核对</span>;
  return <span className="text-orange">已删除（缺失）：{fallbackId}</span>;
}
