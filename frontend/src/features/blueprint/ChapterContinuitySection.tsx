import { useEffect, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import {
  CONTINUITY_TRANSITION_MODE_LABELS,
  continuitySourceKindLabel,
  continuityStatusLabel,
} from '../../lib/authorLabels';
import { fetchChapterSettlement } from './services';
import { SettlementProposal } from './SettlementProposal';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import type {
  BlueprintContinuity,
  BlueprintContinuityEntryState,
  BlueprintContinuityExitState,
  BlueprintContinuityStatus,
  BlueprintPredecessorHandoff,
  ChapterBlueprintContent,
  ChapterSettlementRecord,
} from './types';

const TRANSITION_OPTIONS = Object.entries(CONTINUITY_TRANSITION_MODE_LABELS).map(([id, label]) => ({
  id,
  label,
}));

function linesToList(value: string): string[] {
  return value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

function listToLines(items?: string[]): string {
  return Array.isArray(items) ? items.join('\n') : '';
}

function compactState<T extends BlueprintContinuityEntryState>(state: T): T | undefined {
  const hasAny = Object.values(state).some((value) =>
    Array.isArray(value) ? value.length > 0 : Boolean(String(value ?? '').trim()),
  );
  return hasAny ? state : undefined;
}

export function isStaleContinuityStatus(status?: BlueprintContinuityStatus | null): boolean {
  return status?.state === 'predecessor_changed' || status?.state === 'settlement_updated';
}

export function ChapterContinuitySection({
  projectId,
  chapterId,
  content,
  predecessorHandoff,
  continuityStatus,
  disabled,
  refreshToken,
  onOpenProposalLink,
  onChange,
}: {
  projectId?: string;
  chapterId?: string;
  content: ChapterBlueprintContent;
  predecessorHandoff?: BlueprintPredecessorHandoff | null;
  continuityStatus?: BlueprintContinuityStatus | null;
  disabled?: boolean;
  refreshToken?: number;
  onOpenProposalLink?: (link: string) => void;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
  const continuity: BlueprintContinuity = content.continuity ?? {};
  const entry: BlueprintContinuityEntryState = continuity.entry_state ?? {};
  const exit: BlueprintContinuityExitState = continuity.exit_state ?? {};
  const stale = isStaleContinuityStatus(continuityStatus);
  const [effectiveSettlement, setEffectiveSettlement] = useState<ChapterSettlementRecord | null>(null);
  const [version, notify] = useChapterWorkflowChanges(projectId ?? '', 'settlement', chapterId);
  useEffect(() => {
    setEffectiveSettlement(null);
    if (!projectId || !chapterId || typeof fetchChapterSettlement !== 'function') return;
    const controller = new AbortController();
    let active = true;
    void fetchChapterSettlement(projectId, chapterId, controller.signal)
      .then((result) => {
        if (!active || controller.signal.aborted) return;
        setEffectiveSettlement(result.kind === 'ok' ? result.value.effective_settlement : null);
      })
      .catch(() => {
        if (active && !controller.signal.aborted) setEffectiveSettlement(null);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [projectId, chapterId, refreshToken, version]);

  const updateContinuity = (patch: Partial<BlueprintContinuity>) => {
    const merged: BlueprintContinuity = {
      ...continuity,
      ...patch,
    };
    const nextEntry = merged.entry_state ? compactState(merged.entry_state) : undefined;
    const nextExit = merged.exit_state ? compactState(merged.exit_state) : undefined;
    const hasInherits = Boolean(
      merged.inherits_from?.chapter_id
        || merged.inherits_from?.blueprint_revision_id
        || merged.inherits_from?.settlement_id,
    );
    const mode = merged.transition_mode || 'direct';
    const note = merged.transition_note ?? '';

    if (!nextEntry && !nextExit && !hasInherits && mode === 'direct' && !note.trim()) {
      const rest = { ...content };
      delete rest.continuity;
      onChange(rest);
      return;
    }

    onChange({
      ...content,
      continuity: {
        transition_mode: mode,
        transition_note: note,
        ...(nextEntry ? { entry_state: nextEntry } : {}),
        ...(nextExit ? { exit_state: nextExit } : {}),
        ...(hasInherits ? { inherits_from: merged.inherits_from } : {}),
      },
    });
  };

  const syncFromPredecessor = () => {
    if (!predecessorHandoff?.exit_state || !predecessorHandoff.chapter_id) return;
    const upstream = predecessorHandoff.exit_state;
    updateContinuity({
      transition_mode: continuity.transition_mode || 'direct',
      inherits_from: {
        chapter_id: predecessorHandoff.chapter_id,
        blueprint_revision_id: predecessorHandoff.blueprint_revision_id,
        settlement_id: predecessorHandoff.settlement_id,
      },
      entry_state: {
        time_anchor: upstream.time_anchor ?? '',
        location: upstream.location ?? '',
        pov_knowledge: [...(upstream.pov_knowledge ?? [])],
        open_threads: [...(upstream.open_threads ?? [])],
        emotional_state: upstream.emotional_state ?? '',
      },
    });
  };

  return (
    <section
      aria-label="跨章承接"
      data-testid="chapter-continuity-section"
      className="grid gap-3 rounded-card border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="text-ui font-semibold text-ink">跨章承接</h4>
          {continuityStatus?.state ? (
            <span
              className={
                stale
                  ? 'rounded-full border border-orange/40 bg-surface px-2 py-0.5 text-meta font-medium text-orange'
                  : 'rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2'
              }
            >
              {continuityStatusLabel(continuityStatus.state)}
            </span>
          ) : null}
        </div>
        {predecessorHandoff?.available && predecessorHandoff.exit_state ? (
          <Button
            size="xs"
            variant="secondary"
            disabled={disabled}
            onClick={syncFromPredecessor}
          >
            沿用上一章结尾
          </Button>
        ) : null}
      </div>

      {stale && continuityStatus?.reason ? (
        <div
          role="alert"
          data-testid="continuity-stale-banner"
          className="rounded-control border border-orange/40 bg-surface px-3 py-2 text-meta text-orange"
        >
          {continuityStatus.reason}
        </div>
      ) : null}

      {projectId && chapterId && (
        <SettlementProposal
          key={JSON.stringify([projectId, chapterId, effectiveSettlement?.id])}
          projectId={projectId}
          chapterId={chapterId}
          record={effectiveSettlement}
          onStaged={() => notify('proposal')}
          disabled={disabled}
          onOpenProposalLink={onOpenProposalLink}
        />
      )}

      {!stale && continuityStatus?.warnings?.length ? (
        <ul className="grid gap-1 rounded-control border border-line bg-surface px-3 py-2 text-meta text-ink-2">
          {continuityStatus.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      ) : null}

      {predecessorHandoff?.available && predecessorHandoff.exit_state ? (
        <p className="text-meta text-ink-2">
          承接自{predecessorHandoff.chapter_title || '上一章'}（
          {continuitySourceKindLabel(predecessorHandoff.source_kind)}）
          {predecessorHandoff.exit_state.time_anchor ? ` · 时间：${predecessorHandoff.exit_state.time_anchor}` : ''}
          {predecessorHandoff.exit_state.location ? ` · 地点：${predecessorHandoff.exit_state.location}` : ''}
        </p>
      ) : null}

      <div className="grid gap-2 sm:grid-cols-2">
        <ProjectSelect
          label="过渡方式"
          ariaLabel="过渡方式"
          value={continuity.transition_mode || 'direct'}
          disabled={disabled}
          options={TRANSITION_OPTIONS}
          onChange={(value) => updateContinuity({ transition_mode: value || 'direct' })}
        />
        <ProjectTextField
          label="过渡说明"
          value={continuity.transition_note ?? ''}
          disabled={disabled}
          placeholder="例如：跳过雨夜赶路；切换至配角线"
          onChange={(value) => updateContinuity({ transition_note: value })}
        />
      </div>

      <div className="grid gap-2 rounded-control border border-line bg-surface p-2">
        <h5 className="text-meta font-medium text-ink-2">章首情况</h5>
        <div className="grid gap-2 sm:grid-cols-3">
          <ProjectTextField
            label="章首时间"
            value={entry.time_anchor ?? ''}
            disabled={disabled}
            placeholder="例如：雨夜三更"
            onChange={(value) => updateContinuity({ entry_state: { ...entry, time_anchor: value } })}
          />
          <ProjectTextField
            label="章首地点"
            value={entry.location ?? ''}
            disabled={disabled}
            placeholder="例如：渡口茶棚"
            onChange={(value) => updateContinuity({ entry_state: { ...entry, location: value } })}
          />
          <ProjectTextField
            label="章首情绪与关系"
            value={entry.emotional_state ?? ''}
            disabled={disabled}
            placeholder="例如：戒备未消"
            onChange={(value) => updateContinuity({ entry_state: { ...entry, emotional_state: value } })}
          />
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <ProjectTextAreaField
            label="章首视角人物知道的事（每行一条）"
            value={listToLines(entry.pov_knowledge)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ entry_state: { ...entry, pov_knowledge: linesToList(value) } })
            }
          />
          <ProjectTextAreaField
            label="承接未决线索（每行一条）"
            value={listToLines(entry.open_threads)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ entry_state: { ...entry, open_threads: linesToList(value) } })
            }
          />
        </div>
      </div>

      <div className="grid gap-2 rounded-control border border-line bg-surface p-2">
        <h5 className="text-meta font-medium text-ink-2">预计章末情况与悬念</h5>
        <div className="grid gap-2 sm:grid-cols-3">
          <ProjectTextField
            label="章末时间"
            value={exit.time_anchor ?? ''}
            disabled={disabled}
            placeholder="例如：破晓前"
            onChange={(value) => updateContinuity({ exit_state: { ...exit, time_anchor: value } })}
          />
          <ProjectTextField
            label="章末地点"
            value={exit.location ?? ''}
            disabled={disabled}
            placeholder="例如：城南码头"
            onChange={(value) => updateContinuity({ exit_state: { ...exit, location: value } })}
          />
          <ProjectTextField
            label="章末情绪与关系"
            value={exit.emotional_state ?? ''}
            disabled={disabled}
            placeholder="例如：决意追查"
            onChange={(value) => updateContinuity({ exit_state: { ...exit, emotional_state: value } })}
          />
        </div>
        <ProjectTextField
          label="章末钩子"
          value={exit.hook ?? ''}
          disabled={disabled}
          placeholder="例如：船底响起三声叩击"
          onChange={(value) => updateContinuity({ exit_state: { ...exit, hook: value } })}
        />
        <div className="grid gap-2 sm:grid-cols-2">
          <ProjectTextAreaField
            label="章末视角人物新得知的事（每行一条）"
            value={listToLines(exit.pov_knowledge)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ exit_state: { ...exit, pov_knowledge: linesToList(value) } })
            }
          />
          <ProjectTextAreaField
            label="章末遗留线索（每行一条）"
            value={listToLines(exit.open_threads)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ exit_state: { ...exit, open_threads: linesToList(value) } })
            }
          />
        </div>
      </div>
    </section>
  );
}
