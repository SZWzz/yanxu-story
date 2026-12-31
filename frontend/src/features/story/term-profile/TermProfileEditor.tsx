import { authorErrorDetail } from '../../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';

import { ProjectTextAreaField } from '../../../components/forms/ProjectTextAreaField';
import { Button } from '../../../components/ui/Button';
import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import {
  fetchTermProfile,
  patchTermProfile,
  type StoryTermProfile,
} from '../../../services/storyTermProfile';
import {
  TERM_PROFILE_TEXT_FIELDS,
  termAliasesFromDraft,
  termAliasesToDraft,
  termAliasValidationError,
  type TermProfileDraft,
} from './termProfileFields';

type LoadState =
  | { kind: 'loading' }
  | { kind: 'ready'; profile: StoryTermProfile }
  | { kind: 'failed'; detail: string };

const EMPTY_DRAFT: TermProfileDraft = { aliases: '', domain: '', usage_note: '' };

function draftFromProfile(profile: StoryTermProfile['profile']): TermProfileDraft {
  return {
    aliases: termAliasesToDraft(profile.aliases),
    domain: profile.domain ?? '',
    usage_note: profile.usage_note ?? '',
  };
}

function sameDraft(left: TermProfileDraft, right: TermProfileDraft): boolean {
  return left.aliases === right.aliases && left.domain === right.domain && left.usage_note === right.usage_note;
}

function resultError(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message ?? '无法保存这次修改，请检查内容和权限。';
  if (result.kind === 'not-found') return '术语资料已不存在，请重新读取。';
  if (result.kind === 'unauthorized') return '当前没有修改术语档案的权限。';
  return authorErrorDetail(result.detail ?? '术语档案读取或保存失败。');
}

