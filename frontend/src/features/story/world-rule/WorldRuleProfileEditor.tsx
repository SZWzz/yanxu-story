import { authorErrorDetail } from '../../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import { focusMaterialEditor, useMaterialEditAction } from '../material-editing/materialEditActions';

import { ProjectTextAreaField } from '../../../components/forms/ProjectTextAreaField';
import { Button } from '../../../components/ui/Button';
import {
  fetchEntity,
  fetchWorldRuleProfile,
  patchWorldRuleProfile,
  type StoryEntityRow,
  type StoryWorldRuleProfile,
} from '../../../services/story';
import { presentFilledFields } from '../material-library/materialPresentation';
import { PROFILE_SECTION_ID, StructuredProfileReadView } from '../profile/StructuredProfileEditor';
import {
  useMaterialEditSection,
  type MaterialKeepOutcome,
  type MaterialSaveOutcome,
} from '../material-editing/materialEditCoordinator';
import {
  discardDraft as removeStoredDraft,
  loadDraft,
  saveDraft,
  type MaterialDraft,
} from '../material-editing/materialDrafts';
import {
  WORLD_RULE_PROFILE_FIELDS,
  sameWorldRuleProfileDraft,
  worldRuleProfileFromDraft,
  worldRuleProfileToDraft,
  type WorldRuleProfileDraft,
} from './worldRuleProfileFields';

type LoadState<T> = { kind: 'loading' } | { kind: 'ready'; value: T } | { kind: 'failed'; detail: string };

/** 只有作者「保留草稿」过的那几份输入才会落盘，恢复时也只认自己声明过的字段。 */
function storableWorldRuleDraft(stored: MaterialDraft): WorldRuleProfileDraft {
  const draft = worldRuleProfileToDraft({});
  for (const field of WORLD_RULE_PROFILE_FIELDS) {
    const value = stored.payload[field.id];
    if (typeof value === 'string') draft[field.id] = value;
  }
  return draft;
}

