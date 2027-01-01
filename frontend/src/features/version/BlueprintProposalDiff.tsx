import { useEffect, useState, type ReactNode } from 'react';
import { fetchEntity } from '../../services/story';
import { styleOptionLabel } from '../blueprint/styleOptions';

import type {
  BlueprintContent,
  BlueprintCharacterVoiceCard,
  BlueprintReference,
  BlueprintThreadPlan,
} from '../blueprint/types';
import { fieldLabel, shortId } from './diffLabels';

export interface BlueprintProposalLabels {
  entityNames?: Map<string, string>;
  chapterTitles?: Map<string, string>;
}

type RecordValue = Record<string, unknown>;

const IGNORED_FIELDS = new Set(['kind']);

function isRecord(value: unknown): value is RecordValue {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function textOf(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value === null || value === undefined) return '';
  return String(value);
}

function entityLabel(value: unknown, labels: BlueprintProposalLabels): string {
  if (value === null || value === undefined || value === '') return '未指定';
  const id = String(value);
  return labels.entityNames?.get(id) ?? shortId(id);
}

function chapterLabel(value: unknown, labels: BlueprintProposalLabels): string {
  const id = String(value ?? '');
  return labels.chapterTitles?.get(id) ?? shortId(id);
}

function threadLabel(value: unknown): string {
  return `故事线 ${shortId(value)}`;
}

function referenceLabel(reference: BlueprintReference): string {
  return reference.kind === 'entity'
    ? `人物 ${shortId(reference.id)}`
    : `故事线 ${shortId(reference.id)}`;
}

function itemKey(item: unknown, index: number, keyField: string): string {
  if (isRecord(item)) {
    const value = item[keyField] ?? item.id;
    if (typeof value === 'string' && value) return value;
  }
  return `第 ${index + 1} 条`;
}

function itemText(item: unknown, field: 'text' | 'note'): string {
  if (!isRecord(item)) return textOf(item);
  return textOf(item[field]);
}

function FieldCard({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section className="min-w-0 rounded-control border border-line bg-surface px-3 py-2.5 [overflow-wrap:anywhere]">
      <h3 className="text-ui font-semibold text-ink-2">{label}</h3>
      <div className="mt-2 text-ui">{children}</div>
    </section>
  );
}

function TextChange({ before, after }: { before: unknown; after: unknown }) {
  const left = textOf(before);
  const right = textOf(after);
  const inline = left.length <= 48
    && right.length <= 48
    && !left.includes('\n')
    && !right.includes('\n');
  if (inline) {
    return (
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-meta text-ink-3">当前</span>
        <span className="text-ink-2">{left || '—'}</span>
        <span aria-hidden="true" className="text-ink-3">→</span>
        <span className="text-meta text-ink-3">这版</span>
        <span className="text-ink">{right || '—'}</span>
      </p>
    );
  }
  return (
    <div className="grid gap-2">
      <div>
        <p className="text-meta text-ink-3">当前</p>
        <p className="mt-1 whitespace-pre-wrap break-words text-ink-2">{left || '—'}</p>
      </div>
      <div>
        <p className="text-meta text-ink-3">这版</p>
        <p className="mt-1 whitespace-pre-wrap break-words text-ink">{right || '—'}</p>
      </div>
    </div>
  );
}

function EntityChange({
  before,
  after,
  labels,
}: {
  before: unknown;
  after: unknown;
  labels: BlueprintProposalLabels;
}) {
  return (
    <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
      <span className="text-meta text-ink-3">当前</span>
      <span className="text-ink-2">{entityLabel(before, labels)}</span>
      <span aria-hidden="true" className="text-ink-3">→</span>
      <span className="text-meta text-ink-3">这版</span>
      <span className="text-ink">{entityLabel(after, labels)}</span>
    </p>
  );
}

