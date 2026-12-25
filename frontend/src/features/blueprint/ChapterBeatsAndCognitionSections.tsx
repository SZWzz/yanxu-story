import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { cn } from '../../lib/utils';
import { fetchChapterCognitionGaps } from './services';
import type {
  BlueprintSceneBeat,
  ChapterBlueprintContent,
  ChapterCognitionGapsResponse,
} from './types';

function newBeatId(prefix: string): string {
  const random = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}_${random}`;
}

const BEAT_KIND_OPTIONS = [
  { id: 'opening', label: '开篇切入' },
  { id: 'conflict', label: '冲突回合' },
  { id: 'reveal', label: '信息投喂' },
  { id: 'hook', label: '章末钩子' },
];

function stanceBadgeClass(stance: string): string {
  if (stance === 'knows') return 'border-green/30 bg-surface text-green';
  if (stance === 'unaware') return 'border-red/30 bg-surface text-red';
  return 'border-line-strong bg-surface text-orange';
}

export function ChapterCognitionGapsSection({
  projectId,
  chapterId,
  entityKey,
  showEmptyHint = false,
}: {
  projectId?: string;
  chapterId?: string;
  entityKey: string;
  showEmptyHint?: boolean;
}) {
  const [gaps, setGaps] = useState<ChapterCognitionGapsResponse | null>(null);

  useEffect(() => {
    if (!projectId || (!chapterId && !entityKey) || typeof fetchChapterCognitionGaps !== 'function') {
      setGaps(null);
      return;
    }
    const controller = new AbortController();
    void fetchChapterCognitionGaps(
      projectId,
      {
        chapterId,
        entityIds: entityKey ? entityKey.split(',') : undefined,
      },
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted && res.kind === 'ok') {
          setGaps(res.value);
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, [projectId, chapterId, entityKey]);

  if (!gaps || gaps.items.length === 0) {
    if (!showEmptyHint) return null;
    return (
      <section
        aria-label="在场人物认知差提醒"
        data-testid="chapter-cognition-gaps"
        className="grid gap-1 rounded-card border border-line bg-inset p-3 text-ui text-ink-3"
      >
        <h4 className="font-semibold text-ink">在场人物认知差提醒（写前注入 · 防穿帮）</h4>
        <p className="text-meta">当前章节出场角色尚无秘密不对称或认知冲突记录。</p>
      </section>
    );
  }

  return (
    <section
      aria-label="在场人物认知差提醒"
      data-testid="chapter-cognition-gaps"
      className="grid gap-2 rounded-card border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-ui font-semibold text-ink">在场人物认知差提醒（写前注入 · 防穿帮）</h4>
        <span className="text-meta text-ink-3">来源：认知库 cognitions（{gaps.gap_count} 组对比）</span>
      </div>
      <ul className="grid gap-2">
        {gaps.items.flatMap((item) =>
          item.hints.map((hint) => (
            <li
              key={`${item.record_id}:${hint.entity_id}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-surface px-2.5 py-1.5 text-meta"
            >
              <span className="font-medium text-ink">
                {hint.entity_name} <span className="font-normal text-ink-2">对「{item.record_label}」</span>
              </span>
              <span className={cn('rounded-full border px-2 py-0.5 font-medium', stanceBadgeClass(hint.stance))}>
                {hint.stance_label}
                {hint.content ? `（${hint.content}）` : ''}
              </span>
            </li>
          )),
        )}
      </ul>
    </section>
  );
}

