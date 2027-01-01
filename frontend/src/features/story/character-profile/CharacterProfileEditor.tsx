import { authorErrorDetail } from '../../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';
import { focusMaterialEditor, useMaterialEditAction } from '../material-editing/materialEditActions';

import { ProjectTextAreaField } from '../../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { Button } from '../../../components/ui/Button';
import {
  fetchCharacterProfile,
  fetchEntity,
  patchCharacterProfile,
  type StoryCharacterProfile,
  type StoryEntityRow,
} from '../../../services/story';
import { useChapterActions } from '../../chapters/ChapterActions';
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
  CHARACTER_PROFILE_FIELDS,
  VOICE_FIELDS,
  phraseError,
  characterProfileFromDraft,
  characterProfileToDraft,
  emptyCharacterProfileDraft,
  sameCharacterProfileDraft,
  type CharacterProfileDraft,
} from './characterProfileFields';

const READING_FIELDS = ['personality', 'goals', 'appearance', 'preferences', 'background', 'gender']
  .map((id) => CHARACTER_PROFILE_FIELDS.find((field) => field.id === id)!);

type LoadState<T> = { kind: 'loading' } | { kind: 'ready'; value: T } | { kind: 'failed'; detail: string };

/** 只有作者「保留草稿」过的那几份输入才会落盘，所以恢复时也只认自己声明过的字段。 */
function storableCharacterDraft(stored: MaterialDraft, saved: StoryCharacterProfile): CharacterProfileDraft {
  const draft = emptyCharacterProfileDraft();
  // Older local drafts predate voices. Retain migrated values unless the author explicitly cleared them.
  const current = characterProfileToDraft(saved.profile);
  for (const { id } of VOICE_FIELDS) draft[id] = current[id];
  for (const field of CHARACTER_PROFILE_FIELDS) {
    const value = stored.payload[field.id];
    if (typeof value === 'string') draft[field.id] = value;
  }
  return draft;
}