function TextItemList({
  before,
  after,
  keyField,
  textField,
}: {
  before: unknown;
  after: unknown;
  keyField: string;
  textField: 'text' | 'note';
}) {
  const left = Array.isArray(before) ? before : [];
  const right = Array.isArray(after) ? after : [];
  const leftMap = new Map(left.map((item, index) => [itemKey(item, index, keyField), item]));
  const rightMap = new Map(right.map((item, index) => [itemKey(item, index, keyField), item]));
  const rows: ReactNode[] = [];
  let unchanged = 0;

  for (const [key, item] of rightMap) {
    const previous = leftMap.get(key);
    if (previous === undefined) {
      rows.push(
        <li key={`add-${key}`} className="flex items-start gap-2">
          <span className="mt-1 shrink-0 rounded-chip bg-green/15 px-1.5 text-meta text-green">新增</span>
          <span className="min-w-0 break-words text-ink">{itemText(item, textField) || key}</span>
        </li>,
      );
      continue;
    }
    if (JSON.stringify(previous) === JSON.stringify(item)) {
      unchanged += 1;
      continue;
    }
    rows.push(
      <li key={`change-${key}`} className="flex items-start gap-2">
        <span className="mt-1 shrink-0 rounded-chip bg-orange/15 px-1.5 text-meta text-orange">改写</span>
        <div className="min-w-0 flex-1">
          <TextChange before={itemText(previous, textField)} after={itemText(item, textField)} />
        </div>
      </li>,
    );
  }
  for (const [key, item] of leftMap) {
    if (rightMap.has(key)) continue;
    rows.push(
      <li key={`remove-${key}`} className="flex items-start gap-2">
        <span className="mt-1 shrink-0 rounded-chip bg-red/10 px-1.5 text-meta text-red">移除</span>
        <span className="min-w-0 break-words text-ink-2 line-through">
          {itemText(item, textField) || key}
        </span>
      </li>,
    );
  }

  if (rows.length === 0) {
    return <p className="text-meta text-ink-3">条目顺序有调整。</p>;
  }
  return (
    <div className="grid gap-2">
      <ul className="grid gap-2">{rows}</ul>
      {unchanged > 0 ? (
        <p className="text-meta text-ink-3">其余 {unchanged} 条未变。</p>
      ) : null}
    </div>
  );
}

function ThreadPlanList({
  before,
  after,
}: {
  before: unknown;
  after: unknown;
}) {
  const left = Array.isArray(before) ? before as BlueprintThreadPlan[] : [];
  const right = Array.isArray(after) ? after as BlueprintThreadPlan[] : [];
  const leftMap = new Map(left.map((item) => [item.thread_id, item]));
  const rightMap = new Map(right.map((item) => [item.thread_id, item]));
  const rows: ReactNode[] = [];
  let unchanged = 0;

  for (const [threadId, item] of rightMap) {
    const previous = leftMap.get(threadId);
    if (previous === undefined) {
      rows.push(
        <li key={`add-${threadId}`} className="flex items-start gap-2">
          <span className="mt-1 shrink-0 rounded-chip bg-green/15 px-1.5 text-meta text-green">新增</span>
          <div className="min-w-0">
            <p className="text-meta text-ink-3">{threadLabel(threadId)}</p>
            <p className="break-words text-ink">{item.note || '—'}</p>
          </div>
        </li>,
      );
      continue;
    }
    if (previous.note === item.note) {
      unchanged += 1;
      continue;
    }
    rows.push(
      <li key={`change-${threadId}`} className="flex items-start gap-2">
        <span className="mt-1 shrink-0 rounded-chip bg-orange/15 px-1.5 text-meta text-orange">改写</span>
        <div className="min-w-0 flex-1">
          <p className="text-meta text-ink-3">{threadLabel(threadId)}</p>
          <TextChange before={previous.note} after={item.note} />
        </div>
      </li>,
    );
  }
  for (const [threadId, item] of leftMap) {
    if (rightMap.has(threadId)) continue;
    rows.push(
      <li key={`remove-${threadId}`} className="flex items-start gap-2">
        <span className="mt-1 shrink-0 rounded-chip bg-red/10 px-1.5 text-meta text-red">移除</span>
        <div className="min-w-0">
          <p className="text-meta text-ink-3">{threadLabel(threadId)}</p>
          <p className="break-words text-ink-2 line-through">{item.note || '—'}</p>
        </div>
      </li>,
    );
  }
  if (rows.length === 0) return <p className="text-meta text-ink-3">故事线安排没有变化。</p>;
  return (
    <div className="grid gap-2">
      <ul className="grid gap-2">{rows}</ul>
      {unchanged > 0 ? <p className="text-meta text-ink-3">其余 {unchanged} 条未变。</p> : null}
    </div>
  );
}

