import { authorErrorDetail } from '../../../lib/authorLabels';
import { useCallback, useEffect, useState } from 'react';
import { Checkbox } from '@heroui/react';

import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { Button } from '../../../components/ui/Button';
import {
  createMaterialEntry,
  createMaterialType,
  fetchMaterialTypes,
  patchMaterialType,
  type MaterialType,
} from '../../../services/storyMaterials';
import { MaterialTypeEditor } from './MaterialTypeEditor';

import '../material-management-heroui.css';

/** 派生一个自定义类型时可以显式选的“基于预设”：不选就是普通资料。 */
export const MATERIAL_BASE_KIND_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'generic', label: '普通资料（默认）' },
  { value: 'character', label: '人物' },
  { value: 'place', label: '地点' },
  { value: 'organization', label: '组织' },
  { value: 'faction', label: '势力' },
  { value: 'object', label: '物件' },
  { value: 'world', label: '世界' },
  { value: 'world_rule', label: '世界规则' },
  { value: 'term', label: '术语' },
];

/**
 * 类型管理（AM15）。
 *
 * 作者路径只有两件常做的事：**新建**（只填一个名字就够）与**改名/停用**。
 * 分类来自服务端的类型目录投影（含预设），所以这里没有任何“八类 switch”；
 * 预设类型在本面板里只能看，不能改名或停用。
 */
