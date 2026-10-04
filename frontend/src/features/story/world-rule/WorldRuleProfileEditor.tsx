import { useEffect, useRef, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import {
  fetchEntity,
  fetchWorldRuleProfile,
  patchWorldRuleProfile,
  type StoryEntityRow,
  type StoryWorldRuleProfile,
} from '../../../services/story';
import {
  WORLD_RULE_PROFILE_FIELDS,
  sameWorldRuleProfileDraft,
  worldRuleProfileFromDraft,
  worldRuleProfileToDraft,
  type WorldRuleProfileDraft,
} from './worldRuleProfileFields';

type LoadState<T> = { kind: 'loading' } | { kind: 'ready'; value: T } | { kind: 'failed'; detail: string };

function resultMessage(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message ?? '服务器拒绝了这项修改。';
  if (result.kind === 'not-found') return '世界规则已不存在，请重新读取。';
  if (result.kind === 'unauthorized') return '当前没有修改规则设定的权限。';
  if (result.kind === 'unknown-outcome') return '保存结果暂时无法确认，正在读取服务器最新版本…';
  return result.detail ?? '规则设定读取或保存失败。';
}

export function WorldRuleProfileEditor({
  projectId,
  entity,
  onEntityReloaded,
}: {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
}) {
  const [loaded, setLoaded] = useState<LoadState<StoryWorldRuleProfile>>({ kind: 'loading' });
  const [draft, setDraft] = useState<WorldRuleProfileDraft>(worldRuleProfileToDraft({}));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [conflictProfile, setConflictProfile] = useState<StoryWorldRuleProfile | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const loadedRef = useRef(loaded);
  const draftRef = useRef(draft);
  const loadedIdentityRef = useRef({ projectId, entityId: entity.id });

  const updateLoaded = (next: LoadState<StoryWorldRuleProfile>) => {
    loadedRef.current = next;
    if (next.kind === 'ready') loadedIdentityRef.current = { projectId, entityId: entity.id };
    setLoaded(next);
  };

  const updateDraft = (next: WorldRuleProfileDraft) => {
    draftRef.current = next;
    setDraft(next);
  };

  useEffect(() => {
    let active = true;
    const previous = loadedRef.current;
    const sameEntity = previous.kind === 'ready'
      && loadedIdentityRef.current.projectId === projectId
      && loadedIdentityRef.current.entityId === entity.id
      && previous.value.entity_id === entity.id;
    const preserveDraft = sameEntity
      && !sameWorldRuleProfileDraft(draftRef.current, previous.value.profile);
    if (!sameEntity) {
      updateLoaded({ kind: 'loading' });
      updateDraft(worldRuleProfileToDraft({}));
    } else if (!preserveDraft) {
      updateLoaded({ kind: 'loading' });
    }
    setError(null);
    setNotice(null);
    setConflictProfile(null);
    void fetchWorldRuleProfile(projectId, entity.id).then((result) => {
      if (!active) return;
      if (result.kind === 'ok') {
        if (preserveDraft && previous.kind === 'ready') {
          const remoteMatchesBaseline = sameWorldRuleProfileDraft(
            worldRuleProfileToDraft(previous.value.profile),
            result.profile.profile,
          );
          if (remoteMatchesBaseline) {
            updateLoaded({ kind: 'ready', value: result.profile });
            setNotice('资料版本已更新；未保存的规则设定草稿已保留。');
          } else {
            setConflictProfile(result.profile);
            setError('资料版本已变化；未保存草稿已保留，保存时会检测版本冲突。');
          }
          return;
        }
        updateLoaded({ kind: 'ready', value: result.profile });
        updateDraft(worldRuleProfileToDraft(result.profile.profile));
      } else {
        if (preserveDraft) setError(resultMessage(result));
        else updateLoaded({ kind: 'failed', detail: resultMessage(result) });
      }
    }).catch((reason: unknown) => {
      if (!active) return;
      const detail = reason instanceof Error ? reason.message : '读取规则设定时发生未知错误。';
      if (preserveDraft) setError(`读取最新版本失败；未保存草稿仍保留：${detail}`);
      else updateLoaded({ kind: 'failed', detail });
    });
    return () => { active = false; };
  }, [projectId, entity.id, entity.revision_id, reloadToken]);

  const save = async () => {
    if (loaded.kind !== 'ready' || saving) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    const result = await patchWorldRuleProfile(
      projectId,
      entity.id,
      worldRuleProfileFromDraft(draft),
      loaded.value.revision_id,
    );
    setSaving(false);
    if (result.kind === 'unknown-outcome') {
      setError(resultMessage(result));
      const reconciled = await fetchWorldRuleProfile(projectId, entity.id);
      if (reconciled.kind === 'ok') {
        updateLoaded({ kind: 'ready', value: reconciled.profile });
        setConflictProfile(null);
        setNotice('已读取服务器最新版本；你的草稿仍保留，请核对后再保存。');
      }
      return;
    }
    if (result.kind !== 'ok') {
      setError(resultMessage(result));
      if (result.kind === 'refused' && result.code === 'revision_conflict') {
        const latest = await fetchWorldRuleProfile(projectId, entity.id);
        if (latest.kind === 'ok') setConflictProfile(latest.profile);
      }
      return;
    }
    updateLoaded({ kind: 'ready', value: result.profile });
    updateDraft(worldRuleProfileToDraft(result.profile.profile));
    setConflictProfile(null);
    setNotice('规则设定已保存。');
    const latestEntity = await fetchEntity(projectId, entity.id);
    if (latestEntity.kind === 'ok') onEntityReloaded(latestEntity.entity);
    else setError('规则设定已保存，但资料版本刷新失败；重新打开此资料可读取最新版本。');
  };

  return (
    <section aria-labelledby="world-rule-profile-title" className="space-y-3 border-b border-line px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="world-rule-profile-title" className="text-[13px] font-medium text-ink">规则设定</h3>
          <p className="mt-1 max-w-prose text-[11px] text-ink-3">
            记录规则自身的范围、条件、效果与例外；故事时点和人物认知在各自模块维护。
          </p>
        </div>
        <Button
          size="sm"
          disabled={loaded.kind !== 'ready' || saving || (loaded.kind === 'ready' && sameWorldRuleProfileDraft(draft, loaded.value.profile))}
          onClick={() => void save()}
        >
          {saving ? '正在保存…' : '保存规则设定'}
        </Button>
      </div>
      <div className="grid min-w-0 grid-cols-1 gap-x-3 gap-y-3 lg:grid-cols-2">
        {WORLD_RULE_PROFILE_FIELDS.map((field) => (
          <label key={field.id} className="min-w-0 text-[11px] text-ink-3">
            {field.label}
            <textarea
              aria-label={field.label}
              autoComplete="off"
              className="mt-1 block min-h-16 w-full resize-y rounded-md border border-line bg-inset px-2 py-1.5 text-[12px] leading-5 text-ink placeholder:text-ink-3/70 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent"
              disabled={loaded.kind !== 'ready' || saving}
              maxLength={field.maxLength}
              placeholder={field.placeholder}
              value={draft[field.id]}
              onChange={(event) => {
                const value = event.target.value;
                updateDraft({ ...draftRef.current, [field.id]: value });
                setError(null);
                setNotice(null);
              }}
            />
            <span className="mt-0.5 block text-right text-[10px] text-ink-3/80">
              {draft[field.id].length}/{field.maxLength}
            </span>
          </label>
        ))}
      </div>
      {loaded.kind === 'loading' ? <p role="status" className="text-[11px] text-ink-3">正在读取规则设定…</p> : null}
      {loaded.kind === 'failed' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-[12px] text-red">规则设定读取失败：{loaded.detail}</p>
          <Button size="xs" variant="quiet" onClick={() => setReloadToken((value) => value + 1)}>重新读取</Button>
        </div>
      ) : null}
      {error ? <p role="alert" className="text-[12px] text-red">{error}</p> : null}
      {conflictProfile ? (
        <Button
          size="xs"
          variant="quiet"
          onClick={() => {
            updateLoaded({ kind: 'ready', value: conflictProfile });
            setConflictProfile(null);
            setError(null);
            setNotice('已使用服务器最新版本作为保存基线；未保存草稿已保留。');
          }}
        >
          使用最新版本并保留草稿
        </Button>
      ) : null}
      {notice ? <p role="status" className="text-[12px] text-green">{notice}</p> : null}
    </section>
  );
}