function ChapterNoteList({
  before,
  after,
  labels,
}: {
  before: unknown;
  after: unknown;
  labels: BlueprintProposalLabels;
}) {
  const left = Array.isArray(before) ? before as RecordValue[] : [];
  const right = Array.isArray(after) ? after as RecordValue[] : [];
  const leftMap = new Map(left.map((item) => [String(item.chapter_id ?? ''), item]));
  const rightMap = new Map(right.map((item) => [String(item.chapter_id ?? ''), item]));
  const rows: ReactNode[] = [];
  for (const [chapterId, item] of rightMap) {
    const previous = leftMap.get(chapterId);
    if (previous === undefined) {
      rows.push(
        <li key={`add-${chapterId}`} className="flex items-start gap-2">
          <span className="mt-1 shrink-0 rounded-chip bg-green/15 px-1.5 text-meta text-green">新增</span>
          <div className="min-w-0">
            <p className="text-meta text-ink-3">{chapterLabel(chapterId, labels)}</p>
            <p className="break-words text-ink">{textOf(item.note) || '—'}</p>
          </div>
        </li>,
      );
      continue;
    }
    if (textOf(previous.note) === textOf(item.note)) continue;
    rows.push(
      <li key={`change-${chapterId}`} className="flex items-start gap-2">
        <span className="mt-1 shrink-0 rounded-chip bg-orange/15 px-1.5 text-meta text-orange">改写</span>
        <div className="min-w-0 flex-1">
          <p className="text-meta text-ink-3">{chapterLabel(chapterId, labels)}</p>
          <TextChange before={previous.note} after={item.note} />
        </div>
      </li>,
    );
  }
  for (const [chapterId, item] of leftMap) {
    if (rightMap.has(chapterId)) continue;
    rows.push(
      <li key={`remove-${chapterId}`} className="flex items-start gap-2">
        <span className="mt-1 shrink-0 rounded-chip bg-red/10 px-1.5 text-meta text-red">移除</span>
        <div className="min-w-0">
          <p className="text-meta text-ink-3">{chapterLabel(chapterId, labels)}</p>
          <p className="break-words text-ink-2 line-through">{textOf(item.note) || '—'}</p>
        </div>
      </li>,
    );
  }
  if (rows.length === 0) return <p className="text-meta text-ink-3">章节备注没有变化。</p>;
  return <ul className="grid gap-2">{rows}</ul>;
}

function ReferenceList({ before, after }: { before: unknown; after: unknown }) {
  const left = Array.isArray(before) ? before as BlueprintReference[] : [];
  const right = Array.isArray(after) ? after as BlueprintReference[] : [];
  const keyOf = (item: BlueprintReference) => `${item.kind}:${item.id}`;
  const leftMap = new Map(left.map((item) => [keyOf(item), item]));
  const rightMap = new Map(right.map((item) => [keyOf(item), item]));
  const added = [...rightMap.values()].filter((item) => !leftMap.has(keyOf(item)));
  const removed = [...leftMap.values()].filter((item) => !rightMap.has(keyOf(item)));
  if (added.length === 0 && removed.length === 0) {
    return <p className="text-meta text-ink-3">资料引用顺序有调整。</p>;
  }
  return (
    <ul className="grid gap-2">
      {added.map((item) => (
        <li key={`add-${keyOf(item)}`} className="flex items-start gap-2">
          <span className="mt-1 shrink-0 rounded-chip bg-green/15 px-1.5 text-meta text-green">新增</span>
          <span className="break-words text-ink">{referenceLabel(item)}</span>
        </li>
      ))}
      {removed.map((item) => (
        <li key={`remove-${keyOf(item)}`} className="flex items-start gap-2">
          <span className="mt-1 shrink-0 rounded-chip bg-red/10 px-1.5 text-meta text-red">移除</span>
          <span className="break-words text-ink-2 line-through">{referenceLabel(item)}</span>
        </li>
      ))}
    </ul>
  );
}

function IdListChange({
  before,
  after,
  labels,
}: {
  before: unknown;
  after: unknown;
  labels: BlueprintProposalLabels;
}) {
  const left = Array.isArray(before) ? before.map(String) : [];
  const right = Array.isArray(after) ? after.map(String) : [];
  const added = right.filter((id) => !left.includes(id));
  const removed = left.filter((id) => !right.includes(id));
  if (added.length === 0 && removed.length === 0) {
    return <p className="text-meta text-ink-3">出场人物顺序有调整。</p>;
  }
  return (
    <ul className="grid gap-2">
      {added.map((id) => (
        <li key={`add-${id}`} className="flex items-start gap-2">
          <span className="mt-1 shrink-0 rounded-chip bg-green/15 px-1.5 text-meta text-green">新增</span>
          <span className="break-words text-ink">{entityLabel(id, labels)}</span>
        </li>
      ))}
      {removed.map((id) => (
        <li key={`remove-${id}`} className="flex items-start gap-2">
          <span className="mt-1 shrink-0 rounded-chip bg-red/10 px-1.5 text-meta text-red">移除</span>
          <span className="break-words text-ink-2 line-through">{entityLabel(id, labels)}</span>
        </li>
      ))}
    </ul>
  );
}

