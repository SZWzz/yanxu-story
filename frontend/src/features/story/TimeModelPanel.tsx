import { authorErrorDetail } from '../../lib/authorLabels';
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
import { createStoryPosition, updateStoryPosition } from '../../services/storyPositions';

type LoadState =
  | { kind: 'loading' }
  | { kind: 'ready'; value: StoryTimeModel }
  | { kind: 'failed'; detail: string };

interface ConventionEntry {
  id: string;
  key: string;
  value: string;
}

function errorMessage(result: { kind: string; detail?: string; message?: string }): string {
  if (result.kind === 'unauthorized') return '登录状态已失效，无法保存。';
  if (result.kind === 'refused') return result.message ?? '无法保存，请检查修改内容和编辑权限。';
  return authorErrorDetail(result.detail ?? '读取或保存失败。');
}

function positionLabel(positionId: string, byId: ReadonlyMap<string, StoryPositionRow>): string {
  return byId.get(positionId)?.label ?? positionId;
}

function entriesFromConventions(raw: Record<string, unknown> | null | undefined): ConventionEntry[] {
  return Object.entries(raw ?? {}).map(([key, value], index) => ({
    id: `conv_${index}_${key}`,
    key,
    value: typeof value === 'string' ? value : JSON.stringify(value),
  }));
}

function parseConventionValue(raw: string): unknown {
  const trimmed = raw.trim();
  if (trimmed === 'true') return true;
  if (trimmed === 'false') return false;
  if (trimmed !== '' && /^-?\d+(?:\.\d+)?$/.test(trimmed)) return Number(trimmed);
  if ((trimmed.startsWith('{') && trimmed.endsWith('}')) || (trimmed.startsWith('[') && trimmed.endsWith(']'))) {
    try {
      return JSON.parse(trimmed);
    } catch {
      return raw;
    }
  }
  return raw;
}

function conventionsFromEntries(entries: readonly ConventionEntry[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const entry of entries) {
    const key = entry.key.trim();
    if (!key) continue;
    out[key] = parseConventionValue(entry.value);
  }
  return out;
}

