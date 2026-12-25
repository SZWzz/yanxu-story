import { useEffect, useMemo, useState } from 'react';

import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import {
  fetchStoryTimeModel,
  saveStoryTimeModel,
  type StoryPositionRow,
  type StoryTimeModel,
} from '../../services/story';

type LoadState =
  | { kind: 'loading' }
  | { kind: 'ready'; value: StoryTimeModel }
  | { kind: 'failed'; detail: string };

function errorMessage(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unauthorized') return '登录状态已失效，无法保存。';
  if (result.kind === 'refused') return result.message ?? '服务端拒绝了这次保存。';
  return result.detail ?? '读取或保存失败。';
}

function positionLabel(positionId: string, byId: ReadonlyMap<string, StoryPositionRow>): string {
  return byId.get(positionId)?.label ?? positionId;
}

export function TimeModelPanel({
  projectId,
  onSaved,
}: {
  projectId: string;
  onSaved?: () => void;
}) {
  const [model, setModel] = useState<LoadState>({ kind: 'loading' });
  const [calendarName, setCalendarName] = useState('');
  const [eraName, setEraName] = useState('');
  const [smallestUnit, setSmallestUnit] = useState('');
  const [conventions, setConventions] = useState('{}');
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    setModel({ kind: 'loading' });
    setNotice('');
    setError('');
    void fetchStoryTimeModel(projectId).then((result) => {
      if (!active) return;
      if (result.kind !== 'ok') {
        setModel({ kind: 'failed', detail: errorMessage(result) });
        return;
      }
      setModel({ kind: 'ready', value: result.timeModel });
      setCalendarName(result.timeModel.settings.calendar_name);
      setEraName(result.timeModel.settings.era_name);
      setSmallestUnit(result.timeModel.settings.smallest_unit);
      setConventions(JSON.stringify(result.timeModel.settings.conventions ?? {}, null, 2));
    }).catch((reason: unknown) => {
      if (active) setModel({ kind: 'failed', detail: reason instanceof Error ? reason.message : '读取请求失败。' });
    });
    return () => { active = false; };
  }, [projectId]);

  const positions = useMemo(() => (model.kind === 'ready' ? model.value.positions : []), [model]);
  const positionsById = useMemo(() => new Map(positions.map((position) => [position.id, position])), [positions]);
  const edges = model.kind === 'ready' ? model.value.position_edges : [];

  const save = async () => {
    if (model.kind !== 'ready' || saving) return;
    let parsedConventions: unknown;
    try {
      parsedConventions = JSON.parse(conventions);
    } catch {
      setError('时间约定必须是有效 JSON。');
      return;
    }
    if (!parsedConventions || typeof parsedConventions !== 'object' || Array.isArray(parsedConventions)) {
      setError('时间约定需要是 JSON 对象。');
      return;
    }
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const result = await saveStoryTimeModel(projectId, {
        calendar_name: calendarName,
        era_name: eraName,
        smallest_unit: smallestUnit,
        conventions: parsedConventions as Record<string, unknown>,
        expected_revision_id: model.value.settings.revision_id,
        commit_message: '更新故事时间约定',
      });
      if (result.kind === 'ok') {
        setModel((current) => current.kind === 'ready'
          ? { ...current, value: { ...current.value, settings: result.settings } }
          : current);
        setNotice(`已保存并记录 Story Commit：${result.commit.id}`);
        onSaved?.();
      } else if (result.kind === 'unknown-outcome') {
        setNotice(result.detail);
        const refreshed = await fetchStoryTimeModel(projectId);
        if (refreshed.kind === 'ok') {
          setModel({ kind: 'ready', value: refreshed.timeModel });
          setCalendarName(refreshed.timeModel.settings.calendar_name);
          setEraName(refreshed.timeModel.settings.era_name);
          setSmallestUnit(refreshed.timeModel.settings.smallest_unit);
          setConventions(JSON.stringify(refreshed.timeModel.settings.conventions ?? {}, null, 2));
        }
      } else {
        setError(errorMessage(result));
      }
    } catch (reason) {
      setNotice(reason instanceof Error ? reason.message : '保存结果未知；请重新读取核对。');
    } finally {
      setSaving(false);
    }
  };

  if (model.kind === 'loading') return <p role="status" className="text-ui text-ink-3">正在读取项目时间约定…</p>;
  if (model.kind === 'failed') return <p role="alert" className="text-ui text-red">{model.detail}</p>;

  return (
    <div className="min-h-0 flex-1 overflow-auto text-ui" data-testid="story-time-model-panel">
      <section aria-labelledby="story-time-settings-title" className="rounded-card border border-line bg-surface p-4">
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <h3 id="story-time-settings-title" className="font-semibold">项目时间约定</h3>
            <p className="mt-1 text-meta text-ink-3">
              历法、纪元与最小单位。先后关系以显式位置连线为准。
            </p>
          </div>
          <span className="shrink-0 rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-2 numeric">版本 {model.value.settings.revision_id}</span>
        </div>

        <div className="mt-4 grid gap-3 md:grid-cols-3">
          <ProjectTextField
            label="历法名称"
            value={calendarName}
            onChange={setCalendarName}
            placeholder="例如：大曜历"
            inputClassName="rounded-chip bg-inset px-2 py-1.5"
          />
          <ProjectTextField
            label="纪元或时代"
            value={eraName}
            onChange={setEraName}
            placeholder="例如：天启后"
            inputClassName="rounded-chip bg-inset px-2 py-1.5"
          />
          <ProjectTextField
            label="最小时间单位"
            value={smallestUnit}
            onChange={setSmallestUnit}
            placeholder="例如：时辰"
            inputClassName="rounded-chip bg-inset px-2 py-1.5"
          />
        </div>
        <ProjectTextAreaField
          className="mt-3"
          label="其他时间约定（JSON 对象）"
          rows={6}
          textareaClassName="min-h-24 rounded-chip bg-inset px-2 py-1.5 font-mono text-meta text-ink"
          value={conventions}
          onChange={setConventions}
          spellCheck={false}
        />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={saving} onClick={() => void save()}>
            {saving ? '正在保存…' : '保存时间约定'}
          </Button>
          {notice ? <span role="status" className="text-meta text-ink-2">{notice}</span> : null}
          {error ? <span role="alert" className="text-meta text-red">{error}</span> : null}
        </div>
      </section>

      <section aria-labelledby="story-time-positions-title" className="mt-4 rounded-card border border-line bg-surface p-4">
        <div className="flex items-center gap-2">
          <h3 id="story-time-positions-title" className="font-semibold">已登记的故事位置</h3>
          <span className="rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-2 numeric">{positions.length}</span>
        </div>
        <p className="mt-1 text-meta text-ink-3">
          Agent 可按你的指示登记位置并连接先后顺序；未连线的位置不会自动排序。
        </p>
        {positions.length ? (
          <ul className="mt-3 divide-y divide-line-soft">
            {positions.map((position) => (
              <li key={position.id} className="flex flex-wrap items-center gap-x-2 gap-y-1 py-2 first:pt-0">
                <span className="font-medium text-ink">{position.label}</span>
                {position.calendar_label ? (
                  <span className="rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-2">{position.calendar_label}</span>
                ) : null}
                {position.ordinal === null ? (
                  <span className="rounded-chip bg-inset px-2 py-0.5 text-meta text-ink-3">顺序未定</span>
                ) : (
                  <span className="rounded-chip bg-accent-tint px-2 py-0.5 font-mono text-meta text-accent-ink numeric">显式序号 {position.ordinal}</span>
                )}
                {position.chapter_id ? (
                  <span className="ml-auto rounded-chip border border-line-soft bg-page px-2 py-0.5 font-mono text-meta text-ink-3">章节 {position.chapter_id}</span>
                ) : null}
              </li>
            ))}
          </ul>
        ) : <p className="mt-3 text-meta text-ink-3">还没有位置记录。</p>}
        {edges.length ? (
          <div className="mt-3 border-t border-line-soft pt-3">
            <h4 className="text-meta font-semibold text-ink-2">明确连线</h4>
            <ul className="mt-2 space-y-1 text-meta text-ink-2">
              {edges.map((edge) => (
                <li key={edge.id} className="flex flex-wrap items-center gap-1 rounded-control bg-inset/60 px-2 py-1">
                  <span className="font-medium text-ink">{positionLabel(edge.from_position_id, positionsById)}</span>
                  <span className={edge.kind === 'precedence' ? 'rounded-chip bg-accent-tint px-1 text-accent-ink' : 'rounded-chip bg-orange-tint px-1 text-orange'}>
                    {edge.kind === 'precedence' ? '早于 →' : '导致 →'}
                  </span>
                  <span className="font-medium text-ink">{positionLabel(edge.to_position_id, positionsById)}</span>
                  {edge.note ? <span className="text-ink-3">· {edge.note}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>
    </div>
  );
}