export function MaterialTypeManager({
  projectId,
  onChanged,
  onClose,
  onCreated,
}: {
  projectId: string;
  onChanged?: () => void;
  onClose?: () => void;
  /** 用某个类型建好条目之后：容器负责打开它（这里不猜导航）。 */
  onCreated?: (entityId: string) => void;
}) {
  const [types, setTypes] = useState<MaterialType[]>([]);
  const [includeInactive, setIncludeInactive] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState<{ baseKind: string } | null>(null);
  const [renaming, setRenaming] = useState<MaterialType | null>(null);
  /** 正在用哪个类型新建条目（只填名字就够）。 */
  const [creatingEntryWith, setCreatingEntryWith] = useState<MaterialType | null>(null);
  const [entryName, setEntryName] = useState('');
  const [entryNotice, setEntryNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const result = await fetchMaterialTypes(projectId, { includeInactive });
    setLoading(false);
    if (result.kind === 'ok') {
      setTypes(result.value);
      return;
    }
    setTypes([]);
    setError(result.kind === 'failed' ? authorErrorDetail(result.detail) : result.kind);
  }, [projectId, includeInactive]);

  useEffect(() => {
    void load();
  }, [load]);

  const customTypes = types.filter((row) => !row.is_builtin);
  const builtinTypes = types.filter((row) => row.is_builtin);

  /** 用作者类型建条目：服务端负责“实体 + 绑定”同事务，这里只做界面与反馈。 */
  const createEntry = async (row: MaterialType) => {
    const name = entryName.trim();
    if (!name) return;
    setBusy(`entry:${row.id}`);
    setEntryNotice(null);
    const result = await createMaterialEntry(projectId, row.id, name);
    setBusy(null);
    if (result.kind === 'ok') {
      setCreatingEntryWith(null);
      setEntryName('');
      setEntryNotice(`已新建「${name}」（${row.label}）。`);
      await load();
      onChanged?.();
      onCreated?.(result.value.id);
      return;
    }
    if (result.kind === 'refused') {
      setEntryNotice(result.code === 'type_inactive' ? '这个类型已停用，不能再新建条目。' : result.message);
      return;
    }
    setEntryNotice('资料没有建成（名字或类型有问题）。');
  };

  const rename = async (
    row: MaterialType,
    label: string,
    visuals: { icon: string | null; color_token: string | null } = { icon: row.icon, color_token: row.color_token },
  ) => {
    setBusy(row.id);
    const result = await patchMaterialType(
      projectId,
      row.id,
      { label, icon: visuals.icon, color_token: visuals.color_token },
      row.revision_id,
    );
    setBusy(null);
    if (result.kind === 'ok') {
      setRenaming(null);
      await load();
      onChanged?.();
      return;
    }
    return result.kind === 'refused' ? result.message : '改名没能保存。';
  };

  const setActive = async (row: MaterialType, active: boolean) => {
    setBusy(row.id);
    const result = await patchMaterialType(projectId, row.id, { active }, row.revision_id);
    setBusy(null);
    if (result.kind === 'ok') {
      await load();
      onChanged?.();
      return;
    }
    setError(result.kind === 'refused' ? result.message : '停用/启用没能保存。');
  };

  return (
    <section aria-label="类型管理" data-testid="material-type-manager" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-ui font-medium text-ink-2">资料类型</h3>
        <div className="flex items-center gap-2">
          <Checkbox
            isSelected={includeInactive}
            onChange={setIncludeInactive}
            className="text-meta text-ink-3"
          >
            <Checkbox.Content className="items-center gap-1">
              <Checkbox.Control className="size-3.5 rounded-chip">
                <Checkbox.Indicator />
              </Checkbox.Control>
              显示停用的
            </Checkbox.Content>
          </Checkbox>
          {onClose ? (
            <Button size="xs" variant="quiet" onClick={onClose}>收起类型管理</Button>
          ) : null}
          <Button size="xs" onClick={() => setCreating({ baseKind: 'generic' })}>新建类型</Button>
        </div>
      </div>

      {loading ? <p role="status" className="text-meta text-ink-3">正在读取资料类型…</p> : null}
      {error ? <p role="alert" className="text-ui text-red">{error}</p> : null}
      {entryNotice ? <p role="status" className="text-ui text-ink-2">{entryNotice}</p> : null}

      {creating ? (
        <MaterialTypeEditor
          baseKindOptions={MATERIAL_BASE_KIND_OPTIONS}
          initialBaseKind={creating.baseKind}
          onSave={async (label, baseKind) => {
            const result = await createMaterialType(projectId, label, baseKind);
            if (result.kind === 'ok') {
              setCreating(null);
              await load();
              onChanged?.();
              return null;
            }
            if (result.kind === 'refused') {
              return result.code === 'type_name_taken' ? '这个名字已经用过了。' : result.message;
            }
            return result.kind === 'failed' && result.detail === 'network'
              ? '网络不通，类型没有保存。'
              : '类型没有保存。';
          }}
          onCancel={() => setCreating(null)}
        />
      ) : null}

      {renaming ? (
        <MaterialTypeEditor
          baseKindOptions={MATERIAL_BASE_KIND_OPTIONS}
          initialLabel={renaming.label}
          initialBaseKind={renaming.base_kind}
          lockBaseKind
          saveLabel="保存类型"
          showVisuals
          initialIcon={renaming.icon}
          initialColorToken={renaming.color_token}
          onSave={async (label, _baseKind, visuals) => rename(renaming, label, visuals)}
          onCancel={() => setRenaming(null)}
        />
      ) : null}

      {creatingEntryWith ? (
        <div className="flex flex-wrap items-end gap-1 rounded-chip border border-line bg-inset px-2 py-2" data-testid="material-entry-creator">
          <ProjectTextField
            label={`用「${creatingEntryWith.label}」新建资料`}
            ariaLabel="资料名称"
            autoFocus
            className="w-40"
            inputClassName="h-7 rounded-chip border border-line bg-surface px-1.5 text-ui"
            value={entryName}
            onChange={(value) => {
              setEntryName(value);
              setEntryNotice(null);
            }}
          />
          <Button
            size="xs"
            disabled={busy === `entry:${creatingEntryWith.id}` || !entryName.trim()}
            onClick={() => void createEntry(creatingEntryWith)}
          >
            新建资料
          </Button>
          <Button
            size="xs"
            variant="quiet"
            onClick={() => {
              setCreatingEntryWith(null);
              setEntryName('');
            }}
          >
            取消新建资料
          </Button>
        </div>
      ) : null}

      <div className="space-y-1">
        <ul className="space-y-1" data-testid="material-type-list">
          {customTypes.map((row) => (
            <li key={row.id} className="flex flex-wrap items-center gap-1" data-testid="material-type-row">
              <span className="text-ui text-ink">{row.label}</span>
              <span className="text-meta text-ink-3">
                {MATERIAL_BASE_KIND_OPTIONS.find((option) => option.value === row.base_kind)?.label ?? row.base_kind}
              </span>
              {row.active ? null : <span className="rounded-chip bg-inset px-1.5 text-meta text-ink-3">已停用</span>}
              <Button
                size="xs"
                variant="quiet"
                disabled={busy === row.id}
                onClick={() => setRenaming(row)}
              >
                {`改名${row.label}`}
              </Button>
              <Button
                size="xs"
                variant="quiet"
                disabled={busy === row.id}
                onClick={() => void setActive(row, !row.active)}
              >
                {row.active ? `停用${row.label}` : `启用${row.label}`}
              </Button>
              {row.active ? (
                <Button
                  size="xs"
                  variant="quiet"
                  disabled={busy === row.id}
                  onClick={() => {
                    setCreatingEntryWith(row);
                    setEntryName('');
                    setEntryNotice(null);
                  }}
                >
                  {`用${row.label}新建资料`}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
        <p className="text-meta text-ink-3">
          预设类型（{builtinTypes.length} 类）由应用提供，不能改名或停用：
          {' '}
          {builtinTypes.map((row) => row.label).join('、')}
        </p>
      </div>
    </section>
  );
}
