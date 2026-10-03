import { useState } from 'react';

import { Button } from '../../../components/ui/Button';
import {
  createRelationType,
  deleteRelationType,
  fetchRelationTypes,
  patchRelationType,
  type StoryRelationTypeOption,
} from '../../../services/story';
import { storyEntityKindLabel } from '../storyLabels';

type Direction = 'directed' | 'symmetric';
type Draft = {
  label: string;
  aliasesText: string;
  direction: Direction;
  sourceKinds: string[];
  targetKinds: string[];
};

const EMPTY_DRAFT: Draft = {
  label: '', aliasesText: '', direction: 'directed', sourceKinds: [], targetKinds: [],
};
const ENTITY_KINDS = ['character', 'place', 'organization', 'world', 'world_rule'];

function outcomeMessage(outcome: { kind: string; message?: string; detail?: string }): string {
  if (outcome.kind === 'refused') return outcome.message ?? '服务器拒绝了这项修改。';
  if (outcome.kind === 'not-found') return '关系类型已经不存在，请刷新目录。';
  if (outcome.kind === 'unknown-outcome') return '保存结果暂时无法确认。请重新读取目录核对，不要重复提交。';
  if (outcome.kind === 'unauthorized') return '当前没有修改关系类型的权限。';
  return outcome.detail ?? '关系类型操作失败。';
}

function parseAliases(value: string): string[] {
  return [...new Set(value.split(/[\n,，、]/).map((alias) => alias.trim()).filter(Boolean))];
}