const nestedLabels: Record<string, string> = {
  id: '编号', thread_id: '故事线', chapter_id: '章节',
  style_profile: '写作风格', structure: '全书大纲', outline: '本章大纲', scene_beats: '场景', beat_kind: '场景类型', action: '行动',
  subtext: '潜台词', outcome: '结果', plugin_fields: '扩展内容', style_guide: '文风',
  character_voices: '人物声音', voice_profiles: '人物声音', reference_isolation: '参考隔离',
};

function readableLabel(key: string) {
  return Object.hasOwn(nestedLabels, key) ? nestedLabels[key] : fieldLabel(key);
}

/** Some fields are lists of structured scenes or arbitrary plugin data. A count
 * cannot convey replacements, removals or reordering inside them. */
function FullValue({ value, compactIds = false }: { value: unknown; compactIds?: boolean }): ReactNode {
  if (Array.isArray(value)) {
    if (!value.length) return '空列表';
    return <ol className="list-decimal space-y-1 pl-5">{value.map((item, i) =>
      <li key={i}><FullValue value={item} compactIds={compactIds}/></li>)}</ol>;
  }
  if (isRecord(value)) {
    if (!Object.keys(value).length) return '空白';
    return <dl>{Object.entries(value).map(([key, item]) => (
      <div key={key}>
        <dt className="text-meta text-ink-3">{readableLabel(key)}</dt>
        <dd className="pl-2"><FullValue value={item} compactIds={compactIds}/></dd>
      </div>
    ))}</dl>;
  }
  if (value === undefined) return '无此项';
  if (value === null) return '未指定';
  if (compactIds && typeof value === 'string' && /^(ent|thread|chapter)_[a-f0-9]{20,}$/i.test(value)) {
    return <span title={value}>{shortId(value)}</span>;
  }
  return <span className="whitespace-pre-wrap">{textOf(value) || '空白'}</span>;
}

function FullChange({ before, after, compactIds }: { before: unknown; after: unknown; compactIds?: boolean }) {
  return <div className="grid min-w-0 gap-2 @xl:grid-cols-2">
    <div className="min-w-0 text-ink-2"><p className="text-meta text-ink-3">当前</p><FullValue value={before} compactIds={compactIds}/></div>
    <div className="min-w-0 text-ink"><p className="text-meta text-ink-3">这版</p><FullValue value={after} compactIds={compactIds}/></div>
  </div>;
}

function CompleteList({before, after}: {before: unknown; after: unknown}) {
  const [open, setOpen] = useState(false);
  return (
    <details className="mt-2" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-meta text-ink-2">查看完整顺序和内容</summary>
      {open && <FullChange compactIds before={before} after={after}/>}
    </details>
  );
}

function VoiceName({ id, labels, projectId }: { id: string; labels: BlueprintProposalLabels; projectId?: string }) {
  const name = labels.entityNames?.get(id);
  const [resolved, setResolved] = useState<string>();
  useEffect(() => {
    if (!projectId || name) return;
    let active = true;
    void fetchEntity(projectId, id).then(result => {
      if (active && result.kind === 'ok' && result.entity.project_id === projectId
        && result.entity.id === id && result.entity.kind === 'character') setResolved(result.entity.name);
    }).catch(() => {});
    return () => { active = false; };
  }, [id, name, projectId]);
  return <>{name || resolved || '角色待核对'} · <span className="text-meta text-ink-3">{id}</span></>;
}

