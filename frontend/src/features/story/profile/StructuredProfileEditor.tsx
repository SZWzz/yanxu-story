import { authorErrorDetail } from '../../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import { focusMaterialEditor, useMaterialEditAction } from '../material-editing/materialEditActions';

import { ProjectTextAreaField } from '../../../components/forms/ProjectTextAreaField';
import { Button } from '../../../components/ui/Button';
import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import {
  MATERIAL_READ_EXPAND_LIMIT,
  presentFilledFields,
  profileTextNeedsExpansion,
  type PresentableField,
  type PresentedField,
} from '../material-library/materialPresentation';
import { useMaterialEditSection, type MaterialKeepOutcome, type MaterialSaveOutcome } from '../material-editing/materialEditCoordinator';
import { discardDraft as removeStoredDraft, loadDraft, saveDraft, type MaterialDraft } from '../material-editing/materialDrafts';
import type { ProfileFieldDefinition, ProfileDraft } from './profileDraft';
import { profileFromDraft, profileToDraft, sameProfileDraft } from './profileDraft';

/** 三类档案编辑器共用的编辑区区名；同一个实体同一时间只会挂一个。 */
export const PROFILE_SECTION_ID = 'profile';

export interface StructuredProfileRecord<TProfile> {
  entity_id: string;
  profile: TProfile;
  revision_id: string;
}

export type StructuredProfileReadResult<TProfile> =
  | { kind: 'ok'; profile: StructuredProfileRecord<TProfile> }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export type StructuredProfileWriteResult<TProfile> =
  | Extract<StructuredProfileReadResult<TProfile>, { kind: 'ok' | 'not-found' | 'unauthorized' }>
  | { kind: 'refused'; message: string; code?: string }
  | { kind: 'unknown-outcome'; detail: string }
  | { kind: 'failed'; detail: string };

type LoadState<TProfile> =
  | { kind: 'loading' }
  | { kind: 'ready'; value: StructuredProfileRecord<TProfile> }
  | { kind: 'failed'; detail: string };

function sameRecordDraft<TProfile>(
  fields: readonly ProfileFieldDefinition[],
  draft: ProfileDraft,
  record: StructuredProfileRecord<TProfile>,
): boolean {
  return sameProfileDraft(fields, draft, record.profile as object);
}

function storableDraft(fields: readonly ProfileFieldDefinition[], stored: MaterialDraft): ProfileDraft {
  const draft = profileToDraft(fields, {});
  for (const field of fields) {
    const value = stored.payload[field.id];
    if (typeof value === 'string') draft[field.id] = value;
  }
  return draft;
}

function resultMessage(result: { kind: string; message?: string; detail?: string }, title: string): string {
  if (result.kind === 'refused') return result.message ?? '无法保存这次修改，请检查内容和权限。';
  if (result.kind === 'not-found') return `${title}已不存在，请重新读取。`;
  if (result.kind === 'unauthorized') return `当前没有修改${title}的权限。`;
  if (result.kind === 'unknown-outcome') return '保存结果暂时无法确认，正在读取最新保存的版本…';
  return authorErrorDetail(result.detail ?? `${title}读取或保存失败。`);
}

/** 阅读态的一行：值完整写在 DOM 里，过长时默认只显示前缀，作者可展开看全文。 */
function ProfileFieldReadRow({ field }: { field: PresentedField }) {
  const [expanded, setExpanded] = useState(false);
  const collapsible = profileTextNeedsExpansion(field.text);
  const shown = collapsible && !expanded
    ? `${field.text.slice(0, MATERIAL_READ_EXPAND_LIMIT)}…`
    : field.text;
  return (
    <div className="min-w-0 space-y-2">
      <dt className="text-ui font-medium leading-5 text-ink-2">{field.label}</dt>
      <dd className="min-w-0">
        <p
          data-testid={`profile-read-${field.id}`}
          className="max-w-prose whitespace-pre-wrap break-words text-body leading-7 text-ink"
        >
          {shown}
        </p>
        {collapsible ? (
          <Button size="xs" variant="quiet" onClick={() => setExpanded((value) => !value)}>
            {expanded ? `收起${field.label}` : `展开${field.label}`}
          </Button>
        ) : null}
      </dd>
    </div>
  );
}

/**
 * 只读投影：只显示真的填过的字段，空字段留白不占位。
 * 八类资料档案的阅读态都用它，字段定义仍由各自 feature 拥有。
 */
export function StructuredProfileReadView({
  title,
  fields,
  profile,
}: {
  title: string;
  fields: readonly PresentableField[];
  profile: object | null | undefined;
}) {
  const filled = presentFilledFields(fields, profile);
  if (filled.length === 0) {
    return <p className="text-meta text-ink-3">还没有填写{title}。</p>;
  }
  return (
    <dl className="material-profile-fields min-w-0 space-y-5 pt-2">
      {filled.map((field) => <ProfileFieldReadRow key={field.id} field={field} />)}
    </dl>
  );
}