function KindChoices({
  label,
  selected,
  onChange,
}: {
  label: string;
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  return (
    <fieldset className="min-w-0 rounded-lg border border-line p-3">
      <legend className="px-1 text-[12px] font-medium text-ink-2">{label}</legend>
      <div className="grid grid-cols-2 gap-x-3 gap-y-2 sm:grid-cols-3">
        {ENTITY_KINDS.map((kind) => (
          <label key={kind} className="flex min-w-0 items-center gap-2 text-[12px] text-ink-2">
            <input
              type="checkbox"
              checked={selected.includes(kind)}
              onChange={(event) => onChange(event.target.checked
                ? [...selected, kind]
                : selected.filter((value) => value !== kind))}
            />
            <span className="truncate">{storyEntityKindLabel(kind)}</span>
          </label>
        ))}
      </div>
      <p className="mt-2 text-[11px] text-ink-3">留空表示不限制资料类型。</p>
    </fieldset>
  );
}

export function RelationTypeManager({
  projectId,
  types,
  onTypesChange,
}: {
  projectId: string;
  types: StoryRelationTypeOption[];
  onTypesChange: (types: StoryRelationTypeOption[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<StoryRelationTypeOption | null | undefined>(undefined);
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const replaceType = (next: StoryRelationTypeOption) => [
    ...types.filter((type) => type.id !== next.id), next,
  ].sort((left, right) => left.label.localeCompare(right.label, 'zh-CN'));

  const refreshCatalog = async (fallback: StoryRelationTypeOption[]) => {
    const refreshed = await fetchRelationTypes(projectId);
    if (refreshed.kind === 'ok') {
      onTypesChange(refreshed.types);
      return true;
    }
    onTypesChange(fallback);
    setError('修改已保存，但目录刷新失败。重新打开此窗口读取最新状态。');
    return false;
  };

  const openCreate = () => {
    setEditing(null);
    setDraft(EMPTY_DRAFT);
    setError(null);
    setNotice(null);
  };

  const openEdit = (type: StoryRelationTypeOption) => {
    setEditing(type);
    setDraft({
      label: type.label,
      aliasesText: (type.aliases ?? []).join('\n'),
      direction: type.direction === 'symmetric' ? 'symmetric' : 'directed',
      sourceKinds: type.source_kinds ?? [],
      targetKinds: type.target_kinds ?? [],
    });
    setError(null);
    setNotice(null);
  };

  const save = async () => {
    setError(null);
    setNotice(null);
    setSaving(true);
    const definition = {
      label: draft.label.trim(),
      aliases: parseAliases(draft.aliasesText),
      direction: draft.direction,
      source_kinds: draft.sourceKinds,
      target_kinds: draft.targetKinds,
    };
    const result = editing
      ? await patchRelationType(projectId, editing.id, {
        ...definition,
        expectedRevisionId: editing.revision_id ?? '',
      })
      : await createRelationType(projectId, definition);
    setSaving(false);
    if (result.kind !== 'ok') {
      setError(outcomeMessage(result));
      return;
    }
    setNotice(`关系类型「${result.relationType.label}」已保存。`);
    setEditing(undefined);
    await refreshCatalog(replaceType(result.relationType));
  };

  const toggleActive = async (type: StoryRelationTypeOption) => {
    if (!type.revision_id) return;
    setError(null);
    setNotice(null);
    const result = await patchRelationType(projectId, type.id, {
      active: type.active === false,
      expectedRevisionId: type.revision_id,
    });
    if (result.kind !== 'ok') {
      setError(outcomeMessage(result));
      return;
    }
    const stateText = result.relationType.active === false ? '已停用' : '已启用';
    setNotice(`关系类型「${result.relationType.label}」${stateText}。`);
    await refreshCatalog(replaceType(result.relationType));
  };

  const removeType = async (type: StoryRelationTypeOption) => {
    if (!type.revision_id) return;
    setError(null);
    setNotice(null);
    const result = await deleteRelationType(projectId, type.id, type.revision_id);
    if (result.kind !== 'ok') {
      setError(outcomeMessage(result));
      setPendingDeleteId(null);
      return;
    }
    setPendingDeleteId(null);
    setNotice(`关系类型「${type.label}」已删除。`);
    await refreshCatalog(types.filter((item) => item.id !== type.id));
  };

  return (
    <>
      <Button size="xs" variant="quiet" aria-haspopup="dialog" onClick={() => { setError(null); setOpen(true); }}>
        管理关系类型
      </Button>
      {open ? (
        <div className="fixed inset-0 z-[70] grid place-items-center bg-black/35 p-4" onMouseDown={(event) => {
          if (event.target === event.currentTarget && !saving) setOpen(false);
        }}>
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="relation-type-manager-title"
            className="flex max-h-[min(88vh,760px)] w-full max-w-[720px] flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-xl"
          >
            <header className="flex items-center gap-3 border-b border-line px-5 py-4">
              <div className="min-w-0 flex-1">
                <h2 id="relation-type-manager-title" className="text-base font-semibold text-ink">关系类型</h2>
                <p className="mt-1 text-[12px] text-ink-3">只影响当前项目。停用类型仍保留已有关系记录。</p>
              </div>
              <Button size="xs" variant="quiet" onClick={() => setOpen(false)}>关闭</Button>
            </header>
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5">
              <div className="flex items-center gap-2">
                <h3 className="min-w-0 flex-1 text-[13px] font-medium text-ink">自定义类型</h3>
                <Button size="xs" onClick={openCreate}>新增关系类型</Button>
              </div>
              {types.filter((type) => type.custom).length ? (
                <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line">
                  {types.filter((type) => type.custom).map((type) => (
                    <li key={type.id} className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                      <div className="min-w-[160px] flex-1">
                        <p className="text-[13px] font-medium text-ink">{type.label}</p>
                        <p className="mt-0.5 text-[11px] text-ink-3">
                          {type.direction === 'symmetric' ? '双向' : '有向'} · {type.active === false ? '已停用' : '使用中'}
                          {type.aliases?.length ? ` · 别名：${type.aliases.join('、')}` : ''}
                        </p>
                      </div>
                      <Button size="xs" variant="quiet" aria-label={`编辑 ${type.label}`} onClick={() => openEdit(type)}>编辑</Button>
                      <Button size="xs" variant="quiet" onClick={() => void toggleActive(type)}>
                        {type.active === false ? '启用' : '停用'}
                      </Button>
                      {pendingDeleteId === type.id ? (
                        <>
                          <Button size="xs" variant="danger" onClick={() => void removeType(type)}>确认删除</Button>
                          <Button size="xs" variant="quiet" onClick={() => setPendingDeleteId(null)}>保留</Button>
                        </>
                      ) : (
                        <Button size="xs" variant="quiet" onClick={() => setPendingDeleteId(type.id)}>删除</Button>
                      )}
                    </li>
                  ))}
                </ul>
              ) : <p className="rounded-lg border border-dashed border-line px-3 py-5 text-center text-[12px] text-ink-3">还没有自定义关系类型。</p>}
              <p className="text-[11px] leading-5 text-ink-3">内置关系类型保持可用，不能在这里改名或删除。已被关系使用的自定义类型不能删除；需要停止新建关系时请停用。</p>

              {editing !== undefined ? (
                <section aria-label={editing ? `编辑 ${editing.label}` : '新增关系类型'} className="space-y-3 rounded-xl border border-line bg-canvas p-4">
                  <h3 className="text-[13px] font-medium text-ink">{editing ? '编辑关系类型' : '新增关系类型'}</h3>
                  <label className="block text-[12px] text-ink-2">
                    类型名称
                    <input
                      aria-label="类型名称"
                      className="mt-1 block w-full rounded-lg border border-line bg-surface px-3 py-2 text-[13px] text-ink outline-none focus:border-accent"
                      value={draft.label}
                      maxLength={80}
                      onChange={(event) => setDraft((current) => ({ ...current, label: event.target.value }))}
                    />
                  </label>
                  <label className="block text-[12px] text-ink-2">
                    别名
                    <textarea
                      aria-label="别名"
                      className="mt-1 block min-h-16 w-full resize-y rounded-lg border border-line bg-surface px-3 py-2 text-[13px] text-ink outline-none focus:border-accent"
                      placeholder="每行一个，也可以用逗号分隔"
                      value={draft.aliasesText}
                      onChange={(event) => setDraft((current) => ({ ...current, aliasesText: event.target.value }))}
                    />
                  </label>
                  <label className="block max-w-[280px] text-[12px] text-ink-2">
                    关系方向
                    <select
                      aria-label="关系方向"
                      className="mt-1 block w-full rounded-lg border border-line bg-surface px-3 py-2 text-[13px] text-ink"
                      value={draft.direction}
                      onChange={(event) => setDraft((current) => ({ ...current, direction: event.target.value as Direction }))}
                    >
                      <option value="directed">有向（起点指向终点）</option>
                      <option value="symmetric">双向（两端对等）</option>
                    </select>
                  </label>
                  <div className="grid gap-3 md:grid-cols-2">
                    <KindChoices label="允许起点资料类型" selected={draft.sourceKinds} onChange={(sourceKinds) => setDraft((current) => ({ ...current, sourceKinds }))} />
                    <KindChoices label="允许终点资料类型" selected={draft.targetKinds} onChange={(targetKinds) => setDraft((current) => ({ ...current, targetKinds }))} />
                  </div>
                  {error ? <p role="alert" className="text-[12px] text-red">{error}</p> : null}
                  <div className="flex flex-wrap items-center gap-2">
                    <Button size="sm" disabled={!draft.label.trim() || saving} onClick={() => void save()}>
                      {saving ? '正在保存…' : '保存类型'}
                    </Button>
                    <Button size="sm" variant="ghost" disabled={saving} onClick={() => { setEditing(undefined); setError(null); }}>取消</Button>
                  </div>
                </section>
              ) : null}
              {error && editing === undefined ? <p role="alert" className="rounded-lg border border-red/30 bg-red/5 p-3 text-[12px] text-red">{error}</p> : null}
              {notice ? <p role="status" className="text-[12px] text-green">{notice}</p> : null}
            </div>
          </section>
        </div>
      ) : null}
    </>
  );
}
