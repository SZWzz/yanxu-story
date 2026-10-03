import { useEffect, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import {
  fetchCharacterProfile,
  fetchEntity,
  patchCharacterProfile,
  type StoryCharacterProfile,
  type StoryEntityRow,
} from '../../../services/story';
import {
  CHARACTER_PROFILE_FIELDS,
  characterProfileFromDraft,
  characterProfileToDraft,
  emptyCharacterProfileDraft,
  sameCharacterProfileDraft,
  type CharacterProfileDraft,
} from './characterProfileFields';

type LoadState<T> = { kind: 'loading' } | { kind: 'ready'; value: T } | { kind: 'failed'; detail: string };

function resultMessage(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message ?? '服务器拒绝了这项修改。';
  if (result.kind === 'not-found') return '人物资料已不存在，请重新读取。';
  if (result.kind === 'unauthorized') return '当前没有修改人物设定的权限。';
  if (result.kind === 'unknown-outcome') return '保存结果暂时无法确认，正在读取服务器最新版本…';
  return result.detail ?? '人物设定读取或保存失败。';
}

export function CharacterProfileEditor({
  projectId,
  entity,
  onEntityReloaded,
}: {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
}) {
  const [loaded, setLoaded] = useState<LoadState<StoryCharacterProfile>>({ kind: 'loading' });
  const [draft, setDraft] = useState<CharacterProfileDraft>(emptyCharacterProfileDraft);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let active = true;
    setLoaded({ kind: 'loading' });
    setError(null);
    setNotice(null);
    void fetchCharacterProfile(projectId, entity.id).then((result) => {
      if (!active) return;
      if (result.kind === 'ok') {
        setLoaded({ kind: 'ready', value: result.profile });
        setDraft(characterProfileToDraft(result.profile.profile));
      } else {
        setLoaded({ kind: 'failed', detail: resultMessage(result) });
      }
    }).catch((reason: unknown) => {
      if (active) setLoaded({ kind: 'failed', detail: reason instanceof Error ? reason.message : '读取人物设定时发生未知错误。' });
    });
    return () => { active = false; };
  }, [projectId, entity.id, entity.revision_id, reloadToken]);

  const save = async () => {
    if (loaded.kind !== 'ready' || saving) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    const result = await patchCharacterProfile(
      projectId,
      entity.id,
      characterProfileFromDraft(draft),
      loaded.value.revision_id,
    );
    setSaving(false);
    if (result.kind === 'unknown-outcome') {
      setError(resultMessage(result));
      const reconciled = await fetchCharacterProfile(projectId, entity.id);
      if (reconciled.kind === 'ok') {
        setLoaded({ kind: 'ready', value: reconciled.profile });
        setNotice('已读取服务器最新版本；你的草稿仍保留，请核对后再保存。');
      }
      return;
    }
    if (result.kind !== 'ok') {
      setError(resultMessage(result));
      return;
    }
    setLoaded({ kind: 'ready', value: result.profile });
    setDraft(characterProfileToDraft(result.profile.profile));
    setNotice('人物设定已保存。');
    const latestEntity = await fetchEntity(projectId, entity.id);
    if (latestEntity.kind === 'ok') onEntityReloaded(latestEntity.entity);
    else setError('设定已保存，但人物版本刷新失败；重新打开此资料可读取最新版本。');
  };

  return (
    <section aria-labelledby="character-profile-title" className="space-y-2 border-b border-line px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="character-profile-title" className="text-[13px] font-medium text-ink">人物设定</h3>
          <p className="mt-1 text-[11px] text-ink-3">简介单独保留；这里逐步补充稳定设定，不记录剧情事实或人物认知。</p>
        </div>
        <Button
          size="sm"
          disabled={loaded.kind !== 'ready' || saving || (loaded.kind === 'ready' && sameCharacterProfileDraft(draft, loaded.value.profile))}
          onClick={() => void save()}
        >
          {saving ? '正在保存…' : '保存人物设定'}
        </Button>
      </div>
      <div className="grid min-w-0 grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2 2xl:grid-cols-3">
        {CHARACTER_PROFILE_FIELDS.map((field) => (
          <label key={field.id} className="min-w-0 text-[11px] text-ink-3">
            {field.label}
            <input
              aria-label={field.label}
              autoComplete="off"
              className="mt-1 block h-8 w-full min-w-0 rounded-md border border-line bg-inset px-2 text-[12px] text-ink placeholder:text-ink-3/70 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent"
              disabled={loaded.kind !== 'ready' || saving}
              maxLength={field.maxLength}
              placeholder={`补充${field.label}（可留空）`}
              value={draft[field.id]}
              onChange={(event) => {
                const value = event.target.value;
                setDraft((current) => ({ ...current, [field.id]: value }));
                setError(null);
                setNotice(null);
              }}
            />
          </label>
        ))}
      </div>
      {loaded.kind === 'loading' ? <p role="status" className="text-[11px] text-ink-3">正在读取人物设定…</p> : null}
      {loaded.kind === 'failed' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-[12px] text-red">人物设定读取失败：{loaded.detail}</p>
          <Button size="xs" variant="quiet" onClick={() => setReloadToken((value) => value + 1)}>重新读取</Button>
        </div>
      ) : null}
      {error ? <p role="alert" className="text-[12px] text-red">{error}</p> : null}
      {notice ? <p role="status" className="text-[12px] text-green">{notice}</p> : null}
    </section>
  );
}