export function StructuredProfileEditor<TProfile extends object>({
  projectId,
  entity,
  title,
  description,
  saveLabel,
  fields,
  fetchProfile,
  patchProfile,
  onEntityReloaded,
}: {
  projectId: string;
  entity: StoryEntityRow;
  title: string;
  description: string;
  saveLabel: string;
  fields: readonly ProfileFieldDefinition[];
  fetchProfile: (projectId: string, entityId: string) => Promise<StructuredProfileReadResult<TProfile>>;
  patchProfile: (
    projectId: string,
    entityId: string,
    profile: TProfile,
    expectedRevisionId: string,
  ) => Promise<StructuredProfileWriteResult<TProfile>>;
  onEntityReloaded: (entity: StoryEntityRow) => void;
}) {
  const [loaded, setLoaded] = useState<LoadState<TProfile>>({ kind: 'loading' });
  const [draft, setDraft] = useState<ProfileDraft>(() => profileToDraft(fields, {}));
  const [mode, setMode] = useState<'read' | 'edit'>('read');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [conflictProfile, setConflictProfile] = useState<StructuredProfileRecord<TProfile> | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const loadedRef = useRef(loaded);
  const draftRef = useRef(draft);
  const identityRef = useRef({ projectId, entityId: entity.id });

  const updateLoaded = useCallback((next: LoadState<TProfile>) => {
    loadedRef.current = next;
    if (next.kind === 'ready') identityRef.current = { projectId, entityId: entity.id };
    setLoaded(next);
  }, [projectId, entity.id]);

  const updateDraft = (next: ProfileDraft) => {
    draftRef.current = next;
    setDraft(next);
  };

  useEffect(() => {
    let active = true;
    const previous = loadedRef.current;
    const sameEntity = previous.kind === 'ready'
      && identityRef.current.projectId === projectId
      && identityRef.current.entityId === entity.id
      && previous.value.entity_id === entity.id;
    const preserveDraft = sameEntity
      && !sameRecordDraft(fields, draftRef.current, previous.value);
    if (!sameEntity) {
      updateLoaded({ kind: 'loading' });
      updateDraft(profileToDraft(fields, {}));
      // 换了一条资料就回到阅读态；同一条资料保存/刷新后留在编辑态，不打断作者。
      setMode('read');
    } else if (!preserveDraft) {
      updateLoaded({ kind: 'loading' });
    }
    setError(null);
    setRefreshError(null);
    setNotice(null);
    setConflictProfile(null);
    void fetchProfile(projectId, entity.id).then((result) => {
      if (!active) return;
      if (result.kind === 'ok') {
        if (preserveDraft && previous.kind === 'ready') {
          const remoteMatchesBaseline = sameProfileDraft(
            fields,
            profileToDraft(fields, previous.value.profile),
            result.profile.profile as object,
          );
          if (remoteMatchesBaseline) {
            updateLoaded({ kind: 'ready', value: result.profile });
            setNotice('资料版本已更新；未保存的设定草稿已保留。');
          } else {
            setConflictProfile(result.profile);
            setError('资料版本已变化；未保存草稿已保留，保存时会检测版本冲突。');
          }
          return;
        }
        updateLoaded({ kind: 'ready', value: result.profile });
        // 作者上次明确「保留草稿」的那份输入回来了：连基线一起看，基线变了就要求显式重基线。
        const stored = loadDraft(projectId, entity.id, PROFILE_SECTION_ID);
        if (stored === null) {
          updateDraft(profileToDraft(fields, result.profile.profile));
        } else {
          updateDraft(storableDraft(fields, stored));
          setMode('edit');
          if (stored.baseRevision === result.profile.revision_id) {
            setNotice(`已恢复上次保留的${title}草稿；确认后再保存。`);
          } else {
            setConflictProfile(result.profile);
            setError('资料版本已变化；保留的草稿仍可编辑，保存时会检测版本冲突。');
          }
        }
      } else if (preserveDraft) {
        setRefreshError(resultMessage(result, title));
      } else {
        updateLoaded({ kind: 'failed', detail: resultMessage(result, title) });
      }
    }).catch((reason: unknown) => {
      if (!active) return;
      const detail = reason instanceof Error ? reason.message : '读取时发生未知错误。';
      if (preserveDraft) setRefreshError(detail);
      else updateLoaded({ kind: 'failed', detail });
    });
    return () => { active = false; };
  }, [projectId, entity.id, entity.revision_id, updateLoaded, reloadToken, fields, fetchProfile, title]);

  const save = async (): Promise<MaterialSaveOutcome> => {
    if (loaded.kind !== 'ready' || saving) return 'failed';
    setRefreshError(null);
    setSaving(true);
    setError(null);
    setNotice(null);
    const profile = profileFromDraft(fields, draftRef.current) as TProfile;
    const result = await patchProfile(projectId, entity.id, profile, loaded.value.revision_id);
    setSaving(false);
    if (result.kind === 'unknown-outcome') {
      setError(resultMessage(result, title));
      const reconciled = await fetchProfile(projectId, entity.id);
      if (reconciled.kind === 'ok') {
        updateLoaded({ kind: 'ready', value: reconciled.profile });
        setConflictProfile(null);
        setNotice('已读取最新保存的版本；你的草稿仍保留，请核对后再保存。');
      }
      return 'unknown';
    }
    if (result.kind !== 'ok') {
      setError(resultMessage(result, title));
      if (result.kind === 'refused' && result.code === 'revision_conflict') {
        const latest = await fetchProfile(projectId, entity.id);
        if (latest.kind === 'ok') setConflictProfile(latest.profile);
      }
      return 'failed';
    }
    updateLoaded({ kind: 'ready', value: result.profile });
    updateDraft(profileToDraft(fields, result.profile.profile));
    setConflictProfile(null);
    setNotice(`${title}已保存。`);
    // 保存成功就不再需要那份草稿了。
    removeStoredDraft(projectId, entity.id, PROFILE_SECTION_ID);
    const latestEntity = await fetchEntity(projectId, entity.id);
    if (latestEntity.kind === 'ok') onEntityReloaded(latestEntity.entity);
    else setError(`${title}已保存，但资料版本刷新失败；重新打开此资料可读取最新版本。`);
    return 'saved';
  };

  /** 协调器要这一区把输入留成草稿时用；留不下就如实说，不能假称已保留。 */
  const keepDraftAsStored = (): MaterialKeepOutcome => {
    if (loaded.kind !== 'ready') return 'failed';
    const result = saveDraft(projectId, entity.id, PROFILE_SECTION_ID, {
      baseRevision: loaded.value.revision_id,
      payload: profileFromDraft(fields, draftRef.current),
    });
    if (result.kind === 'too-large') return 'too-large';
    if (result.kind === 'too-many') return 'too-many';
    setNotice(`未保存的${title}已保留为草稿，下次打开这条资料会恢复。`);
    setMode('read');
    return 'kept';
  };

  const sectionDirty = mode === 'edit' && loaded.kind === 'ready'
    && !sameRecordDraft(fields, draftRef.current, loaded.value);
  const section = useMaterialEditSection({
    projectId,
    entityId: entity.id,
    sectionId: PROFILE_SECTION_ID,
    dirty: sectionDirty,
    save: () => save(),
    keep: () => keepDraftAsStored(),
    discard: () => {
      removeStoredDraft(projectId, entity.id, PROFILE_SECTION_ID);
      if (loaded.kind === 'ready') updateDraft(profileToDraft(fields, loaded.value.profile));
      setError(null);
      setNotice(null);
      setMode('read');
    },
  });

  /** 进编辑态前先过协调器：别的区脏就先把作者的选择问清楚。没挡住时同步进编辑态。 */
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
    && presentFilledFields(fields, loaded.value.profile).length > 0;

  const cancelEdit = () => {
    if (loaded.kind === 'ready') updateDraft(profileToDraft(fields, loaded.value.profile));
    setError(null);
    setNotice(null);
    setMode('read');
    section.leave();
  };

  return (
    <section ref={editorRef} aria-labelledby={`${entity.kind}-profile-title`} className="space-y-2 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id={`${entity.kind}-profile-title`} className="text-ui font-medium text-ink">{title}</h3>
          {mode === 'edit' ? <p className="mt-1 max-w-prose text-meta text-ink-3">{description}</p> : null}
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
              disabled={loaded.kind !== 'ready' || saving || (loaded.kind === 'ready' && sameRecordDraft(fields, draft, loaded.value))}
              onClick={() => void save()}
            >
              {saving ? '正在保存…' : saveLabel}
            </Button>
          </div>
        )}
      </div>
      {mode === 'read' ? (
        loaded.kind === 'ready'
          ? <StructuredProfileReadView title={title} fields={fields} profile={loaded.value.profile} />
          : null
      ) : (
        <div className="grid min-w-0 grid-cols-1 gap-x-3 gap-y-3 lg:grid-cols-2">
          {fields.map((field) => (
            <ProjectTextAreaField
              key={field.id}
              label={field.label}
              value={draft[field.id] ?? ''}
              autoComplete="off"
              rows={3}
              disabled={loaded.kind !== 'ready' || saving}
              maxLength={field.maxLength}
              placeholder={field.placeholder}
              description={(
                <span className="block text-right text-meta text-ink-3/80">
                  {(draft[field.id] ?? '').length}/{field.maxLength}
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
      {loaded.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">正在读取{title}…</p> : null}
      {loaded.kind === 'failed' || refreshError ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-ui text-red">
            {loaded.kind === 'failed' ? `${title}读取失败：${authorErrorDetail(loaded.detail)}` : `读取最新版本失败；未保存草稿仍保留：${refreshError}`}
          </p>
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