function resultMessage(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message ?? '无法保存这次修改，请检查内容和权限。';
  if (result.kind === 'not-found') return '世界规则已不存在，请重新读取。';
  if (result.kind === 'unauthorized') return '当前没有修改规则设定的权限。';
  if (result.kind === 'unknown-outcome') return '保存结果暂时无法确认，正在读取最新保存的版本…';
  return authorErrorDetail(result.detail ?? '规则设定读取或保存失败。');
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
  const [mode, setMode] = useState<'read' | 'edit'>('read');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [conflictProfile, setConflictProfile] = useState<StoryWorldRuleProfile | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const loadedRef = useRef(loaded);
  const draftRef = useRef(draft);
  const loadedIdentityRef = useRef({ projectId, entityId: entity.id });

  const updateLoaded = useCallback((next: LoadState<StoryWorldRuleProfile>) => {
    loadedRef.current = next;
    if (next.kind === 'ready') loadedIdentityRef.current = { projectId, entityId: entity.id };
    setLoaded(next);
  }, [projectId, entity.id]);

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
      // 换了一条规则就回到阅读态；同一条规则保存/刷新后留在编辑态。
      setMode('read');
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
        const stored = loadDraft(projectId, entity.id, PROFILE_SECTION_ID);
        if (stored === null) {
          updateDraft(worldRuleProfileToDraft(result.profile.profile));
        } else {
          updateDraft(storableWorldRuleDraft(stored));
          setMode('edit');
          if (stored.baseRevision === result.profile.revision_id) {
            setNotice('已恢复上次保留的规则设定草稿；确认后再保存。');
          } else {
            setConflictProfile(result.profile);
            setError('资料版本已变化；保留的草稿仍可编辑，保存时会检测版本冲突。');
          }
        }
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
  }, [projectId, entity.id, entity.revision_id, updateLoaded, reloadToken]);

  const save = async (): Promise<MaterialSaveOutcome> => {
    if (loaded.kind !== 'ready' || saving) return 'failed';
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
        setNotice('已读取最新保存的版本；你的草稿仍保留，请核对后再保存。');
      }
      return 'unknown';
    }
    if (result.kind !== 'ok') {
      setError(resultMessage(result));
      if (result.kind === 'refused' && result.code === 'revision_conflict') {
        const latest = await fetchWorldRuleProfile(projectId, entity.id);
        if (latest.kind === 'ok') setConflictProfile(latest.profile);
      }
      return 'failed';
    }
    updateLoaded({ kind: 'ready', value: result.profile });
    updateDraft(worldRuleProfileToDraft(result.profile.profile));
    setConflictProfile(null);
    setNotice('规则设定已保存。');
    removeStoredDraft(projectId, entity.id, PROFILE_SECTION_ID);
    const latestEntity = await fetchEntity(projectId, entity.id);
    if (latestEntity.kind === 'ok') onEntityReloaded(latestEntity.entity);
    else setError('规则设定已保存，但资料版本刷新失败；重新打开此资料可读取最新版本。');
    return 'saved';
  };

  /** 协调器要这一区把输入留成草稿时用；留不下就如实说。 */
  const keepDraftAsStored = (): MaterialKeepOutcome => {
    if (loaded.kind !== 'ready') return 'failed';
    const result = saveDraft(projectId, entity.id, PROFILE_SECTION_ID, {
      baseRevision: loaded.value.revision_id,
      payload: worldRuleProfileFromDraft(draftRef.current),
    });
    if (result.kind === 'too-large') return 'too-large';
    if (result.kind === 'too-many') return 'too-many';
    setNotice('未保存的规则设定已保留为草稿，下次打开这条资料会恢复。');
    setMode('read');
    return 'kept';
  };

  const sectionDirty = mode === 'edit' && loaded.kind === 'ready'
    && !sameWorldRuleProfileDraft(draftRef.current, loaded.value.profile);
  const section = useMaterialEditSection({
    projectId,
    entityId: entity.id,
    sectionId: PROFILE_SECTION_ID,
    dirty: sectionDirty,
    save: () => save(),
    keep: () => keepDraftAsStored(),
    discard: () => {
      removeStoredDraft(projectId, entity.id, PROFILE_SECTION_ID);
      if (loaded.kind === 'ready') updateDraft(worldRuleProfileToDraft(loaded.value.profile));
      setError(null);
      setNotice(null);
      setMode('read');
    },
  });

  /** 进编辑态前先过协调器；没被挡住的常见路径保持同步。 */
  const editorRef = useRef<HTMLElement>(null);
  const beginEdit = (focus = false) => {
    const enter = () => {
      setMode('edit');
      if (focus) focusMaterialEditor(editorRef.current);
    };
    const claim = section.enter();
    if (typeof claim === 'string') {
      if (claim !== 'blocked') enter();
      return;
    }
    void claim.then((resolved) => {
      if (resolved !== 'blocked') enter();
    });
  };
  useMaterialEditAction('profile', () => beginEdit(true), loaded.kind === 'ready' && !saving);

  const hasFilledFields = loaded.kind === 'ready'
    && presentFilledFields(WORLD_RULE_PROFILE_FIELDS, loaded.value.profile).length > 0;

  const cancelEdit = () => {
    if (loaded.kind === 'ready') updateDraft(worldRuleProfileToDraft(loaded.value.profile));
    setError(null);
    setNotice(null);
    setMode('read');
    section.leave();
  };

  return (
    <section ref={editorRef} aria-labelledby="world-rule-profile-title" className="space-y-2 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="world-rule-profile-title" className="text-ui font-medium text-ink">规则设定</h3>
          {mode === 'edit' ? <p className="mt-1 max-w-prose text-meta text-ink-3">
            记录规则自身的范围、条件、效果与例外；故事时点和人物认知在各自模块维护。
          </p> : null}
        </div>
        {mode === 'read' ? (
          <Button
            size="sm"
            variant="quiet"
            disabled={loaded.kind === 'loading'}
            onClick={() => beginEdit()}
          >
            {hasFilledFields ? '编辑' : '补充档案'}
          </Button>
        ) : (
          <div className="flex items-center gap-1">
            <Button size="sm" variant="quiet" onClick={cancelEdit}>取消编辑</Button>
            <Button
              size="sm"
              disabled={loaded.kind !== 'ready' || saving || (loaded.kind === 'ready' && sameWorldRuleProfileDraft(draft, loaded.value.profile))}
              onClick={() => void save()}
            >
              {saving ? '正在保存…' : '保存规则设定'}
            </Button>
          </div>
        )}
      </div>
      {mode === 'read' ? (
        loaded.kind === 'ready'
          ? <StructuredProfileReadView title="规则设定" fields={WORLD_RULE_PROFILE_FIELDS} profile={loaded.value.profile} />
          : null
      ) : (
        <div className="grid min-w-0 grid-cols-1 gap-x-3 gap-y-3 lg:grid-cols-2">
          {WORLD_RULE_PROFILE_FIELDS.map((field) => (
            <ProjectTextAreaField
              key={field.id}
              label={field.label}
              autoComplete="off"
              rows={3}
              disabled={loaded.kind !== 'ready' || saving}
              maxLength={field.maxLength}
              placeholder={field.placeholder}
              value={draft[field.id]}
              description={(
                <span className="block text-right text-meta text-ink-3/80">
                  {draft[field.id].length}/{field.maxLength}
                </span>
              )}
              onChange={(value) => {
                  updateDraft({ ...draftRef.current, [field.id]: value });
                  setError(null);
                  setNotice(null);
              }}
            />
          ))}
        </div>
      )}
      {loaded.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">正在读取规则设定…</p> : null}
      {loaded.kind === 'failed' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-ui text-red">规则设定读取失败：{authorErrorDetail(loaded.detail)}</p>
          <Button size="xs" variant="quiet" onClick={() => setReloadToken((value) => value + 1)}>重新读取</Button>
        </div>
      ) : null}
      {error ? <p role="alert" className="text-ui text-red">{error}</p> : null}
      {conflictProfile ? (
        <Button
          size="xs"
          variant="quiet"
          onClick={() => {
            updateLoaded({ kind: 'ready', value: conflictProfile });
            setConflictProfile(null);
            setError(null);
            setNotice('将基于最新版本保存。你尚未保存的修改仍在草稿里。');
          }}
        >
          使用最新版本并保留草稿
        </Button>
      ) : null}
      {notice ? <p role="status" className="text-ui text-green">{notice}</p> : null}
    </section>
  );
}
