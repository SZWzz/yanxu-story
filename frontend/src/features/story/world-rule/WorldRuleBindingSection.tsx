import { useEffect, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import {
  fetchEntities,
  fetchEntity,
  fetchWorldRuleOwner,
  patchWorldRuleOwner,
  type StoryEntityRow,
  type StoryWorldRuleOwner,
} from '../../../services/story';

type LoadState<T> = { kind: 'loading' } | { kind: 'ok'; value: T } | { kind: 'failed'; detail: string };
type WorldOption = { id: string; label: string };
const PAGE_SIZE = 50;

function resultMessage(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message ?? '服务器拒绝了这项修改。';
  if (result.kind === 'not-found') return '世界规则或世界已不存在，请重新读取。';
  if (result.kind === 'unauthorized') return '当前没有修改所属世界的权限。';
  if (result.kind === 'unknown-outcome') return '保存结果暂时无法确认，正在读取服务器最新归属…';
  return result.detail ?? '所属世界读取或保存失败。';
}

export function WorldRuleBindingSection({
  projectId,
  entity,
  onEntityReloaded,
}: {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
}) {
  const [owner, setOwner] = useState<LoadState<StoryWorldRuleOwner>>({ kind: 'loading' });
  const [worlds, setWorlds] = useState<LoadState<WorldOption[]>>({ kind: 'loading' });
  const [worldsHaveMore, setWorldsHaveMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [selectedWorldId, setSelectedWorldId] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setOwner({ kind: 'loading' });
    setWorlds({ kind: 'loading' });
    setError(null);
    void Promise.all([
      fetchWorldRuleOwner(projectId, entity.id),
      fetchEntities(projectId, { kind: 'world', status: 'active', limit: PAGE_SIZE, offset: 0 }),
    ]).then(([ownerResult, worldsResult]) => {
      if (!active) return;
      if (ownerResult.kind === 'ok') {
        setOwner({ kind: 'ok', value: ownerResult.owner });
        setSelectedWorldId(ownerResult.owner.owner_world_id ?? '');
      } else {
        setOwner({ kind: 'failed', detail: resultMessage(ownerResult) });
      }
      if (worldsResult.kind === 'ok') {
        const options = worldsResult.entities.map((world) => ({ id: world.id, label: world.name }));
        if (ownerResult.kind === 'ok' && ownerResult.owner.owner_world &&
          !options.some((world) => world.id === ownerResult.owner.owner_world_id)) {
          options.unshift({
            id: ownerResult.owner.owner_world.id,
            label: `${ownerResult.owner.owner_world.name}（已停用）`,
          });
        }
        setWorlds({ kind: 'ok', value: options });
        setWorldsHaveMore(worldsResult.hasMore === true);
      } else {
        setWorlds({ kind: 'failed', detail: resultMessage(worldsResult) });
      }
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : '读取所属世界时发生未知错误。');
    });
    return () => { active = false; };
  }, [projectId, entity.id, entity.revision_id]);

  const loadMoreWorlds = async () => {
    if (worlds.kind !== 'ok' || loadingMore || !worldsHaveMore) return;
    setLoadingMore(true);
    const result = await fetchEntities(projectId, {
      kind: 'world', status: 'active', limit: PAGE_SIZE, offset: worlds.value.length,
    });
    setLoadingMore(false);
    if (result.kind !== 'ok') {
      setError(resultMessage(result));
      return;
    }
    setWorlds((current) => current.kind === 'ok'
      ? { kind: 'ok', value: [
        ...current.value,
        ...result.entities
          .filter((world) => !current.value.some((item) => item.id === world.id))
          .map((world) => ({ id: world.id, label: world.name })),
      ] }
      : current);
    setWorldsHaveMore(result.hasMore === true);
  };

  const save = async () => {
    if (owner.kind !== 'ok' || saving) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    const result = await patchWorldRuleOwner(
      projectId,
      entity.id,
      selectedWorldId || null,
      owner.value.revision_id,
    );
    setSaving(false);
    if (result.kind === 'unknown-outcome') {
      setError(resultMessage(result));
      const reconciled = await fetchWorldRuleOwner(projectId, entity.id);
      if (reconciled.kind === 'ok') {
        setOwner({ kind: 'ok', value: reconciled.owner });
        setSelectedWorldId(reconciled.owner.owner_world_id ?? '');
        setError(null);
        setNotice('已读取服务器最新归属，请确认后再继续。');
      }
      return;
    }
    if (result.kind !== 'ok') {
      setError(resultMessage(result));
      return;
    }
    setOwner({ kind: 'ok', value: result.owner });
    const currentOwnerName = result.owner.owner_world?.name;
    setNotice(currentOwnerName ? `已绑定到「${currentOwnerName}」。` : '已解除所属世界。');
    const latestEntity = await fetchEntity(projectId, entity.id);
    if (latestEntity.kind === 'ok') onEntityReloaded(latestEntity.entity);
    else setError('归属已保存，但资料版本刷新失败；重新打开此资料可读取最新版本。');
  };

  const alreadySelected = owner.kind === 'ok' && selectedWorldId === (owner.value.owner_world_id ?? '');

  return (
    <section aria-labelledby="world-rule-owner-title" className="space-y-2 border-b border-line px-4 py-3">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-[180px] flex-1">
          <h3 id="world-rule-owner-title" className="text-[13px] font-medium text-ink">所属世界</h3>
          <p className="mt-1 text-[11px] text-ink-3">世界规则使用专属归属设置，不登记成普通关系。</p>
        </div>
        <div className="flex min-w-[220px] flex-1 items-end gap-2 sm:max-w-[430px]">
          <label className="min-w-0 flex-1 text-[11px] text-ink-3">
            绑定的世界
            <select
              aria-label="所属世界"
              className="mt-1 block w-full rounded-lg border border-line bg-inset px-2.5 py-2 text-[13px] text-ink"
              value={selectedWorldId}
              disabled={owner.kind !== 'ok' || worlds.kind !== 'ok' || saving}
              onChange={(event) => { setSelectedWorldId(event.target.value); setError(null); setNotice(null); }}
            >
              <option value="">暂不归属世界</option>
              {worlds.kind === 'ok' ? worlds.value.map((world) => (
                <option key={world.id} value={world.id}>{world.label}</option>
              )) : null}
            </select>
          </label>
          <Button
            size="sm"
            disabled={owner.kind !== 'ok' || worlds.kind !== 'ok' || alreadySelected || saving}
            onClick={() => void save()}
          >
            {saving ? '正在保存…' : '保存所属世界'}
          </Button>
        </div>
      </div>
      {owner.kind === 'loading' || worlds.kind === 'loading' ? <p role="status" className="text-[11px] text-ink-3">正在读取世界归属…</p> : null}
      {owner.kind === 'failed' ? <p role="alert" className="text-[12px] text-red">归属读取失败：{owner.detail}</p> : null}
      {worlds.kind === 'failed' ? <p role="alert" className="text-[12px] text-red">世界清单读取失败：{worlds.detail}</p> : null}
      {worlds.kind === 'ok' && worldsHaveMore ? (
        <Button size="xs" variant="quiet" disabled={loadingMore} onClick={() => void loadMoreWorlds()}>
          {loadingMore ? '正在读取…' : '加载更多世界'}
        </Button>
      ) : null}
      {worlds.kind === 'ok' && worlds.value.length === 0 ? <p className="text-[11px] text-ink-3">项目里还没有世界资料。</p> : null}
      {error ? <p role="alert" className="text-[12px] text-red">{error}</p> : null}
      {notice ? <p role="status" className="text-[12px] text-green">{notice}</p> : null}
    </section>
  );
}
