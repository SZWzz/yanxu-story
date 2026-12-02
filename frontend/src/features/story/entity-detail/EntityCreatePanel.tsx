import { Button } from '../../../components/ui/Button';
import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { EntityEditorFields } from '../EntityEditorFields';
import type { EntityTypeOption } from '../../../services/story';
import { storyEntityKindLabel } from '../storyLabels';

/**
 * 新建设定面板（2026-11-23 审计 P3-1）。
 *
 * 从 `EntityDetailPanel.tsx` 搬出来：它只吃受控字段与回调，
 * 与资料详情的编辑状态无关。
 */

export function EntityCreatePanel({
  entityTypes,
  kind,
  name,
  summary,
  busy,
  onKindChange,
  onNameChange,
  onSummaryChange,
  onCreate,
  onBack,
}: {
  entityTypes: EntityTypeOption[];
  kind: string;
  name: string;
  summary: string;
  busy: boolean;
  onKindChange: (value: string) => void;
  onNameChange: (value: string) => void;
  onSummaryChange: (value: string) => void;
  onCreate: () => void;
  onBack: () => void;
}) {
  return (
    <aside
      aria-label="新建设定"
      data-testid="story-entity-create"
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-control border border-line bg-inset p-3"
    >
      <header className="flex items-start gap-2 border-b border-line pb-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-title font-semibold">新建资料</h2>
          <p className="mt-1 text-ui text-ink-2">先填名称和简介；保存后可在同一张资料卡继续完善。</p>
        </div>
        <Button size="sm" variant="quiet" disabled={busy} onClick={onBack}>取消</Button>
      </header>
      <form
        className="min-h-0 flex-1 overflow-auto py-3"
        aria-label="新建资料表单"
        onSubmit={(event) => { event.preventDefault(); onCreate(); }}
      >
        <ProjectSelect
          label="资料类型"
          ariaLabel="资料类型"
          className="mb-3"
          value={kind}
          options={entityTypes.filter((type) => type.creation_mode === 'entity').map((type) => ({
            id: type.id, label: storyEntityKindLabel(type.id, type.label),
          }))}
          onChange={(nextKind) => onKindChange(nextKind ?? kind)}
        />
        <EntityEditorFields
          kind={kind}
          name={name}
          summary={summary}
          onNameChange={onNameChange}
          onSummaryChange={onSummaryChange}
        />
        <div className="mt-3 flex justify-end">
          <Button type="submit" disabled={!name.trim() || busy}>
            {busy ? '正在创建…' : '创建资料'}
          </Button>
        </div>
      </form>
    </aside>
  );
}
