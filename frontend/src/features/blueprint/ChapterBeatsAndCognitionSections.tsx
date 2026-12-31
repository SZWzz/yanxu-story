import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { beatKindLabel } from '../../lib/authorLabels';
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
        <h4 className="font-semibold text-ink">在场人物各自知道什么</h4>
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
        <h4 className="text-ui font-semibold text-ink">在场人物各自知道什么</h4>
        <span className="text-meta text-ink-3">来自人物认知记录（{gaps.gap_count} 组对比）</span>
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
    <section aria-label="本章场景" data-testid="chapter-scene-beats">
      <div className="flex flex-wrap items-center gap-2">
        {sceneBeats.length === 0 && (
          <p className="text-ui text-ink-3">先记下想写的画面，顺序和细节都可以以后再想。</p>
        )}
        {sceneBeats.length >= 16 && (
          <p className="text-ui text-ink-3">本章已有 16 场，可以调整顺序或合并相近的场景。</p>
        )}
        <Button
          className="ml-auto"
          size="xs"
          variant="secondary"
          disabled={disabled || sceneBeats.length >= 16}
          onClick={() => onChange({
            ...content,
            scene_beats: [
              ...sceneBeats,
              {
                id: newBeatId('sb'),
                title: '',
                beat_kind: 'scene',
                active_entity_id: null,
                subtext: '',
                thread_node_id: null,
                hook_label: '',
              },
            ],
          })}
        >
          + 添加场景
        </Button>
      </div>
      <ul className="mt-2 grid divide-y divide-line">
        {sceneBeats.map((beat, index) => (
          <li key={beat.id} className="@container grid min-w-0 gap-3 py-4">
            <div className="grid gap-2 @md:grid-cols-[2fr_1fr]">
              <ProjectTextField
                label={`第 ${index + 1} 场`}
                value={beat.title}
                disabled={disabled}
                placeholder="给这一场起个名字"
                onChange={(value) => updateBeat(beat.id, { title: value })}
              />
              <ProjectTextField
                label="类型（可留空）"
                ariaLabel={`第 ${index + 1} 场类型`}
                value={beat.beat_kind && beat.beat_kind !== 'scene' ? beatKindLabel(beat.beat_kind) : ''}
                disabled={disabled}
                placeholder="如回忆、转折、余韵"
                onChange={(value) => updateBeat(beat.id, { beat_kind: value || 'scene' })}
              />
            </div>
            <ProjectTextAreaField
              label="发生了什么"
              ariaLabel={`第 ${index + 1} 场行动`}
              value={beat.action ?? ''}
              rows={3}
              disabled={disabled}
              onChange={(action) => updateBeat(beat.id, { action })}
            />
            <ProjectTextAreaField
              label="有什么变化"
              ariaLabel={`第 ${index + 1} 场结果`}
              value={beat.outcome ?? ''}
              rows={2}
              disabled={disabled}
              onChange={(outcome) => updateBeat(beat.id, { outcome })}
            />
            <details>
              <summary className="cursor-pointer text-ui text-ink-2">人物、情绪与潜台词</summary>
              <div className="mt-3 grid gap-3 @md:grid-cols-2">
                {actors.length > 0 ? (
                  <ProjectSelect
                    label="主要人物"
                    ariaLabel={`第 ${index + 1} 场的主要人物`}
                    value={beat.active_entity_id ?? ''}
                    disabled={disabled}
                    options={[
                      { id: '', label: '不指定角色' },
                      ...actors.map((actor) => ({ id: actor.id, label: actor.name })),
                    ]}
                    onChange={(value) => updateBeat(beat.id, { active_entity_id: value || null })}
                  />
                ) : null}
                <ProjectTextAreaField
                  label="情绪"
                  ariaLabel={`第 ${index + 1} 场情绪`}
                  value={beat.emotion ?? ''}
                  rows={2}
                  disabled={disabled}
                  onChange={(emotion) => updateBeat(beat.id, { emotion })}
                />
                <ProjectTextAreaField
                  label="没说出口的话"
                  ariaLabel={`第 ${index + 1} 场潜台词`}
                  value={beat.subtext}
                  rows={2}
                  disabled={disabled}
                  onChange={(subtext) => updateBeat(beat.id, { subtext })}
                />
                <ProjectTextField
                  label="留下的悬念"
                  ariaLabel={`第 ${index + 1} 场留下的悬念`}
                  value={beat.hook_label ?? ''}
                  disabled={disabled}
                  onChange={(value) => updateBeat(beat.id, { hook_label: value })}
                />
              </div>
            </details>
            <div className="flex items-center justify-end gap-1">
              <Button
                size="xs"
                variant="quiet"
                disabled={disabled || index === 0}
                aria-label={`上移第 ${index + 1} 场`}
                onClick={() => moveBeat(index, -1)}
              >
                上移
              </Button>
              <Button
                size="xs"
                variant="quiet"
                disabled={disabled || index === sceneBeats.length - 1}
                aria-label={`下移第 ${index + 1} 场`}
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
                删除第 {index + 1} 场
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
