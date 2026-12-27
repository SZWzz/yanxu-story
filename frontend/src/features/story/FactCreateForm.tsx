import { useMemo, useState } from 'react';

import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { fetchEntities, type StoryEntityRow } from '../../services/story';
import type { StoryWriteOutcome } from '../../state/story';

export function FactCreateForm({
  projectId,
  entities,
  loadingInitial,
  busy,
  onSubmit,
}: {
  projectId: string;
  entities: readonly StoryEntityRow[];
  loadingInitial: boolean;
  busy: boolean;
  onSubmit: (args: {
    subject_entity_id: string;
    predicate: string;
    object_entity_id?: string;
    object_value?: string;
  }) => Promise<StoryWriteOutcome>;
}) {
  const [subject, setSubject] = useState('');
  const [subjectLabel, setSubjectLabel] = useState('');
  const [predicate, setPredicate] = useState('');
  const [objectText, setObjectText] = useState('');
  const [objectEntity, setObjectEntity] = useState<{ id: string; name: string } | null>(null);

  const [subjectQuery, setSubjectQuery] = useState('');
  const [subjectResults, setSubjectResults] = useState<StoryEntityRow[] | null>(null);
  const [searchingSubject, setSearchingSubject] = useState(false);

  const [objectPickerOpen, setObjectPickerOpen] = useState(false);
  const [objectQuery, setObjectQuery] = useState('');
  const [objectResults, setObjectResults] = useState<StoryEntityRow[]>([]);
  const [searchingObject, setSearchingObject] = useState(false);

  const subjectOptions = useMemo(() => {
    const base = subjectResults ?? entities;
    const seen = new Set<string>();
    const options: Array<{ id: string; label: string }> = [];
    for (const row of base) {
      if (seen.has(row.id)) continue;
      seen.add(row.id);
      options.push({ id: row.id, label: row.name });
    }
    if (subject && !seen.has(subject)) {
      options.unshift({ id: subject, label: subjectLabel || subject });
    }
    return options;
  }, [entities, subject, subjectLabel, subjectResults]);

  const runSubjectSearch = async () => {
    setSearchingSubject(true);
    const q = subjectQuery.trim();
    const res = await fetchEntities(projectId, {
      ...(q ? { q } : { status: 'active' }),
      limit: 50,
      offset: 0,
    });
    setSearchingSubject(false);
    if (res.kind === 'ok') {
      setSubjectResults(res.entities);
    }
  };

  const runObjectSearch = async () => {
    setSearchingObject(true);
    const q = objectQuery.trim();
    const res = await fetchEntities(projectId, {
      ...(q ? { q } : { status: 'active' }),
      limit: 50,
      offset: 0,
    });
    setSearchingObject(false);
    if (res.kind === 'ok') {
      setObjectResults(res.entities);
    }
  };

  const submit = async () => {
    if (!subject || !predicate.trim() || busy) return;
    const outcome = await onSubmit({
      subject_entity_id: subject,
      predicate: predicate.trim(),
      ...(objectEntity
        ? { object_entity_id: objectEntity.id }
        : objectText.trim()
          ? { object_value: objectText.trim() }
          : {}),
    });
    if (outcome === 'ok') {
      setSubject('');
      setSubjectLabel('');
      setPredicate('');
      setObjectText('');
      setObjectEntity(null);
      setObjectPickerOpen(false);
    }
  };

  if (loadingInitial && entities.length === 0 && !subjectResults) {
    return (
      <p role="status" className="border-t border-line pt-2 text-ui text-ink-3">
        正在加载设定名录…
      </p>
    );
  }

  if (entities.length === 0 && (!subjectResults || subjectResults.length === 0) && !subject) {
    return (
      <p className="border-t border-line pt-2 text-ui text-ink-3">
        登记事实要先有主体：请先在「资料库」新建至少一条设定，再回来登记事实。
      </p>
    );
  }

  return (
    <div className="space-y-2 border-t border-line pt-2 text-ui">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-[minmax(9rem,13rem)_minmax(6rem,9rem)_minmax(0,1fr)_auto] sm:items-end">
        <ProjectSelect
          label="事实主体"
          ariaLabel="事实主体"
          labelClassName="sr-only"
          className="w-full min-w-0"
          value={subject}
          placeholder="选择主体"
          options={subjectOptions}
          onChange={(nextId) => {
            setSubject(nextId ?? '');
            const matched = subjectOptions.find((item) => item.id === nextId);
            setSubjectLabel(matched?.label ?? '');
          }}
        />
        <ProjectTextField
          label="事实谓语"
          ariaLabel="事实谓语"
          labelClassName="sr-only"
          className="w-full min-w-0"
          inputClassName="bg-inset"
          value={predicate}
          onChange={setPredicate}
          placeholder="守着 / 认识"
        />
        {objectEntity ? (
          <div className="flex h-8 min-w-0 items-center gap-2 rounded-control border border-line bg-inset px-2">
            <span className="min-w-0 flex-1 truncate font-medium text-ink">{objectEntity.name}</span>
            <Button
              size="xs"
              variant="quiet"
              aria-label="清除客体设定"
              onClick={() => setObjectEntity(null)}
            >
              ×
            </Button>
          </div>
        ) : (
          <ProjectTextField
            label="事实对象"
            ariaLabel="事实对象"
            labelClassName="sr-only"
            className="min-w-0 flex-1"
            inputClassName="bg-inset"
            value={objectText}
            onChange={setObjectText}
            placeholder="对象（设定名或一句话）"
          />
        )}
        <Button
          size="sm"
          className="justify-self-start sm:justify-self-end"
          onClick={() => void submit()}
          disabled={!subject || !predicate.trim() || busy}
        >
          登记事实
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2 text-meta">
        <ProjectTextField
          label="搜索事实主体"
          ariaLabel="搜索事实主体"
          labelClassName="sr-only"
          className="w-44"
          inputClassName="bg-inset h-7 text-meta"
          value={subjectQuery}
          onChange={setSubjectQuery}
          placeholder="按名字搜主体（全库）"
        />
        <Button size="xs" variant="quiet" disabled={searchingSubject} onClick={() => void runSubjectSearch()}>
          {searchingSubject ? '搜索中…' : '搜索主体'}
        </Button>
        {subjectResults !== null ? (
          <Button
            size="xs"
            variant="quiet"
            onClick={() => {
              setSubjectQuery('');
              setSubjectResults(null);
            }}
          >
            重置主体列表
          </Button>
        ) : null}
        <Button
          size="xs"
          variant="quiet"
          aria-expanded={objectPickerOpen}
          onClick={() => setObjectPickerOpen((open) => !open)}
        >
          {objectPickerOpen ? '收起客体搜索' : '关联设定客体'}
        </Button>
      </div>

      {objectPickerOpen ? (
        <div className="grid gap-2 rounded-control border border-line-soft bg-inset p-2 text-meta">
          <div className="flex flex-wrap items-center gap-2">
            <ProjectTextField
              label="搜索事实客体"
              ariaLabel="搜索事实客体"
              labelClassName="sr-only"
              className="min-w-40 flex-1"
              inputClassName="bg-surface h-7 text-meta"
              value={objectQuery}
              onChange={setObjectQuery}
              placeholder="搜索要关联为客体的设定"
            />
            <Button size="xs" variant="quiet" disabled={searchingObject} onClick={() => void runObjectSearch()}>
              {searchingObject ? '搜索中…' : '搜索客体'}
            </Button>
          </div>
          {objectResults.length > 0 ? (
            <ul className="max-h-32 space-y-1 overflow-auto" aria-label="客体搜索结果">
              {objectResults.map((row) => (
                <li key={row.id} className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate text-ink">{row.name}</span>
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`选为客体 ${row.name}`}
                    onClick={() => {
                      setObjectEntity({ id: row.id, name: row.name });
                      setObjectText('');
                      setObjectPickerOpen(false);
                    }}
                  >
                    选用
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-ink-3">输入关键词点击「搜索客体」从全库设定中选择。</p>
          )}
        </div>
      ) : null}
    </div>
  );
}