function resultMessage(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message ?? '无法保存这次修改，请检查内容和权限。';
  if (result.kind === 'not-found') return '人物资料已不存在，请重新读取。';
  if (result.kind === 'unauthorized') return '当前没有修改人物设定的权限。';
  if (result.kind === 'unknown-outcome') return '保存结果暂时无法确认，正在读取最新保存的版本…';
  return authorErrorDetail(result.detail ?? '人物设定读取或保存失败。');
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
  const actions = useChapterActions();
  const [loaded, setLoaded] = useState<LoadState<StoryCharacterProfile>>({ kind: 'loading' });
  const [draft, setDraft] = useState<CharacterProfileDraft>(emptyCharacterProfileDraft);
  const [mode, setMode] = useState<'read' | 'edit'>('read');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const identityRef = useRef(`${projectId}:${entity.id}`);

  useEffect(() => {
    let active = true;
    const identity = `${projectId}:${entity.id}`;
    if (identityRef.current !== identity) {
      identityRef.current = identity;
      setMode('read');
    }
    setLoaded({ kind: 'loading' });
    setError(null);
    setNotice(null);
    void fetchCharacterProfile(projectId, entity.id).then((result) => {
      if (!active) return;
      if (result.kind === 'ok') {
        setLoaded({ kind: 'ready', value: result.profile });
        const stored = loadDraft(projectId, entity.id, PROFILE_SECTION_ID);
        if (stored === null) {
          setDraft(characterProfileToDraft(result.profile.profile));
        } else {
          setDraft(storableCharacterDraft(stored, result.profile));
          setMode('edit');
          if (stored.baseRevision === result.profile.revision_id) {
            setNotice('已恢复上次保留的人物设定草稿；确认后再保存。');
          } else {
            setError('资料版本已变化；保留的草稿仍可编辑，保存时会检测版本冲突。');
          }
        }
      } else {
        setLoaded({ kind: 'failed', detail: resultMessage(result) });
      }
    }).catch((reason: unknown) => {
      if (active) setLoaded({ kind: 'failed', detail: reason instanceof Error ? reason.message : '读取人物设定时发生未知错误。' });
    });
    return () => { active = false; };
  }, [projectId, entity.id, entity.revision_id, reloadToken]);

  const invalidPhrases = phraseError(draft, loaded.kind === 'ready' ? loaded.value.profile : {});
  const save = async (): Promise<MaterialSaveOutcome> => {
    if (loaded.kind !== 'ready' || saving || invalidPhrases) return 'failed';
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
        setNotice('已读取最新保存的版本；你的草稿仍保留，请核对后再保存。');
      }
      return 'unknown';
    }
    if (result.kind !== 'ok') {
      setError(resultMessage(result));
      return 'failed';
    }
    setLoaded({ kind: 'ready', value: result.profile });
    setDraft(characterProfileToDraft(result.profile.profile));
    setNotice('人物设定已保存。');
    removeStoredDraft(projectId, entity.id, PROFILE_SECTION_ID);
    const latestEntity = await fetchEntity(projectId, entity.id);
    if (latestEntity.kind === 'ok') onEntityReloaded(latestEntity.entity);
    else setError('设定已保存，但人物版本刷新失败；重新打开此资料可读取最新版本。');
    return 'saved';
  };

  /** 协调器要这一区把输入留成草稿时用；留不下就如实说。 */
  const keepDraftAsStored = (): MaterialKeepOutcome => {
    if (loaded.kind !== 'ready') return 'failed';
    const result = saveDraft(projectId, entity.id, PROFILE_SECTION_ID, {
      baseRevision: loaded.value.revision_id,
      payload: { ...draft },
    });
    if (result.kind === 'too-large') return 'too-large';
    if (result.kind === 'too-many') return 'too-many';
    setNotice('未保存的人物设定已保留为草稿，下次打开这条资料会恢复。');
    setMode('read');
    return 'kept';
  };

  const sectionDirty = mode === 'edit' && loaded.kind === 'ready'
    && !sameCharacterProfileDraft(draft, loaded.value.profile);
  const section = useMaterialEditSection({
    projectId,
    entityId: entity.id,
    sectionId: PROFILE_SECTION_ID,
    dirty: sectionDirty,
    save: () => save(),
    keep: () => keepDraftAsStored(),
    discard: () => {
      removeStoredDraft(projectId, entity.id, PROFILE_SECTION_ID);
      if (loaded.kind === 'ready') setDraft(characterProfileToDraft(loaded.value.profile));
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

  const display = loaded.kind === 'ready' ? characterProfileToDraft(loaded.value.profile) : null;
  const hasFilledFields = presentFilledFields(CHARACTER_PROFILE_FIELDS, display).length > 0;
  const openTask = actions?.projectId === projectId && entity.project_id === projectId && entity.status === 'active'
    && entity.kind === 'character' && loaded.kind === 'ready' && loaded.value.voice_available === true
    ? actions.openBookTask : undefined;
  const editField = (id: keyof CharacterProfileDraft, value: string) => {
    setDraft((current) => ({ ...current, [id]: value }));
    setError(null);
    setNotice(null);
  };

  const cancelEdit = () => {
    if (loaded.kind === 'ready') setDraft(characterProfileToDraft(loaded.value.profile));
    setError(null);
    setNotice(null);
    setMode('read');
    section.leave();
  };

  return (
    <section ref={editorRef} aria-labelledby="character-profile-title" className="space-y-2 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="character-profile-title" className="text-ui font-medium text-ink">人物设定</h3>
          {mode === 'edit' ? <p className="mt-1 text-meta text-ink-3">暂时没想好可以留空。</p> : null}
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
              disabled={loaded.kind !== 'ready' || saving || !!invalidPhrases || (loaded.kind === 'ready' && sameCharacterProfileDraft(draft, loaded.value.profile))}
              onClick={() => void save()}
            >
              {saving ? '正在保存…' : '保存人物设定'}
            </Button>
          </div>
        )}
      </div>
      {mode === 'read' ? (
        display && <>
          {(!hasFilledFields || presentFilledFields(READING_FIELDS, display).length > 0) &&
            <StructuredProfileReadView title="人物设定" fields={READING_FIELDS} profile={display} />}
          <div className="mt-4 border-t border-line-soft pt-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-ui font-medium text-ink">说话方式</h4>
              {openTask && <Button size="sm" variant="quiet" onClick={() => openTask({
                title: '为「' + entity.name + '」拟声音卡', candidateOnly: true, replaceOnly: true,
                voiceTarget: entity.id, voiceName: entity.name,
                text: '请为「' + entity.name + '」拟一份待审的人物资料提案，只修改声音卡。先核对已保存的资料和说话方式，' +
                  '有依据再补充说话习惯、口头禅、禁用表达与典型对白。资料不足先问我，等我确认后再采用。',
              })}>为该角色拟声音卡</Button>}
            </div>
            <p className="my-1 text-meta text-ink-3">{loaded.kind === 'ready' && loaded.value.voice_available === true
              ? '角色出场时，助手会参考已保存的声音卡。' : '可在人物设定中记录说话习惯、常用语和典型对白。'}</p>
            {presentFilledFields(VOICE_FIELDS, display).length > 0 &&
              <StructuredProfileReadView title="说话方式" fields={VOICE_FIELDS} profile={display} />}
          </div>
        </>
      ) : (
        <div className="min-w-0 space-y-4 pt-2">
          {READING_FIELDS.map((field) => {
            const onChange = (value: string) => editField(field.id, value);
            return field.id === 'gender' ? (
              <ProjectTextField
                key={field.id}
                label={field.label}
                autoComplete="off"
                disabled={loaded.kind !== 'ready' || saving}
                maxLength={field.maxLength}
                placeholder="可留空"
                value={draft[field.id]}
                onChange={onChange}
              />
            ) : (
              <ProjectTextAreaField
                key={field.id}
                label={field.label}
                autoComplete="off"
                disabled={loaded.kind !== 'ready' || saving}
                maxLength={field.maxLength}
                placeholder={`补充${field.label}（可留空）`}
                value={draft[field.id]}
                rows={field.id === 'background' ? 5 : 3}
                onChange={onChange}
              />
            );
          })}
          <fieldset className="grid min-w-0 gap-3 border-t border-line-soft pt-3">
            <legend className="pr-2 text-ui font-medium text-ink">说话方式</legend>
            {VOICE_FIELDS.map(field => (
              <ProjectTextAreaField key={field.id} label={field.label} value={draft[field.id]}
                description={field.maxLength ? undefined : '每行一条，最多 6 条，每条不超过 80 字。'}
                placeholder="可留空" autoComplete="off" rows={2} maxLength={field.maxLength}
                disabled={loaded.kind !== 'ready' || saving} onChange={value => editField(field.id, value)} />
            ))}
            {invalidPhrases && <p role="alert" className="text-ui text-red">{invalidPhrases}</p>}
          </fieldset>
        </div>
      )}
      {loaded.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">正在读取人物设定…</p> : null}
      {loaded.kind === 'failed' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-ui text-red">人物设定读取失败：{authorErrorDetail(loaded.detail)}</p>
          <Button size="xs" variant="quiet" onClick={() => setReloadToken((value) => value + 1)}>重新读取</Button>
        </div>
      ) : null}
      {error ? <p role="alert" className="text-ui text-red">{error}</p> : null}
      {notice ? <p role="status" className="text-ui text-green">{notice}</p> : null}
    </section>
  );
}