export function TermProfileEditor({
  projectId,
  entity,
  onEntityReloaded,
}: {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
}) {
  const [loaded, setLoaded] = useState<LoadState>({ kind: 'loading' });
  const [draft, setDraft] = useState<TermProfileDraft>(EMPTY_DRAFT);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [conflictProfile, setConflictProfile] = useState<StoryTermProfile | null>(null);
  const [reconcileRequired, setReconcileRequired] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);
  const loadedRef = useRef(loaded);
  const draftRef = useRef(draft);
  const identityRef = useRef({ projectId, entityId: entity.id });
  const aliasCount = termAliasesFromDraft(draft.aliases).length;

  const updateLoaded = useCallback((next: LoadState) => {
    loadedRef.current = next;
    if (next.kind === 'ready') identityRef.current = { projectId, entityId: entity.id };
    setLoaded(next);
  }, [projectId, entity.id]);

  const updateDraft = (next: TermProfileDraft) => {
    draftRef.current = next;
    setDraft(next);
  };

  useEffect(() => {
    let active = true;
    const previous = loadedRef.current;
    const sameEntity = previous.kind === 'ready'
      && identityRef.current.projectId === projectId
      && identityRef.current.entityId === entity.id
      && previous.profile.entity_id === entity.id;
    const preserveDraft = sameEntity && !sameDraft(draftRef.current, draftFromProfile(previous.profile.profile));
    if (!sameEntity) {
      updateLoaded({ kind: 'loading' });
      updateDraft(EMPTY_DRAFT);
    } else if (!preserveDraft) {
      updateLoaded({ kind: 'loading' });
    }
    setError(null);
    setNotice(null);
    setConflictProfile(null);
    setReconcileRequired(false);
    void fetchTermProfile(projectId, entity.id).then((result) => {
      if (!active) return;
      if (result.kind === 'ok') {
        if (preserveDraft && previous.kind === 'ready') {
          const latestMatchesBaseline = sameDraft(
            draftFromProfile(previous.profile.profile),
            draftFromProfile(result.profile.profile),
          );
          if (latestMatchesBaseline) {
            updateLoaded({ kind: 'ready', profile: result.profile });
            setNotice('术语版本已更新；未保存的档案草稿已保留。');
          } else {
            setConflictProfile(result.profile);
            setError('术语版本已变化；未保存草稿已保留，请核对最新保存的版本。');
          }
          return;
        }
        updateLoaded({ kind: 'ready', profile: result.profile });
        updateDraft(draftFromProfile(result.profile.profile));
      } else {
        if (preserveDraft) setError(`读取最新术语档案失败；未保存草稿仍保留：${resultError(result)}`);
        else updateLoaded({ kind: 'failed', detail: resultError(result) });
      }
    }).catch((reason: unknown) => {
      if (!active) return;
      const detail = reason instanceof Error ? reason.message : '未知错误';
      if (preserveDraft) setError(`读取最新术语档案失败；未保存草稿仍保留：${detail}`);
      else updateLoaded({ kind: 'failed', detail });
    });
    return () => { active = false; };
  }, [projectId, entity.id, entity.revision_id, updateLoaded, reloadToken]);

  const save = async () => {
    if (loaded.kind !== 'ready' || saving || reconcileRequired || conflictProfile) return;
    const currentDraft = draftRef.current;
    const aliases = termAliasesFromDraft(currentDraft.aliases);
    const validationError = termAliasValidationError(aliases);
    if (validationError) {
      setError(validationError);
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    const profile = {
      aliases,
      domain: currentDraft.domain.trim(),
      usage_note: currentDraft.usage_note.trim(),
    };
    const result = await patchTermProfile(projectId, entity.id, profile, loaded.profile.revision_id);
    setSaving(false);
    if (result.kind === 'unknown-outcome' || (result.kind === 'refused' && result.code === 'revision_conflict')) {
      setReconcileRequired(true);
      setError(result.kind === 'unknown-outcome' ? '保存结果未知，正在读取已保存版本…' : resultError(result));
      const latest = await fetchTermProfile(projectId, entity.id);
      if (latest.kind === 'ok') {
        setConflictProfile(latest.profile);
        setNotice('已读到最新版本。核对后可在这一版上继续保存，你的草稿会保留。');
      } else {
        setNotice('未能读取最新保存的版本；保存已暂停，请先重新核对结果。');
      }
      return;
    }
    if (result.kind !== 'ok') {
      setError(resultError(result));
      return;
    }
    updateLoaded({ kind: 'ready', profile: result.profile });
    updateDraft(draftFromProfile(result.profile.profile));
    setConflictProfile(null);
    setReconcileRequired(false);
    setNotice('术语档案已保存。释义仍保存在资料简介中。');
    const latestEntity = await fetchEntity(projectId, entity.id);
    if (latestEntity.kind === 'ok') onEntityReloaded(latestEntity.entity);
    else setError('术语档案已保存，但资料版本刷新失败；重新打开资料可读取最新版本。');
  };

  return (
    <section aria-labelledby="term-profile-title" className="space-y-3 border-b border-line px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="term-profile-title" className="text-ui font-medium text-ink">术语档案</h3>
          <p className="mt-1 max-w-prose text-meta text-ink-3">管理别名、领域与用法；释义写在资料简介里。</p>
        </div>
        <Button
          size="sm"
            disabled={loaded.kind !== 'ready' || saving || Boolean(conflictProfile) || reconcileRequired}
          onClick={() => void save()}
        >
          {saving ? '正在保存…' : '保存术语档案'}
        </Button>
      </div>
      <div className="grid min-w-0 grid-cols-1 gap-x-3 gap-y-3 lg:grid-cols-2">
        <ProjectTextAreaField
          className="lg:col-span-2"
          label="术语别名（每行一条）"
          value={draft.aliases}
          autoComplete="off"
          rows={4}
          disabled={loaded.kind !== 'ready' || saving}
          maxLength={8049}
          placeholder="元气\n灵息"
          description={<span className="block text-right text-meta text-ink-3/80">{aliasCount}/50 条；每条最多 160 字</span>}
          onChange={(value) => { updateDraft({ ...draftRef.current, aliases: value }); setError(null); setNotice(null); }}
        />
        {TERM_PROFILE_TEXT_FIELDS.map((field) => (
          <ProjectTextAreaField
            key={field.id}
            label={field.label}
            value={draft[field.id]}
            autoComplete="off"
            disabled={loaded.kind !== 'ready' || saving}
            maxLength={field.maxLength}
            placeholder={field.placeholder}
            description={<span className="block text-right text-meta text-ink-3/80">{draft[field.id].length}/{field.maxLength}</span>}
            onChange={(value) => { updateDraft({ ...draftRef.current, [field.id]: value }); setError(null); setNotice(null); }}
          />
        ))}
      </div>
      {loaded.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">正在读取术语档案…</p> : null}
      {loaded.kind === 'failed' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-ui text-red">术语档案读取失败：{authorErrorDetail(loaded.detail)}</p>
          <Button size="xs" variant="quiet" onClick={() => setReloadToken((value) => value + 1)}>重新读取</Button>
        </div>
      ) : null}
      {error ? <p role="alert" className="text-ui text-red">{error}</p> : null}
      {conflictProfile ? (
        <Button
          size="xs"
          variant="quiet"
          onClick={() => {
            updateLoaded({ kind: 'ready', profile: conflictProfile });
            setConflictProfile(null);
            setReconcileRequired(false);
            setError(null);
            setNotice('将基于最新版本保存。你的草稿已保留。');
          }}
        >
          使用最新版并保留草稿
        </Button>
      ) : null}
      {reconcileRequired && !conflictProfile ? (
        <Button
          size="xs"
          variant="quiet"
          onClick={() => {
            void fetchTermProfile(projectId, entity.id).then((latest) => {
              if (latest.kind === 'ok') {
                setConflictProfile(latest.profile);
                setError(null);
                setNotice('已读到最新版本。核对后可在这一版上继续保存，你的草稿会保留。');
              } else {
                setError(`仍无法核对术语档案：${resultError(latest)}`);
              }
            });
          }}
        >
          重新核对保存结果
        </Button>
      ) : null}
      {notice ? <p role="status" className="text-ui text-green">{notice}</p> : null}
    </section>
  );
}