function VoiceChanges({ before = [], after = [], labels, projectId }: {
  before?: BlueprintCharacterVoiceCard[]; after?: BlueprintCharacterVoiceCard[];
  labels: BlueprintProposalLabels; projectId?: string;
}) {
  const left = new Map(before.map(card => [card.entity_id, card]));
  const right = new Map(after.map(card => [card.entity_id, card]));
  const ids = [...new Set([...right.keys(), ...left.keys()])];
  const common = after.filter(card => left.has(card.entity_id));
  const reordered = before.filter(card => right.has(card.entity_id))
    .some((card, i) => card.entity_id !== common[i]?.entity_id);
  return <div className="space-y-2">
    {reordered && <p>声音卡顺序有调整。</p>}
    {ids.map(id => {
      const previous = left.get(id);
      const next = right.get(id);
      const changed = (['speech_traits', 'catchphrases', 'taboo_phrases'] as const)
        .filter(key => JSON.stringify(previous?.[key]) !== JSON.stringify(next?.[key]));
      if (!changed.length) return null;
      return <div key={id} className="space-y-1">
        <h4 className="font-medium">{!previous ? '新增 · ' : !next ? '移除 · ' : ''}
          <VoiceName key={projectId} id={id} labels={labels} projectId={projectId}/></h4>
        {changed.map(key => <div key={key}>
          <p className="text-meta text-ink-2">{fieldLabel(key)}</p>
          <FullChange before={previous?.[key]} after={next?.[key]}/>
        </div>)}
      </div>;
    })}
  </div>;
}

function renderField(
  key: string,
  before: unknown,
  after: unknown,
  labels: BlueprintProposalLabels,
): ReactNode {
  if (key === 'pov_entity_id') {
    return <EntityChange before={before} after={after} labels={labels} />;
  }
  if (key === 'participant_entity_ids') {
    return <IdListChange before={before} after={after} labels={labels} />;
  }
  if (key === 'goals' || key === 'outline') {
    return <TextItemList before={before} after={after} keyField="id" textField="text" />;
  }
  if (key === 'thread_plans') {
    return <ThreadPlanList before={before} after={after} />;
  }
  if (key === 'chapter_notes') {
    return <ChapterNoteList before={before} after={after} labels={labels} />;
  }
  if (key === 'references') {
    return <ReferenceList before={before} after={after} />;
  }
  if ((key === 'style_profile' || key === 'reference_isolation') && isRecord(before) && isRecord(after)) {
    const changed = [...new Set([...Object.keys(before), ...Object.keys(after)])]
      .filter(field => JSON.stringify(before[field]) !== JSON.stringify(after[field]));
    return <div className="grid gap-2">{changed.map(field => <div key={field}>
      <p className="text-meta text-ink-2">{fieldLabel(field)}</p>
      <FullChange before={styleOptionLabel(field, before[field])} after={styleOptionLabel(field, after[field])}/>
    </div>)}</div>;
  }
  if (Array.isArray(before) || Array.isArray(after) || isRecord(before) || isRecord(after)) {
    return <FullChange before={before} after={after} />;
  }
  return <TextChange before={before} after={after} />;
}

export function BlueprintProposalDiff({
  before,
  after,
  labels = {},
  projectId,
  unavailableVoices,
}: {
  before: BlueprintContent;
  after: BlueprintContent;
  labels?: BlueprintProposalLabels;
  projectId?: string;
  unavailableVoices?: number;
}) {
  const left = (before ?? {}) as unknown as RecordValue;
  const right = (after ?? {}) as unknown as RecordValue;
  const keys = [...new Set([...Object.keys(left), ...Object.keys(right)])]
    .filter((key) => !IGNORED_FIELDS.has(key))
    .filter((key) => JSON.stringify(left[key]) !== JSON.stringify(right[key]));
  if (keys.length === 0) {
    return <p className="text-ui text-ink-3">这一版与当前蓝图没有差异。</p>;
  }
  return (
    <div className="grid min-w-0 gap-2">
      <p className="text-meta text-ink-3">{keys.length === 1
        ? '这次只改了' + readableLabel(keys[0]) + '。'
        : '共 ' + keys.length + ' 项变化，请逐项核对。'}</p>
      {before.kind === 'book' && <p className="text-meta text-ink-2">
        采用后请复核旧版资料清单。已保存资料和正文保持原样。
      </p>}
      {!!unavailableVoices && <p className="text-meta text-orange">有 {unavailableVoices} 张旧声音卡暂时找不到对应角色，请核对。</p>}
      {keys.map((key) => (
        <FieldCard key={key} label={readableLabel(key)}>
          {key === 'character_voice_cards' && before.kind === 'book' && after.kind === 'book'
            ? <VoiceChanges before={before.character_voice_cards} after={after.character_voice_cards}
                labels={labels} projectId={projectId}/>
            : renderField(key, left[key], right[key], labels)}
          {['participant_entity_ids', 'goals', 'outline', 'thread_plans', 'chapter_notes', 'references'].includes(key) && (
            <CompleteList before={left[key]} after={right[key]}/>
          )}
        </FieldCard>
      ))}
    </div>
  );
}