export function ChapterSceneBeatsSection({
  content,
  disabled,
  actors = [],
  onChange,
}: {
  content: ChapterBlueprintContent;
  disabled?: boolean;
  actors?: ReadonlyArray<{ id: string; name: string }>;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
  const sceneBeats = Array.isArray(content.scene_beats) ? content.scene_beats : [];
  const updateBeat = (beatId: string, patch: Partial<BlueprintSceneBeat>) => {
    onChange({
      ...content,
      scene_beats: sceneBeats.map((item) => (item.id === beatId ? { ...item, ...patch } : item)),
    });
  };
  const moveBeat = (index: number, delta: -1 | 1) => {
    const target = index + delta;
    if (target < 0 || target >= sceneBeats.length) return;
    const next = [...sceneBeats];
    const [moved] = next.splice(index, 1);
    next.splice(target, 0, moved);
    onChange({ ...content, scene_beats: next });
  };

  return (
    <section aria-label="章节微观节拍" className="rounded-card border border-line bg-inset p-3" data-testid="chapter-scene-beats">
      <div className="flex items-center gap-2">
        <h4 className="text-ui font-semibold text-ink">章节微观节拍（Scene Beats）</h4>
        <Button
          className="ml-auto"
          size="xs"
          variant="secondary"
          disabled={disabled}
          onClick={() => onChange({
            ...content,
            scene_beats: [
              ...sceneBeats,
              {
                id: newBeatId('sb'),
                title: '',
                beat_kind: 'conflict',
                active_entity_id: null,
                subtext: '',
                thread_node_id: null,
                hook_label: '',
              },
            ],
          })}
        >
          + 添加节拍
        </Button>
      </div>
      {sceneBeats.length === 0 ? (
        <p className="mt-1 text-ui text-ink-3">尚未拆解微观节拍；可设置潜台词与章末钩子指导起草。</p>
      ) : null}
      <ul className="mt-2 grid gap-2">
        {sceneBeats.map((beat, index) => (
          <li key={beat.id} className="grid gap-2 rounded-control border border-line bg-surface p-2">
            <div className={cn('grid gap-2', actors.length > 0 ? 'sm:grid-cols-4' : 'sm:grid-cols-3')}>
              <ProjectTextField
                label={`节拍 ${index + 1} 标题`}
                value={beat.title}
                disabled={disabled}
                placeholder="例如：茶棚试探（开篇切入）"
                onChange={(value) => updateBeat(beat.id, { title: value })}
              />
              <ProjectSelect
                label={`节拍 ${index + 1} 类型`}
                ariaLabel={`节拍 ${index + 1} 类型`}
                value={beat.beat_kind || 'conflict'}
                disabled={disabled}
                options={BEAT_KIND_OPTIONS}
                onChange={(value) => updateBeat(beat.id, { beat_kind: value ?? 'conflict' })}
              />
              {actors.length > 0 ? (
                <ProjectSelect
                  label={`节拍 ${index + 1} 主导角色`}
                  ariaLabel={`节拍 ${index + 1} 主导角色`}
                  value={beat.active_entity_id ?? ''}
                  disabled={disabled}
                  options={[
                    { id: '', label: '不指定角色' },
                    ...actors.map((actor) => ({ id: actor.id, label: actor.name })),
                  ]}
                  onChange={(value) => updateBeat(beat.id, { active_entity_id: value || null })}
                />
              ) : null}
              <ProjectTextField
                label={`节拍 ${index + 1} 断章钩子`}
                value={beat.hook_label ?? ''}
                disabled={disabled}
                placeholder="选填：如 危机迫近"
                onChange={(value) => updateBeat(beat.id, { hook_label: value })}
              />
            </div>
            <ProjectTextAreaField
              label={`节拍 ${index + 1} 潜台词与动作约束`}
              value={beat.subtext}
              rows={2}
              disabled={disabled}
              placeholder="例如：顾遥借谈粮价试探伤势；陆远旁听但对印信不知情"
              onChange={(value) => updateBeat(beat.id, { subtext: value })}
            />
            <div className="flex items-center justify-end gap-1">
              <Button
                size="xs"
                variant="quiet"
                disabled={disabled || index === 0}
                aria-label={`上移节拍 ${index + 1}`}
                onClick={() => moveBeat(index, -1)}
              >
                上移
              </Button>
              <Button
                size="xs"
                variant="quiet"
                disabled={disabled || index === sceneBeats.length - 1}
                aria-label={`下移节拍 ${index + 1}`}
                onClick={() => moveBeat(index, 1)}
              >
                下移
              </Button>
              <Button
                size="xs"
                variant="quiet"
                className="text-red"
                disabled={disabled}
                onClick={() => onChange({
                  ...content,
                  scene_beats: sceneBeats.filter((item) => item.id !== beat.id),
                })}
              >
                删除节拍 {index + 1}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
