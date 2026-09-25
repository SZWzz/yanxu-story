import { useEffect, useMemo, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { useDocumentsStore } from '../../state/documents';
import { useLayoutStore } from '../../state/layout';
import { FACT_STATUSES } from '../../services/story';
import { useStoryStore, type StoryFace } from '../../state/story';
import { HistoryPanel } from './HistoryPanel';
import { MemoryPanel } from './MemoryPanel';

/**
 * The story surfaces (T18): 设定 / 关系 / 事实 / 伏笔 / 记忆 / 历史.
 *
 * Everything on screen came from the server: the lists are listings, the kind and
 * relation-type selectors hold only what `GET /api/story/*-types` returned, and a
 * setting's source is the document path the server recorded for it. Writing here is the
 * author's own action on the structured index — the server then decides whether and where
 * it lands in markdown, and this panel shows what it answered rather than a promise.
 */

const FACES: ReadonlyArray<{ id: StoryFace; label: string; hint: string }> = [
  { id: 'entities', label: '设定', hint: '人物、组织、地点与世界观条目' },
  { id: 'relationships', label: '关系', hint: '两条设定之间被登记的关系' },
  { id: 'facts', label: '事实', hint: '主谓宾形式的事实，含未确认的' },
  { id: 'threads', label: '伏笔', hint: '故事线与它的收束状态' },
  { id: 'memory', label: '记忆', hint: '已采用与候选分开；候选要你采用才会被读到' },
  { id: 'history', label: '历史', hint: '主设定的版本：差异由服务端算，恢复不动正文' },
];

const ENTITY_STATUSES = ['active', 'inactive', 'archived'];

export function StoryPanel({ projectId }: { projectId: string }) {
  const face = useStoryStore((state) => state.face);
  const filters = useStoryStore((state) => state.filters);
  const entities = useStoryStore((state) => state.entities);
  const relationships = useStoryStore((state) => state.relationships);
  const facts = useStoryStore((state) => state.facts);
  const threads = useStoryStore((state) => state.threads);
  const entityTypes = useStoryStore((state) => state.entityTypes);
  const relationTypes = useStoryStore((state) => state.relationTypes);
  const loading = useStoryStore((state) => state.loading);
  const detail = useStoryStore((state) => state.detail);
  const notice = useStoryStore((state) => state.notice);
  const load = useStoryStore((state) => state.load);
  const setFace = useStoryStore((state) => state.setFace);
  const setFilters = useStoryStore((state) => state.setFilters);
  const addEntity = useStoryStore((state) => state.addEntity);
  const addRelationship = useStoryStore((state) => state.addRelationship);
  const addFact = useStoryStore((state) => state.addFact);
  const patchFact = useStoryStore((state) => state.patchFact);
  const addThread = useStoryStore((state) => state.addThread);
  const patchingFact = useStoryStore((state) => state.patchingFact);
  const sourceOf = useStoryStore((state) => state.sourceOf);
  const forgetProject = useStoryStore((state) => state.forgetProject);

  const [name, setName] = useState('');
  const [kind, setKind] = useState('character');
  const [summary, setSummary] = useState('');
  const [pair, setPair] = useState({ source: '', target: '', type: '' });
  const [factForm, setFactForm] = useState({ subject: '', predicate: '', object: '' });
  const [threadForm, setThreadForm] = useState({ title: '', summary: '' });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  const namesById = useMemo(() => new Map(entities.map((row) => [row.id, row.name])), [entities]);
  const requestOpenPath = useDocumentsStore((state) => state.requestOpenPath);
  const openDock = useLayoutStore((state) => state.openDock);

  const openSource = (path: string) => {
    // The dock owns what "open" means; this panel only asks for the path the server named.
    openDock();
    requestOpenPath(path);
  };

  const submitEntity = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    await addEntity({ kind, name: name.trim(), summary });
    setBusy(false);
    setName('');
    setSummary('');
  };

  const submitRelationship = async () => {
    if (!pair.source || !pair.target || !pair.type || busy) return;
    setBusy(true);
    await addRelationship({
      source_entity_id: pair.source,
      target_entity_id: pair.target,
      relation_type: pair.type,
    });
    setBusy(false);
  };

  const submitFact = async () => {
    if (!factForm.subject || !factForm.predicate.trim() || busy) return;
    setBusy(true);
    const outcome = await addFact({
      subject_entity_id: factForm.subject,
      predicate: factForm.predicate.trim(),
      ...(factForm.object.trim() ? { object_value: factForm.object.trim() } : {}),
    });
    setBusy(false);
    if (outcome === 'ok') setFactForm({ subject: '', predicate: '', object: '' });
  };

  const submitThread = async () => {
    if (!threadForm.title.trim() || busy) return;
    setBusy(true);
    const outcome = await addThread({
      title: threadForm.title.trim(),
      ...(threadForm.summary.trim() ? { summary: threadForm.summary.trim() } : {}),
      entityIds: [],
    });
    setBusy(false);
    if (outcome === 'ok') setThreadForm({ title: '', summary: '' });
  };

  const emptyText = (count: number) => {
    if (loading) return '读取中';
    if (detail) return `读不到这一面：${detail}`;
    return count === 0 ? '这一面还没有条目。' : '';
  };

  return (
    <section
      aria-label="故事设定"
      className="flex h-full min-h-0 flex-col gap-3 overflow-hidden rounded-lg border border-line bg-surface p-3"
      data-testid="story-panel"
    >
      <div className="flex items-center gap-2">
        <SegmentedControl
          ariaLabel="故事工作面"
          // 导航不许被说明文字挤窄（700px 下实测被挤到 283px，标签在按钮里竖排）：
          // 控件保持自己的宽度，让说明去截断。
          className="shrink-0"
          options={FACES.map((item) => item.label)}
          value={FACES.find((item) => item.id === face)?.label ?? FACES[0].label}
          onChange={(label) => {
            const next = FACES.find((item) => item.label === label);
            if (next) {
              setFace(next.id);
              void load(projectId);
            }
          }}
        />
        <span
          className="min-w-0 truncate text-[12px] text-ink-3"
          title={FACES.find((item) => item.id === face)?.hint}
        >
          {FACES.find((item) => item.id === face)?.hint}
        </span>
        <Button
          size="sm"
          variant="ghost"
          className="ml-auto"
          onClick={() => void load(projectId)}
          disabled={loading}
        >
          重新读取
        </Button>
      </div>

      {notice ? (
        <p role="status" className="text-[12px] text-ink-2">
          {notice}
        </p>
      ) : null}

      {face === 'entities' ? (
        <>
          <div className="flex items-center gap-2 text-[12px]">
            <label className="flex items-center gap-1">
              类型
              <select
                value={filters.kind}
                onChange={(event) => {
                  setFilters({ kind: event.target.value });
                  void load(projectId);
                }}
              >
                <option value="">全部</option>
                {entityTypes.map((type) => (
                  <option key={type.id} value={type.id}>
                    {type.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-1">
              状态
              <select
                value={filters.status}
                onChange={(event) => {
                  setFilters({ status: event.target.value });
                  void load(projectId);
                }}
              >
                <option value="">全部</option>
                {ENTITY_STATUSES.map((status) => (
                  <option key={status} value={status}>
                    {status}
                  </option>
                ))}
              </select>
            </label>
            <input
              aria-label="搜索设定"
              className="min-w-0 flex-1 rounded border border-line bg-inset px-2 py-1"
              placeholder="按名字或简介搜索"
              value={filters.q}
              onChange={(event) => setFilters({ q: event.target.value })}
              onKeyDown={(event) => {
                if (event.key === 'Enter') void load(projectId);
              }}
            />
          </div>
          <ul className="min-h-0 flex-1 overflow-auto text-[13px]">
            {entities.map((row) => {
              const source = sourceOf(row);
              return (
                <li
                  key={row.id}
                  className="flex items-center gap-2 border-b border-line py-1.5"
                  data-testid="story-entity-row"
                >
                  <span className="font-medium">{row.name}</span>
                  <span className="text-ink-3">{row.kind}</span>
                  <span className="truncate text-ink-2">{row.summary}</span>
                  {source ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="ml-auto shrink-0"
                      onClick={() => openSource(source)}
                    >
                      打开 {source}
                    </Button>
                  ) : (
                    <span className="ml-auto shrink-0 text-ink-3">无对应文档</span>
                  )}
                </li>
              );
            })}
            {entities.length === 0 ? <li className="py-2 text-ink-3">{emptyText(entities.length)}</li> : null}
          </ul>
          <div className="flex items-end gap-2 border-t border-line pt-2 text-[12px]">
            <label className="flex items-center gap-1">
              类型
              <select value={kind} onChange={(event) => setKind(event.target.value)}>
                {entityTypes.map((type) => (
                  <option key={type.id} value={type.id}>
                    {type.label}
                  </option>
                ))}
              </select>
            </label>
            <input
              aria-label="新设定名称"
              className="w-32 rounded border border-line bg-inset px-2 py-1"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="名字"
            />
            <input
              aria-label="新设定简介"
              className="min-w-0 flex-1 rounded border border-line bg-inset px-2 py-1"
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
              placeholder="一句话简介"
            />
            <Button size="sm" onClick={() => void submitEntity()} disabled={!name.trim() || busy}>
              加入设定
            </Button>
          </div>
        </>
      ) : null}

      {face === 'relationships' ? (
        <>
          <ul className="min-h-0 flex-1 overflow-auto text-[13px]">
            {relationships.map((row) => (
              <li key={row.id} className="flex items-center gap-2 border-b border-line py-1.5">
                <span className="font-medium">{namesById.get(row.source_entity_id) ?? row.source_entity_id}</span>
                <span className="text-ink-2">{row.relation_type}</span>
                <span className="font-medium">{namesById.get(row.target_entity_id) ?? row.target_entity_id}</span>
                <span className="ml-auto text-ink-3">{row.confidence}</span>
              </li>
            ))}
            {relationships.length === 0 ? (
              <li className="py-2 text-ink-3">{emptyText(relationships.length)}</li>
            ) : null}
          </ul>
          {entities.length < 2 ? (
            <p className="border-t border-line pt-2 text-[12px] text-ink-3">
              登记关系需要两条已读取的设定：先切到「设定」读到至少两条，再回来。
            </p>
          ) : (
            <div className="flex items-end gap-2 border-t border-line pt-2 text-[12px]">
              <select
                aria-label="关系起点"
                value={pair.source}
                onChange={(event) => setPair((current) => ({ ...current, source: event.target.value }))}
              >
                <option value="">选择起点</option>
                {entities.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="关系类型"
                value={pair.type}
                onChange={(event) => setPair((current) => ({ ...current, type: event.target.value }))}
              >
                <option value="">选择类型</option>
                {relationTypes.map((type) => (
                  <option key={type.id} value={type.id}>
                    {type.id}
                  </option>
                ))}
              </select>
              <select
                aria-label="关系终点"
                value={pair.target}
                onChange={(event) => setPair((current) => ({ ...current, target: event.target.value }))}
              >
                <option value="">选择终点</option>
                {entities.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.name}
                  </option>
                ))}
              </select>
              <Button
                size="sm"
                onClick={() => void submitRelationship()}
                disabled={!pair.source || !pair.target || !pair.type || busy}
              >
                登记关系
              </Button>
            </div>
          )}
        </>
      ) : null}

      {face === 'facts' ? (
        <>
          <ul className="min-h-0 flex-1 overflow-auto text-[13px]" data-testid="story-fact-list">
            {facts.map((row) => (
              <li
                key={row.id}
                className="flex items-center gap-2 border-b border-line py-1.5"
                data-testid="story-fact-row"
              >
                <span className="font-medium">{namesById.get(row.subject_entity_id) ?? row.subject_entity_id}</span>
                <span className="text-ink-2">{row.predicate}</span>
                <span className="font-medium">
                  {row.object_entity_id
                    ? namesById.get(row.object_entity_id) ?? row.object_entity_id
                    : row.object_value}
                </span>
                <span className="ml-auto shrink-0 text-ink-3">{row.confidence}</span>
                {/* 状态是这一行的事实，选项只给服务端接受的那几个；答复回来之前不许再改一次。 */}
                <select
                  aria-label="事实状态"
                  value={row.status}
                  disabled={patchingFact !== null}
                  onChange={(event) => void patchFact(row.id, { status: event.target.value })}
                >
                  {FACT_STATUSES.map((status) => (
                    <option key={status} value={status}>
                      {status}
                    </option>
                  ))}
                </select>
              </li>
            ))}
            {facts.length === 0 ? <li className="py-2 text-ink-3">{emptyText(facts.length)}</li> : null}
          </ul>
          {entities.length === 0 ? (
            <p className="border-t border-line pt-2 text-[12px] text-ink-3">
              登记事实要先有主体：切到「设定」读到至少一条设定，再回来 —— 主体只能从服务端列出的设定里挑。
            </p>
          ) : (
          <div className="flex items-end gap-2 border-t border-line pt-2 text-[12px]">
            <label className="flex items-center gap-1">
              主体
              <select
                aria-label="事实主体"
                value={factForm.subject}
                onChange={(event) => setFactForm((current) => ({ ...current, subject: event.target.value }))}
              >
                <option value="">选择主体</option>
                {entities.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.name}
                  </option>
                ))}
              </select>
            </label>
            <input
              aria-label="事实谓语"
              className="w-24 rounded border border-line bg-inset px-2 py-1"
              value={factForm.predicate}
              onChange={(event) => setFactForm((current) => ({ ...current, predicate: event.target.value }))}
              placeholder="守着 / 认识"
            />
            <input
              aria-label="事实对象"
              className="min-w-0 flex-1 rounded border border-line bg-inset px-2 py-1"
              value={factForm.object}
              onChange={(event) => setFactForm((current) => ({ ...current, object: event.target.value }))}
              placeholder="对象（设定名或一句话）"
            />
            <Button
              size="sm"
              onClick={() => void submitFact()}
              disabled={!factForm.subject || !factForm.predicate.trim() || busy}
            >
              登记事实
            </Button>
          </div>
          )}
        </>
      ) : null}

      {face === 'memory' ? <MemoryPanel projectId={projectId} /> : null}

      {face === 'history' ? <HistoryPanel projectId={projectId} /> : null}

      {face === 'threads' ? (
        <>
          <ul className="min-h-0 flex-1 overflow-auto text-[13px]" data-testid="story-thread-list">
            {threads.map((row) => (
              <li
                key={row.id}
                className="flex items-center gap-2 border-b border-line py-1.5"
                data-testid="story-thread-row"
              >
                <span className="font-medium">{row.title}</span>
                <span className="truncate text-ink-2">{row.summary}</span>
                <span className="ml-auto shrink-0 text-ink-3">{row.status}</span>
              </li>
            ))}
            {threads.length === 0 ? <li className="py-2 text-ink-3">{emptyText(threads.length)}</li> : null}
          </ul>
          <div className="flex items-end gap-2 border-t border-line pt-2 text-[12px]">
            <input
              aria-label="伏笔标题"
              className="w-40 rounded border border-line bg-inset px-2 py-1"
              value={threadForm.title}
              onChange={(event) => setThreadForm((current) => ({ ...current, title: event.target.value }))}
              placeholder="还没收束的那件事"
            />
            <input
              aria-label="伏笔简介"
              className="min-w-0 flex-1 rounded border border-line bg-inset px-2 py-1"
              value={threadForm.summary}
              onChange={(event) => setThreadForm((current) => ({ ...current, summary: event.target.value }))}
              placeholder="一句话：它现在停在哪里"
            />
            <Button
              size="sm"
              onClick={() => void submitThread()}
              disabled={!threadForm.title.trim() || busy}
            >
              登记伏笔
            </Button>
          </div>
          <p className="text-[12px] text-ink-3">
            伏笔的状态改不了是这一版的后端事实（threads 只有登记与读取，没有 PATCH / DELETE），
            所以这里只给登记；要收束它，等后端给出入口。
          </p>
        </>
      ) : null}
    </section>
  );
}