function sortPositions(rows: readonly StoryPositionRow[]): StoryPositionRow[] {
  return [...rows].sort((a, b) => {
    const aNull = a.ordinal === null ? 1 : 0;
    const bNull = b.ordinal === null ? 1 : 0;
    if (aNull !== bNull) return aNull - bNull;
    if (a.ordinal !== null && b.ordinal !== null && a.ordinal !== b.ordinal) return a.ordinal - b.ordinal;
    return a.id.localeCompare(b.id);
  });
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
  const [entries, setEntries] = useState<ConventionEntry[]>([]);
  const [rawJson, setRawJson] = useState('{}');
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Position management state
  const [newPosLabel, setNewPosLabel] = useState('');
  const [newPosCalendar, setNewPosCalendar] = useState('');
  const [posBusy, setPosBusy] = useState(false);
  const [editingPosId, setEditingPosId] = useState<string | null>(null);
  const [editingPosLabel, setEditingPosLabel] = useState('');
  const [editingPosCalendar, setEditingPosCalendar] = useState('');

  const hydrate = (timeModel: StoryTimeModel) => {
    setModel({ kind: 'ready', value: timeModel });
    setCalendarName(timeModel.settings.calendar_name);
    setEraName(timeModel.settings.era_name);
    setSmallestUnit(timeModel.settings.smallest_unit);
    const conv = timeModel.settings.conventions ?? {};
    setEntries(entriesFromConventions(conv));
    setRawJson(JSON.stringify(conv, null, 2));
  };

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
      hydrate(result.timeModel);
    }).catch((reason: unknown) => {
      if (active) setModel({ kind: 'failed', detail: reason instanceof Error ? reason.message : '读取请求失败。' });
    });
    return () => { active = false; };
  }, [projectId]);

  const positions = useMemo(
    () => (model.kind === 'ready' ? sortPositions(model.value.positions) : []),
    [model],
  );
  const positionsById = useMemo(() => new Map(positions.map((position) => [position.id, position])), [positions]);
  const edges = model.kind === 'ready' ? model.value.position_edges : [];

  const syncEntries = (next: ConventionEntry[]) => {
    setEntries(next);
    setRawJson(JSON.stringify(conventionsFromEntries(next), null, 2));
  };

  const save = async () => {
    if (model.kind !== 'ready' || saving) return;
    const parsedConventions = conventionsFromEntries(entries);
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const result = await saveStoryTimeModel(projectId, {
        calendar_name: calendarName,
        era_name: eraName,
        smallest_unit: smallestUnit,
        conventions: parsedConventions,
        expected_revision_id: model.value.settings.revision_id,
        commit_message: '更新故事时间约定',
      });
      if (result.kind === 'ok') {
        setModel((current) => current.kind === 'ready'
          ? { ...current, value: { ...current.value, settings: result.settings } }
          : current);
        setRawJson(JSON.stringify(result.settings.conventions ?? {}, null, 2));
        setNotice(`已保存，修改记录：${result.commit.id}`);
        onSaved?.();
      } else if (result.kind === 'unknown-outcome') {
        setNotice(authorErrorDetail(result.detail));
        const refreshed = await fetchStoryTimeModel(projectId);
        if (refreshed.kind === 'ok') hydrate(refreshed.timeModel);
      } else {
        setError(errorMessage(result));
      }
    } catch (reason) {
      setNotice(reason instanceof Error ? reason.message : '保存结果未知；请重新读取核对。');
    } finally {
      setSaving(false);
    }
  };

  const handleAddPosition = async () => {
    if (model.kind !== 'ready' || !newPosLabel.trim() || posBusy) return;
    setPosBusy(true);
    setError('');
    const maxOrdinal = positions.reduce<number>((acc, p) => (p.ordinal !== null && p.ordinal > acc ? p.ordinal : acc), 0);
    const res = await createStoryPosition(projectId, {
      label: newPosLabel.trim(),
      calendar_label: newPosCalendar.trim(),
      ordinal: maxOrdinal + 1,
    });
    setPosBusy(false);
    if (res.kind !== 'ok') {
      setError(errorMessage(res));
      return;
    }
    setNewPosLabel('');
    setNewPosCalendar('');
    setModel((current) => current.kind === 'ready'
      ? { ...current, value: { ...current.value, positions: [...current.value.positions, res.position] } }
      : current);
    setNotice(`已登记故事位置「${res.position.label}」。`);
    onSaved?.();
  };

  const handleSavePositionEdit = async (positionId: string) => {
    if (!editingPosLabel.trim() || posBusy) return;
    setPosBusy(true);
    setError('');
    const res = await updateStoryPosition(projectId, positionId, {
      label: editingPosLabel.trim(),
      calendar_label: editingPosCalendar.trim(),
    });
    setPosBusy(false);
    if (res.kind !== 'ok') {
      setError(errorMessage(res));
      return;
    }
    setEditingPosId(null);
    setModel((current) => current.kind === 'ready'
      ? {
          ...current,
          value: {
            ...current.value,
            positions: current.value.positions.map((p) => (p.id === positionId ? res.position : p)),
          },
        }
      : current);
    setNotice(`已更新故事位置「${res.position.label}」。`);
    onSaved?.();
  };

  const handleMovePosition = async (index: number, direction: -1 | 1) => {
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= positions.length || posBusy) return;
    const reordered = [...positions];
    const [moved] = reordered.splice(index, 1);
    reordered.splice(targetIndex, 0, moved);
    setPosBusy(true);
    setError('');
    const updates = await Promise.all(
      reordered.map((pos, idx) => updateStoryPosition(projectId, pos.id, { ordinal: idx + 1 })),
    );
    setPosBusy(false);
    const failed = updates.find((item) => item.kind !== 'ok');
    if (failed) {
      setError(errorMessage(failed));
      return;
    }
    const nextPositions = updates
      .filter((item): item is { kind: 'ok'; position: StoryPositionRow } => item.kind === 'ok')
      .map((item) => item.position);
    setModel((current) => current.kind === 'ready'
      ? { ...current, value: { ...current.value, positions: nextPositions } }
      : current);
    setNotice('已调整故事位置顺序。');
    onSaved?.();
  };

  if (model.kind === 'loading') return <p role="status" className="text-ui text-ink-3">正在读取项目时间约定…</p>;
  if (model.kind === 'failed') return <p role="alert" className="text-ui text-red">{authorErrorDetail(model.detail)}</p>;

  return (
    <div className="min-h-0 flex-1 overflow-auto text-ui" data-testid="story-time-model-panel">
      <section aria-labelledby="story-time-settings-title" className="rounded-card border border-line bg-surface p-4">
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <h3 id="story-time-settings-title" className="font-semibold">项目时间约定</h3>
            <p className="mt-1 text-meta text-ink-3">
              设置故事使用的历法、纪元和最小时间单位。先后顺序以你连接的时间点为准。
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

        <div className="mt-4 space-y-2 rounded-control border border-line-soft bg-inset/50 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-meta font-semibold text-ink-2">自定义时间约定（键 / 值）</span>
            <Button
              size="xs"
              variant="quiet"
              onClick={() => syncEntries([...entries, { id: `conv_new_${Date.now()}`, key: '', value: '' }])}
            >
              添加时间约定
            </Button>
          </div>
          {entries.length === 0 ? (
            <p className="text-meta text-ink-3">暂无额外时间约定，可点击「添加时间约定」新增条目。</p>
          ) : (
            <ul className="space-y-2">
              {entries.map((entry, idx) => (
                <li key={entry.id} className="flex flex-wrap items-center gap-2">
                  <ProjectTextField
                    label={`约定键 ${idx + 1}`}
                    ariaLabel={`约定键 ${idx + 1}`}
                    labelClassName="sr-only"
                    className="w-40"
                    inputClassName="bg-surface h-8 text-meta"
                    placeholder="字段名（如 month_length）"
                    value={entry.key}
                    onChange={(key) => syncEntries(entries.map((item) => (item.id === entry.id ? { ...item, key } : item)))}
                  />
                  <ProjectTextField
                    label={`约定值 ${idx + 1}`}
                    ariaLabel={`约定值 ${idx + 1}`}
                    labelClassName="sr-only"
                    className="min-w-0 flex-1"
                    inputClassName="bg-surface h-8 text-meta"
                    placeholder="值（文本、数字或布尔）"
                    value={entry.value}
                    onChange={(value) => syncEntries(entries.map((item) => (item.id === entry.id ? { ...item, value } : item)))}
                  />
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`移除约定 ${idx + 1}`}
                    onClick={() => syncEntries(entries.filter((item) => item.id !== entry.id))}
                  >
                    移除
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <details className="pt-1">
            <summary className="cursor-pointer text-meta text-ink-3">高级：查看 / 编辑原始 JSON</summary>
            <ProjectTextAreaField
              className="mt-2"
              label="其他时间约定（JSON 对象）"
              rows={4}
              textareaClassName="min-h-20 rounded-chip bg-surface px-2 py-1.5 font-mono text-meta text-ink"
              value={rawJson}
              onChange={(text) => {
                setRawJson(text);
                try {
                  const parsed: unknown = JSON.parse(text);
                  if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                    setEntries(entriesFromConventions(parsed as Record<string, unknown>));
                    setError('');
                  }
                } catch {
                  // Keep raw draft while typing until valid JSON
                }
              }}
              spellCheck={false}
            />
          </details>
        </div>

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
          可手动新建、编辑标签并调整先后顺序；也可由助手按你的指示登记并连接因果。
        </p>

        <div className="mt-3 flex flex-wrap items-end gap-2 rounded-control border border-line-soft bg-inset/50 p-3">
          <ProjectTextField
            label="新位置名称"
            ariaLabel="新位置名称"
            className="min-w-40 flex-1"
            inputClassName="bg-surface h-8 text-meta"
            placeholder="例如：雨夜启程"
            value={newPosLabel}
            onChange={setNewPosLabel}
          />
          <ProjectTextField
            label="历法标注（可选）"
            ariaLabel="新位置历法标注"
            className="w-40"
            inputClassName="bg-surface h-8 text-meta"
            placeholder="例如：天启三年春"
            value={newPosCalendar}
            onChange={setNewPosCalendar}
          />
          <Button
            size="sm"
            disabled={posBusy || !newPosLabel.trim()}
            onClick={() => void handleAddPosition()}
          >
            新增故事位置
          </Button>
        </div>

        {positions.length ? (
          <ul className="mt-3 divide-y divide-line-soft">
            {positions.map((position, index) => (
              <li key={position.id} className="flex flex-wrap items-center gap-2 py-2 first:pt-0">
                {editingPosId === position.id ? (
                  <>
                    <ProjectTextField
                      label="编辑位置名称"
                      ariaLabel={`编辑位置名称 ${position.label}`}
                      labelClassName="sr-only"
                      className="min-w-40 flex-1"
                      inputClassName="bg-inset h-8 text-meta"
                      value={editingPosLabel}
                      onChange={setEditingPosLabel}
                    />
                    <ProjectTextField
                      label="编辑历法标注"
                      ariaLabel={`编辑历法标注 ${position.label}`}
                      labelClassName="sr-only"
                      className="w-36"
                      inputClassName="bg-inset h-8 text-meta"
                      placeholder="历法标注"
                      value={editingPosCalendar}
                      onChange={setEditingPosCalendar}
                    />
                    <Button size="xs" variant="primary" disabled={posBusy || !editingPosLabel.trim()} onClick={() => void handleSavePositionEdit(position.id)}>
                      保存
                    </Button>
                    <Button size="xs" variant="quiet" onClick={() => setEditingPosId(null)}>
                      取消
                    </Button>
                  </>
                ) : (
                  <>
                    <span className="font-medium text-ink">{position.label}</span>
                    {position.calendar_label ? (
                      <span className="rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-2">{position.calendar_label}</span>
                    ) : null}
                    {position.ordinal === null ? (
                      <span className="rounded-chip bg-inset px-2 py-0.5 text-meta text-ink-3">顺序未定</span>
                    ) : (
                      <span className="rounded-chip bg-accent-tint px-2 py-0.5 font-mono text-meta text-accent-ink numeric">指定序号 {position.ordinal}</span>
                    )}
                    {position.chapter_id ? (
                      <span className="rounded-chip border border-line-soft bg-page px-2 py-0.5 font-mono text-meta text-ink-3">章节 {position.chapter_id}</span>
                    ) : null}
                    <div className="ml-auto flex items-center gap-1">
                      <Button
                        size="xs"
                        variant="quiet"
                        aria-label={`上移 ${position.label}`}
                        disabled={posBusy || index === 0}
                        onClick={() => void handleMovePosition(index, -1)}
                      >
                        上移
                      </Button>
                      <Button
                        size="xs"
                        variant="quiet"
                        aria-label={`下移 ${position.label}`}
                        disabled={posBusy || index === positions.length - 1}
                        onClick={() => void handleMovePosition(index, 1)}
                      >
                        下移
                      </Button>
                      <Button
                        size="xs"
                        variant="quiet"
                        aria-label={`编辑 ${position.label}`}
                        disabled={posBusy}
                        onClick={() => {
                          setEditingPosId(position.id);
                          setEditingPosLabel(position.label);
                          setEditingPosCalendar(position.calendar_label);
                        }}
                      >
                        编辑
                      </Button>
                    </div>
                  </>
                )}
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
