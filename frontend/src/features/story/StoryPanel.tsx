import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { Filter, NavArrowDown, Plus, Refresh, Search } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';

import { useDocumentsStore } from '../../state/documents';
import type { EvidenceSelection } from '../../state/documents';
import { useLayoutStore } from '../../state/layout';
import {
  FACT_STATUSES,
  THREAD_STATUSES,
  fetchChapters,
  fetchEntities,
  fetchEntity,
  fetchStoryThread,
  type StoryChapterRow,
  type StoryEntityRow,
  type StoryThreadRow,
} from '../../services/story';
import { useStoryStore, type StoryFace } from '../../state/story';
import { HistoryPanel } from './HistoryPanel';
import { MemoryPanel } from './MemoryPanel';
import { EntityCreatePanel, EntityDetailPanel } from './EntityDetailPanel';
import { StoryEventsPanel } from './StoryEventsPanel';
import { StoryThreadNodesPanel } from './StoryThreadNodesPanel';
import { STORY_RESULT_CARD_LIMIT, StoryResultPagination } from './StoryResultPagination';
import { useMaterialLibrary } from './material-library/useMaterialLibrary';
import { MaterialTypeManager } from './material-types/MaterialTypeManager';
import { MaterialTemplateManager } from './material-templates/MaterialTemplateManager';
import { MaterialCopyDialog } from './material-copy/MaterialCopyDialog';
import { patchMaterialPreferences, type MaterialLibraryItem } from '../../services/storyMaterials';
import { MaterialLibrary, materialGroups } from './material-library/MaterialLibrary';
import { materialDisplayEntries } from './material-library/materialDisplay';
import { materialProjectionRows } from './material-library/materialProjection';
import { fetchMaterialTypes, type MaterialType } from '../../services/storyMaterials';
import { MaterialLeaveDialog } from './material-editing/MaterialLeaveDialog';
import {
  activeSection,
  applyLeaveChoice,
  closeSection,
  isSectionDirty,
  requestLeave,
  setLeavePrompt,
  type MaterialLeaveChoice,
  type MaterialLeaveReason,
} from './material-editing/materialEditCoordinator';
import { clearEntityDrafts } from './material-editing/materialDrafts';
import type { LegacyEntityManager } from './entity-presentation-policy';
import {
  storyConfidenceLabel,
  storyEntityKindLabel,
  storyEntityStatusLabel,
  storyFactStatusLabel,
  storyRelationTypeLabel,
  storyThreadStatusLabel,
} from './storyLabels';

/**
 * Author-facing story materials. Low-level fact rows and workflow records remain
 * reachable under Advanced so the primary navigation stays focused on the story.
 *
 * Everything on screen came from the server: the lists are listings, the kind and
 * relation-type selectors hold only what `GET /api/story/*-types` returned, and a
 * setting's source is the document path the server recorded for it. Writing here is the
 * author's own action on the structured index — the server then decides whether and where
 * it lands in markdown, and this panel shows what it answered rather than a promise.
 */

function MaterialManagerDialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
    };
  }, []);

  const dismiss = () => {
    if (dialogRef.current?.open) dialogRef.current.close();
    onClose();
  };

  return (
    <dialog
      ref={dialogRef}
      aria-modal="true"
      aria-labelledby="story-material-manager-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        dismiss();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) dismiss();
      }}
      className="m-auto max-h-[85vh] w-[92vw] max-w-2xl overflow-hidden rounded-control border border-line bg-surface p-0 text-ink shadow-overlay backdrop:bg-ink/30"
    >
      <div className="flex max-h-[85vh] flex-col">
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-3">
          <h2 id="story-material-manager-dialog-title" className="text-ui font-semibold text-ink">
            {title}
          </h2>
          <Button autoFocus size="xs" variant="quiet" onClick={dismiss}>关闭</Button>
        </div>
        <div className="min-h-0 overflow-y-auto p-4">{children}</div>
      </div>
    </dialog>
  );
}

const PRIMARY_FACES: ReadonlyArray<{ id: StoryFace; label: string; hint: string }> = [
  { id: 'entities', label: '资料库', hint: '人物、组织、地点、物件、世界与规则条目' },
  { id: 'relationships', label: '关系', hint: '两条设定之间被登记的关系' },
  { id: 'threads', label: '故事线', hint: '故事线、伏笔与它们的收束状态' },
];

const ADVANCED_FACES: ReadonlyArray<{ id: StoryFace; label: string; hint: string }> = [
  { id: 'facts', label: '事实', hint: '主谓宾形式的事实，含未确认的' },
  { id: 'memory', label: '记忆', hint: '已采用与候选分开；候选要你采用才会被读到' },
  { id: 'history', label: '历史', hint: '主设定的版本：差异由服务端算，恢复不动正文' },
];

/** 名字后面那份菜单的顺序：先常用三面，再高级三面（设计里没有标签条，这是它唯一的入口）。 */
const FACE_MENU: ReadonlyArray<{ group: string | null; faces: ReadonlyArray<{ id: StoryFace; label: string }> }> = [
  { group: null, faces: PRIMARY_FACES },
  { group: '高级资料', faces: ADVANCED_FACES },
];

const ENTITY_STATUSES = ['active', 'archived', 'stale'];

type OptionsState<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[] }
  | { kind: 'failed'; detail: string };

function optionsFailure(result: { kind: string; detail?: string }): string {
  if (result.kind === 'unauthorized') return '登录状态已失效';
  if (result.kind === 'failed') return result.detail ?? '未知错误';
  return '未知错误';
}
export function StoryPanel({ projectId }: { projectId: string }) {
  const face = useStoryStore((state) => state.face);
  const filters = useStoryStore((state) => state.filters);
  const entities = useStoryStore((state) => state.entities);
  const entitiesHasMore = useStoryStore((state) => state.entitiesHasMore);
  const loadingMoreEntities = useStoryStore((state) => state.loadingMoreEntities);
  const listHasMore = useStoryStore((state) => state.listHasMore);
  const loadingMoreList = useStoryStore((state) => state.loadingMoreList);
  const relationships = useStoryStore((state) => state.relationships);
  const facts = useStoryStore((state) => state.facts);
  const threads = useStoryStore((state) => state.threads);
  const entityTypes = useStoryStore((state) => state.entityTypes);
  const relationTypes = useStoryStore((state) => state.relationTypes);
  const loading = useStoryStore((state) => state.loading);
  const detail = useStoryStore((state) => state.detail);
  const notice = useStoryStore((state) => state.notice);
  const load = useStoryStore((state) => state.load);
  const searchEntities = useStoryStore((state) => state.searchEntities);
  const loadMoreEntities = useStoryStore((state) => state.loadMoreEntities);
  const loadMoreList = useStoryStore((state) => state.loadMoreList);
  const setFace = useStoryStore((state) => state.setFace);
  // 别的面（如图谱）提出“打开这条资料”；选中与读取仍走下面那条既有路径。
  const requestedEntityOpen = useStoryStore((state) => state.entityOpenRequest);
  const clearEntityOpenRequest = useStoryStore((state) => state.clearEntityOpenRequest);
  const setFilters = useStoryStore((state) => state.setFilters);
  const addEntity = useStoryStore((state) => state.addEntity);
  const patchEntity = useStoryStore((state) => state.patchEntity);
  const addRelationship = useStoryStore((state) => state.addRelationship);
  const patchRelationship = useStoryStore((state) => state.patchRelationship);
  const addFact = useStoryStore((state) => state.addFact);
  const patchFact = useStoryStore((state) => state.patchFact);
  const addThread = useStoryStore((state) => state.addThread);
  const patchThread = useStoryStore((state) => state.patchThread);
  const patchingFact = useStoryStore((state) => state.patchingFact);
  const patchingThread = useStoryStore((state) => state.patchingThread);
  const sourceOf = useStoryStore((state) => state.sourceOf);
  const forgetProject = useStoryStore((state) => state.forgetProject);

  const [name, setName] = useState('');
  const [kind, setKind] = useState('character');
  const [summary, setSummary] = useState('');
  const [pair, setPair] = useState({ source: '', target: '', type: '' });
  const [factForm, setFactForm] = useState({ subject: '', predicate: '', object: '' });
  const [threadForm, setThreadForm] = useState({ title: '', summary: '' });
  const [editingThreadId, setEditingThreadId] = useState<string | null>(null);
  const [openingThreadId, setOpeningThreadId] = useState<string | null>(null);
  const [threadEditForm, setThreadEditForm] = useState({
    title: '', summary: '', status: 'open', message: '', entityIds: [] as string[], chapterIds: [] as string[],
  });
  const [threadEntityQuery, setThreadEntityQuery] = useState('');
  const [threadEntityLabels, setThreadEntityLabels] = useState<Record<string, string>>({});
  const [threadEntityOptions, setThreadEntityOptions] = useState<OptionsState<StoryEntityRow>>({ kind: 'idle' });
  const [threadChapterQuery, setThreadChapterQuery] = useState('');
  const [threadChapterOptions, setThreadChapterOptions] = useState<OptionsState<StoryChapterRow>>({ kind: 'idle' });
  const [busy, setBusy] = useState(false);
  const [faceMenuOpen, setFaceMenuOpen] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);
  const [materialManagementOpen, setMaterialManagementOpen] = useState(false);
  const materialManagementRef = useRef<HTMLDivElement | null>(null);
  const materialManagementTriggerRef = useRef<HTMLButtonElement | null>(null);
  const [entitySearchOpen, setEntitySearchOpen] = useState(false);
  const entitySearchInputRef = useRef<HTMLInputElement | null>(null);
  const entitySearchButtonRef = useRef<HTMLButtonElement | null>(null);
  const [selectedEntityId, setSelectedEntityId] = useState<string | null>(null);
  const [selectedEntityRow, setSelectedEntityRow] = useState<StoryEntityRow | null>(null);
  const [creatingEntity, setCreatingEntity] = useState(false);
  const [remoteEntityState, setRemoteEntityState] = useState<
    | { kind: 'idle' }
    | { kind: 'loading' }
    | { kind: 'failed'; message: string }
  >({ kind: 'idle' });
  const entityOpenRequest = useRef(0);
  const threadOpenRequest = useRef(0);
  const [collapsedEntityKinds, setCollapsedEntityKinds] = useState<string[]>([]);
  /** 列表行「编辑资料」的目标：面板按 entity id 重挂，所以改名之外还要一个递增 token 再点也能进编辑。 */
  const [editTarget, setEditTarget] = useState<{ id: string; token: number } | null>(null);
  /** 离开确认挂在最外层这一处：下面所有编辑区共用同一个对话框。 */
  /** 重点卡片的读面：与资料面共用同一份搜索词，翻它自己的页不动普通列表。 */
  /** 资料库的按类型筛选（服务端目录）；null = 全部。 */
  const [materialTypeFilter, setMaterialTypeFilter] = useState<string | null>(null);
  const [materialTypes, setMaterialTypes] = useState<MaterialType[]>([]);

  const materialLibrary = useMaterialLibrary(projectId, {
    q: filters.q,
    typeKey: materialTypeFilter,
  });
  const [materialNotice, setMaterialNotice] = useState<string | null>(null);
  /** 类型管理默认收起：它只在作者要建/改自定义类型时才读一次目录。 */
  const [typeManagerOpen, setTypeManagerOpen] = useState(false);
  /** 模板管理：和类型管理一样默认收起。 */
  const [templateManagerOpen, setTemplateManagerOpen] = useState(false);
  /** 正在复制的来源条目（复制对话框由这一处渲染）。 */
  const [copySourceId, setCopySourceId] = useState<string | null>(null);
  const [leaveRequest, setLeaveRequest] = useState<
    { reason: MaterialLeaveReason; resolve: (choice: MaterialLeaveChoice) => void } | null
  >(null);
  const [activeTreeKey, setActiveTreeKey] = useState('');
  const [detailRefreshToken, setDetailRefreshToken] = useState(0);
  const [entityPageStart, setEntityPageStart] = useState(0);
  const [listPageStart, setListPageStart] = useState(0);
  const [activeThreadNodesId, setActiveThreadNodesId] = useState<string | null>(null);
  const [projectEventsOpen, setProjectEventsOpen] = useState(false);
  const [projectEventFocusId, setProjectEventFocusId] = useState<string | null>(null);
  const [eventRefreshToken, setEventRefreshToken] = useState(0);
  const projectEventsWasOpen = useRef(false);
  const projectEventsReturnFocusRef = useRef<HTMLElement | null>(null);
  const projectEventsReturnEventId = useRef<string | null>(null);
  const projectEventsReturnFocusSource = useRef<string | null>(null);
  const lastEntityButtonRef = useRef<HTMLButtonElement | null>(null);
  const entityTreeRef = useRef<HTMLUListElement | null>(null);
  const previousSelectedEntityId = useRef<string | null>(null);
  const entityDeleteFocusPending = useRef(false);

  useEffect(() => {
    if (entitySearchOpen) entitySearchInputRef.current?.focus();
  }, [entitySearchOpen]);

  useEffect(() => {
    if (!materialManagementOpen) return;
    const closeOnOutsidePointer = (event: PointerEvent) => {
      if (event.target instanceof Node && !materialManagementRef.current?.contains(event.target)) {
        setMaterialManagementOpen(false);
      }
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setMaterialManagementOpen(false);
      materialManagementTriggerRef.current?.focus();
    };
    document.addEventListener('pointerdown', closeOnOutsidePointer);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('pointerdown', closeOnOutsidePointer);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, [materialManagementOpen]);

  const restoreThreadEventFocus = useCallback(() => {
    const eventId = projectEventsReturnEventId.current;
    if (!eventId) return false;
    const candidates = Array.from(document.querySelectorAll<HTMLButtonElement>('[data-story-focus-event]'))
      .filter((button) => button.dataset.storyFocusEvent === eventId);
    const source = projectEventsReturnFocusSource.current;
    const target = candidates.find((button) => button.dataset.storyFocusEventSource === source)
      ?? candidates[0];
    if (!target) return false;
    target.focus();
    projectEventsReturnEventId.current = null;
    projectEventsReturnFocusSource.current = null;
    return true;
  }, []);

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  useEffect(() => {
    lastEntityButtonRef.current = null;
    entityOpenRequest.current += 1;
    setSelectedEntityId(null);
    setSelectedEntityRow(null);
    setCreatingEntity(false);
    setRemoteEntityState({ kind: 'idle' });
    setProjectEventsOpen(false);
    setProjectEventFocusId(null);
    projectEventsReturnFocusRef.current = null;
    threadOpenRequest.current += 1;
    setOpeningThreadId(null);
  }, [projectId]);

  useEffect(() => {
    setEntityPageStart(0);
    setListPageStart(0);
    setActiveThreadNodesId(null);
  }, [projectId, filters.kind, filters.status, filters.q]);

  useEffect(() => {
    if (projectEventsWasOpen.current && !projectEventsOpen) {
      const target = projectEventsReturnFocusRef.current;
      if (target?.isConnected) target.focus();
      else if (projectEventsReturnEventId.current) {
        if (!restoreThreadEventFocus()) {
          document.querySelector<HTMLButtonElement>('[data-testid="project-events-trigger"]')?.focus();
        }
      } else document.querySelector<HTMLButtonElement>('[data-testid="project-events-trigger"]')?.focus();
      projectEventsReturnFocusRef.current = null;
    }
    projectEventsWasOpen.current = projectEventsOpen;
  }, [projectEventsOpen, restoreThreadEventFocus]);

  useEffect(() => {
    if (!editingThreadId) {
      setThreadChapterOptions({ kind: 'idle' });
      return;
    }
    let current = true;
    setThreadChapterOptions({ kind: 'loading' });
    void fetchChapters(projectId).then((result) => {
      if (!current) return;
      setThreadChapterOptions(result.kind === 'ok'
        ? { kind: 'ok', rows: result.chapters }
        : { kind: 'failed', detail: optionsFailure(result) });
    });
    return () => { current = false; };
  }, [projectId, editingThreadId]);

  useEffect(() => {
    if (selectedEntityId === null && !creatingEntity && previousSelectedEntityId.current !== null) {
      if (entityDeleteFocusPending.current) {
        if (loading) return;
        const firstRow = entityTreeRef.current?.querySelector<HTMLElement>(
          '[role="treeitem"][data-tree-key^="entity:"]',
        );
        (firstRow ?? entityTreeRef.current)?.focus();
        entityDeleteFocusPending.current = false;
      } else if (lastEntityButtonRef.current?.isConnected) {
        lastEntityButtonRef.current.focus();
      } else {
        const firstItem = entityTreeRef.current?.querySelector<HTMLElement>('[role="treeitem"]');
        (firstItem ?? entityTreeRef.current)?.focus();
      }
    }
    previousSelectedEntityId.current = selectedEntityId;
  }, [selectedEntityId, creatingEntity, loading, entities.length]);

  const namesById = useMemo(() => new Map([
    ...entities.map((row) => [row.id, row.name] as const),
    ...(selectedEntityRow ? [[selectedEntityRow.id, selectedEntityRow.name] as const] : []),
  ]), [entities, selectedEntityRow]);
  const visibleEntities = entities.slice(entityPageStart, entityPageStart + STORY_RESULT_CARD_LIMIT);
  const listPageSize = face === 'threads' ? 25 : STORY_RESULT_CARD_LIMIT;
  const visibleRelationships = relationships.slice(listPageStart, listPageStart + listPageSize);
  const visibleFacts = facts.slice(listPageStart, listPageStart + listPageSize);
  const visibleThreads = threads.slice(listPageStart, listPageStart + listPageSize);
  // 资料库按**展示分组**归堆（location→地点、item→物件）；行本身仍保留原 kind 与 ID。
  const entityTypeLabels = useMemo(
    () => new Map(entityTypes.map((type) => [type.id, type.label])),
    [entityTypes],
  );
  const entityGroups = useMemo(
    () => materialGroups(visibleEntities, entityTypeLabels),
    [visibleEntities, entityTypeLabels],
  );
  const defaultTreeKey = entityGroups[0] ? `kind:${entityGroups[0].id}` : '';
  const activeTreeKeyExists = entityGroups.some((group) =>
    activeTreeKey === `kind:${group.id}` || group.rows.some((row) => activeTreeKey === `entity:${row.id}`));
  const entityTreeTabIndex = (key: string) =>
    activeTreeKey === key || (!activeTreeKeyExists && key === defaultTreeKey) ? 0 : -1;
  const selectedEntity = entities.find((row) => row.id === selectedEntityId)
    ?? (selectedEntityRow?.id === selectedEntityId ? selectedEntityRow : null);
  const requestOpenPath = useDocumentsStore((state) => state.requestOpenPath);
  const openDock = useLayoutStore((state) => state.openDock);

  const openSource = (path: string, selection?: EvidenceSelection) => {
    // The dock owns what "open" means; this panel only asks for the path the server named.
    openDock();
    requestOpenPath(path, selection);
  };

  const openEntity = (entityId: string) => {
    setCreatingEntity(false);
    const listed = entities.find((row) => row.id === entityId);
    if (listed) {
      entityOpenRequest.current += 1;
      setSelectedEntityRow(listed);
      setSelectedEntityId(entityId);
      setRemoteEntityState({ kind: 'idle' });
      return;
    }

    const request = ++entityOpenRequest.current;
    setSelectedEntityId(entityId);
    setSelectedEntityRow(null);
    setRemoteEntityState({ kind: 'loading' });
    void fetchEntity(projectId, entityId).then((result) => {
      if (request !== entityOpenRequest.current) return;
      if (result.kind === 'ok' && result.entity.id === entityId && result.entity.project_id === projectId) {
        setSelectedEntityRow(result.entity);
        setRemoteEntityState({ kind: 'idle' });
        return;
      }
      setRemoteEntityState({
        kind: 'failed',
        message: result.kind === 'not-found'
          ? '这条资料已不存在。'
          : result.kind === 'unauthorized'
            ? '登录状态已失效。'
            : result.kind === 'failed'
              ? result.detail
              : '这条资料当前不可读取。',
      });
    });
  };

  const closeEntity = () => {
    entityOpenRequest.current += 1;
    setSelectedEntityId(null);
    setSelectedEntityRow(null);
    setCreatingEntity(false);
    setRemoteEntityState({ kind: 'idle' });
  };

  /**
   * 离开确认只在一个地方注册：下面所有编辑区（档案、简介、关系、事实、认知……）共用它。
   * 编辑区干净时不打扰作者，也不改变“点一下就切”的同步手感。
   */
  useEffect(() => {
    setLeavePrompt((reason) => new Promise<MaterialLeaveChoice>((resolve) => {
      setLeaveRequest({ reason, resolve });
    }));
    return () => setLeavePrompt(null);
  }, []);

  const hasDirtySection = () => {
    const section = activeSection();
    return section !== null && isSectionDirty(section);
  };

  /** 作者确认要离开：返回 true 表示可以走了。没有脏编辑区时同步放行。 */
  const canLeave = async (reason: MaterialLeaveReason): Promise<boolean> => {
    if (!hasDirtySection()) return true;
    return applyLeaveChoice(await requestLeave(reason));
  };

  const closeEntityGuarded = () => {
    if (!hasDirtySection()) {
      closeEntity();
      return;
    }
    void (async () => {
      if (await canLeave('close-detail')) closeEntity();
    })();
  };

  /** 列表行打开：有脏编辑区时先问作者，没脏的常见路径保持同步。 */
  const openEntityGuarded = (entityId: string) => {
    const section = activeSection();
    if (section === null || !isSectionDirty(section) || section.entityId === entityId) {
      openEntity(entityId);
      return;
    }
    void (async () => {
      if (await canLeave('switch-entity')) openEntity(entityId);
    })();
  };

  // 先消费再打开：作者连点两次是一次打开，也不让同一个请求变成重复读取。
  useEffect(() => {
    if (!requestedEntityOpen) return;
    clearEntityOpenRequest(requestedEntityOpen.token);
    setFace('entities');
    openEntity(requestedEntityOpen.entityId);
    // openEntity 每渲染都会重建；这里只跟请求走，依赖它会让一个请求反复开。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestedEntityOpen, clearEntityOpenRequest, setFace]);

  const beginCreateEntity = () => {
    entityOpenRequest.current += 1;
    setSelectedEntityId(null);
    setSelectedEntityRow(null);
    setRemoteEntityState({ kind: 'idle' });
    setName('');
    setSummary('');
    setKind('character');
    setCreatingEntity(true);
  };

  const cancelCreateEntity = () => {
    setCreatingEntity(false);
    setName('');
    setSummary('');
  };

  const currentFace = [...PRIMARY_FACES, ...ADVANCED_FACES].find((item) => item.id === face);
  const changeFace = (next: StoryFace) => {
    setFace(next);
    setProjectEventsOpen(false);
    setProjectEventFocusId(null);
    setEntityPageStart(0);
    setListPageStart(0);
    setActiveThreadNodesId(null);
    return load(projectId);
  };

  const openProjectEvents = (eventId: string | null) => {
    projectEventsReturnFocusRef.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
    projectEventsReturnEventId.current = eventId;
    projectEventsReturnFocusSource.current = projectEventsReturnFocusRef.current?.dataset.storyFocusEventSource ?? null;
    setProjectEventFocusId(eventId);
    setProjectEventsOpen(true);
  };

  const openProjectEvent = (eventId: string) => openProjectEvents(eventId);

  const submitEntity = async () => {
    if (!name.trim() || busy) return;
    const originalIds = new Set(entities.map((row) => row.id));
    setBusy(true);
    const outcome = await addEntity({ kind, name: name.trim(), summary });
    setBusy(false);
    if (outcome !== 'ok') return;
    const createdRow = useStoryStore.getState().entities.find((row) => !originalIds.has(row.id));
    setName('');
    setSummary('');
    setCreatingEntity(false);
    if (createdRow) {
      setSelectedEntityRow(createdRow);
      setSelectedEntityId(createdRow.id);
      setRemoteEntityState({ kind: 'idle' });
    }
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

  const submitThreadEdit = async () => {
    if (!editingThreadId || !threadEditForm.title.trim() || !threadEditForm.message.trim() || patchingThread) return;
    const outcome = await patchThread(
      editingThreadId,
      {
        title: threadEditForm.title.trim(),
        summary: threadEditForm.summary.trim(),
        status: threadEditForm.status,
        entityIds: threadEditForm.entityIds,
        chapterIds: threadEditForm.chapterIds,
      },
      threadEditForm.message,
    );
    if (outcome === 'ok') {
      setEditingThreadId(null);
      setThreadEditForm({ title: '', summary: '', status: 'open', message: '', entityIds: [], chapterIds: [] });
    }
  };

  const beginThreadEdit = (row: StoryThreadRow) => {
    setEditingThreadId(row.id);
    setThreadEditForm({
      title: row.title,
      summary: row.summary,
      status: row.status,
      message: '',
      entityIds: [...row.entity_ids],
      chapterIds: [...row.chapter_ids],
    });
    setThreadEntityQuery('');
    setThreadEntityOptions({ kind: 'idle' });
    setThreadChapterQuery('');
    setThreadEntityLabels(Object.fromEntries([
      ...entities.map((entity) => [entity.id, entity.name] as const),
      ...row.entity_ids.map((id) => [id, namesById.get(id) ?? id] as const),
    ]));
  };

  const openRelatedStoryline = async (threadId?: string) => {
    const request = ++threadOpenRequest.current;
    setOpeningThreadId(threadId ?? null);
    setProjectEventsOpen(false);
    setProjectEventFocusId(null);
    setEntityPageStart(0);
    setListPageStart(0);
    setActiveThreadNodesId(null);
    setFace('threads');
    await load(projectId);
    if (request !== threadOpenRequest.current || !threadId) return;
    const loadedState = useStoryStore.getState();
    if (loadedState.projectId !== projectId || loadedState.face !== 'threads') {
      setOpeningThreadId(null);
      return;
    }

    const result = await fetchStoryThread(projectId, threadId);
    if (request !== threadOpenRequest.current) return;
    const currentState = useStoryStore.getState();
    if (currentState.projectId !== projectId || currentState.face !== 'threads') {
      setOpeningThreadId(null);
      return;
    }
    setOpeningThreadId(null);
    if (result.kind !== 'ok') {
      useStoryStore.setState({
        notice: result.kind === 'not-found'
          ? '这条故事线已经不存在，请重新读取。'
          : result.kind === 'unauthorized'
            ? '登录状态已失效，无法打开故事线。'
            : `故事线读不到：${result.detail}`,
      });
      return;
    }
    useStoryStore.setState((state) => ({
      threads: [result.thread, ...state.threads.filter((row) => row.id !== result.thread.id)],
    }));
    setListPageStart(0);
    beginThreadEdit(result.thread);
  };

  const openLegacyManager = (manager: LegacyEntityManager) => {
    if (manager === 'events') {
      changeFace('threads');
      openProjectEvents(null);
      return;
    }
    if (manager === 'threads') {
      void openRelatedStoryline();
      return;
    }
    changeFace('facts');
  };

  const patchSelectedEntity = async (
    entityId: string,
    patch: { name?: string; summary?: string },
    expectedRevisionId: string,
  ) => {
    const outcome = await patchEntity(entityId, patch, expectedRevisionId);
    if (outcome === 'ok') {
      const updated = useStoryStore.getState().entities.find((row) => row.id === entityId);
      if (updated) setSelectedEntityRow(updated);
    }
    return outcome;
  };

  const acceptEntityReload = (updated: StoryEntityRow) => {
    if (updated.project_id !== projectId || updated.id !== selectedEntityId) return;
    useStoryStore.setState((state) => ({
      entities: state.entities.map((row) => row.id === updated.id ? updated : row),
    }));
    setSelectedEntityRow(updated);
  };

  const handleEntityDeleted = (entityId?: string) => {
    // 这条资料没了，它名下的草稿也不该留在浏览器里。
    if (entityId) clearEntityDrafts(projectId, entityId);
    const section = activeSection();
    if (section !== null && (entityId === undefined || section.entityId === entityId)) closeSection(section);
    entityDeleteFocusPending.current = true;
    lastEntityButtonRef.current = null;
    setSelectedEntityId(null);
    setSelectedEntityRow(null);
    setRemoteEntityState({ kind: 'idle' });
    setEntityPageStart(0);
    void searchEntities(projectId);
  };

  const searchThreadEntities = async () => {
    if (!editingThreadId) return;
    setThreadEntityOptions({ kind: 'loading' });
    const statuses = ['active', 'archived', 'stale'];
    const results = await Promise.all(statuses.map((status) => fetchEntities(projectId, {
      q: threadEntityQuery.trim() || undefined,
      status,
      limit: 200,
    })));
    const failure = results.find((result) => result.kind !== 'ok');
    if (failure) {
      setThreadEntityOptions({ kind: 'failed', detail: optionsFailure(failure) });
      return;
    }
    const rowsById = new Map(results.flatMap((result) => result.kind === 'ok' ? result.entities : []).map((row) => [row.id, row]));
    const rows = [...rowsById.values()].sort((a, b) => a.name.localeCompare(b.name, 'zh-Hans') || a.id.localeCompare(b.id));
    setThreadEntityOptions({ kind: 'ok', rows });
    setThreadEntityLabels((current) => Object.fromEntries([
      ...Object.entries(current),
      ...rows.map((row) => [row.id, row.name] as const),
    ]));
  };

  const toggleThreadEntity = (entityId: string) => {
    setThreadEditForm((current) => ({
      ...current,
      entityIds: current.entityIds.includes(entityId)
        ? current.entityIds.filter((id) => id !== entityId)
        : [...current.entityIds, entityId],
    }));
  };

  const toggleThreadChapter = (chapterId: string) => {
    setThreadEditForm((current) => ({
      ...current,
      chapterIds: current.chapterIds.includes(chapterId)
        ? current.chapterIds.filter((id) => id !== chapterId)
        : [...current.chapterIds, chapterId],
    }));
  };

  const emptyText = (count: number) => {
    if (loading) return '读取中';
    if (detail) return `读不到这一面：${detail}`;
    return count === 0 ? '这一面还没有条目。' : '';
  };

  /** 列表行的「编辑资料」：先打开那条资料，再让它一进来就是编辑态。 */
  const editEntity = (entityId: string) => {
    openEntity(entityId);
    setEditTarget((current) => ({ id: entityId, token: (current?.token ?? 0) + 1 }));
  };

  /**
   * 设/取消重点：偏好有自己的 revision，改重点还要带上集合 revision；
   * 服务端说“版本变了”就如实提示并刷新，不重发、不假装成功。
   */
  const materialHighlightIds = new Set(materialLibrary.highlights.map((row) => row.id));
  const loadMaterialTypes = useCallback(() => {
    void fetchMaterialTypes(projectId, { includeInactive: true })
      .then((result) => {
        if (result.kind === 'ok') setMaterialTypes(result.value);
      })
      .catch(() => {
        // 目录读不到就不摆筛选控件；资料库本身照旧可用。
        setMaterialTypes([]);
      });
  }, [projectId]);

  useEffect(() => {
    loadMaterialTypes();
  }, [loadMaterialTypes]);

  const openMaterialManager = (manager: 'types' | 'templates') => {
    setTypeManagerOpen(manager === 'types');
    setTemplateManagerOpen(manager === 'templates');
    setMaterialManagementOpen(false);
    materialManagementTriggerRef.current?.focus();
  };

  const closeMaterialManagers = () => {
    setTypeManagerOpen(false);
    setTemplateManagerOpen(false);
    requestAnimationFrame(() => materialManagementTriggerRef.current?.focus());
  };

  /**
   * 筛了类型就直接渲染**服务端筛过的投影**：类型信息只在投影里，用实体列表筛会出现
   * “服务端说有几条、界面一条都不显示”。没筛选时照旧用实体列表（分页/键盘都不变）。
   */
  const materialTypedRows = useMemo(
    () => (materialTypeFilter ? materialProjectionRows(materialLibrary.items, projectId) : null),
    [materialTypeFilter, materialLibrary.items, projectId],
  );

  /** 条目 id → 作者的资料类型：绑定过的取作者类型，其余取内置投影（服务端已给）。 */
  const materialEntityTypes = new Map(
    materialLibrary.items.map((row) => [
      row.id,
      {
        typeId: row.type_id,
        label: row.type_label,
        icon: row.icon ?? null,
        colorToken: row.color_token ?? null,
      },
    ] as const),
  );

  const materialTagsById = new Map(
    materialLibrary.items.map((row) => [row.id, row.tags] as const),
  );
  // 列表行里的扩展属性显示值：顺序取作者勾的 `display_fields`，标签取整页共用那份。
  const materialDisplayById = new Map(
    materialLibrary.items.map((row) => [
      row.id,
      materialDisplayEntries(row, new Map(Object.entries(materialLibrary.displayFieldLabels))),
    ] as const),
  );

  /** 改标签：只动偏好，用偏好自己的 revision 做 CAS；冲突就如实说要刷新。 */
  const saveMaterialTags = (entityId: string, tags: string[]) => {
    const item = materialLibrary.itemsById.get(entityId);
    if (!item) return;
    setMaterialNotice(null);
    void patchMaterialPreferences(projectId, entityId, { tags }, item.preference_revision_id)
      .then((result) => {
        if (result.kind === 'ok') {
          setMaterialNotice('标签已保存。');
          materialLibrary.refresh();
          return;
        }
        if (result.kind === 'refused') {
          setMaterialNotice('这条资料的标签已被别处改动，已刷新；请再看一眼再保存。');
          materialLibrary.refresh();
          return;
        }
        setMaterialNotice('标签没能保存；正典与列表都没变。');
      });
  };

  const toggleMaterialHighlight = (entityId: string) => {
    const item: MaterialLibraryItem | undefined = materialLibrary.itemsById.get(entityId)
      ?? materialLibrary.highlights.find((row) => row.id === entityId);
    if (!item) return;
    const nextOrder = item.highlight_order === null ? materialLibrary.highlights.length : null;
    setMaterialNotice(null);
    void patchMaterialPreferences(
      projectId,
      entityId,
      { highlight_order: nextOrder },
      item.preference_revision_id,
      { expectedCollectionRevision: materialLibrary.collectionRevisionId },
    ).then((result) => {
      if (result.kind === 'ok') {
        setMaterialNotice(nextOrder === null ? '已取消这条资料的重点。' : '已把这条资料设为重点。');
        materialLibrary.refresh();
        return;
      }
      if (result.kind === 'refused') {
        setMaterialNotice('重点顺序已被别处改动，已刷新；请再看一眼当前重点。');
        materialLibrary.refresh();
        return;
      }
      setMaterialNotice('重点没能保存；列表与正典都没变。');
    });
  };

  const toggleEntityGroup = (groupId: string) => {
    setCollapsedEntityKinds((current) => current.includes(groupId)
      ? current.filter((id) => id !== groupId)
      : [...current, groupId]);
  };

  /** 行菜单里的「打开来源文档」：路径由列表这边解析，行不猜文档位置。 */
  const openEntitySource = (row: StoryEntityRow) => {
    const path = sourceOf(row);
    if (path) openSource(path);
  };

  const focusEntityTreeItem = (item: HTMLElement | undefined) => {
    if (!item) return;
    const key = item.dataset.treeKey;
    if (key) setActiveTreeKey(key);
    item.focus();
  };

  const handleEntityTreeKeyDown = (event: React.KeyboardEvent<HTMLUListElement>) => {
    const current = event.target as HTMLElement;
    if (current.getAttribute('role') !== 'treeitem') return;
    const items = Array.from(entityTreeRef.current?.querySelectorAll<HTMLElement>('[role="treeitem"]') ?? []);
    const index = items.indexOf(current);
    if (index < 0) return;

    if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Home' || event.key === 'End') {
      event.preventDefault();
      const nextIndex = event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? items.length - 1
          : Math.max(0, Math.min(items.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)));
      focusEntityTreeItem(items[nextIndex]);
      return;
    }

    if (event.key === 'ArrowRight' && current.dataset.treeKind) {
      const kind = current.dataset.treeKind;
      const collapsed = collapsedEntityKinds.includes(kind);
      if (collapsed) {
        event.preventDefault();
        setCollapsedEntityKinds((currentKinds) => currentKinds.filter((item) => item !== kind));
      } else if (items[index + 1]?.dataset.treeGroup === kind) {
        event.preventDefault();
        focusEntityTreeItem(items[index + 1]);
      }
      return;
    }

    if (event.key === 'ArrowLeft') {
      if (current.dataset.treeKind) {
        const kind = current.dataset.treeKind;
        if (!collapsedEntityKinds.includes(kind)) {
          event.preventDefault();
          setCollapsedEntityKinds((currentKinds) => [...currentKinds, kind]);
        }
        return;
      }
      const parent = items.find((item) => item.dataset.treeKind === current.dataset.treeGroup);
      if (parent) {
        event.preventDefault();
        focusEntityTreeItem(parent);
      }
    }
  };

  const searchEntityTree = () => {
    setCollapsedEntityKinds([]);
    setActiveTreeKey('');
    setEntityPageStart(0);
    void searchEntities(projectId);
  };

  const loadEntityNextPage = async () => {
    const nextStart = entities.length;
    return await loadMoreEntities() ? nextStart : null;
  };

  const loadListNextPage = async () => {
    const nextStart = face === 'relationships' ? relationships.length
      : face === 'facts' ? facts.length : threads.length;
    return await loadMoreList() ? nextStart : null;
  };

  return (
    <section
      aria-label="故事资料"
      className="flex h-full min-h-0 flex-col gap-4 overflow-hidden rounded-window bg-[var(--figma-v2-page)] p-3 md:p-5"
      data-testid="story-panel"
    >
        {/* 页头一行：左边是这一面的名字与切面入口，右边是搜索与「＋ 新建资料」。
            设计里没有标签条 —— 六条面都挂到名字后面那颗小箭头上（`切换资料面`）。 */}
        <header className="flex flex-wrap items-center gap-x-3 gap-y-2 text-ui">
          {face === 'entities' && (selectedEntityId !== null || creatingEntity) ? (
            <Button
              size="sm"
              variant="ghost"
              aria-label="返回资料库"
              className="shrink-0"
              onClick={creatingEntity ? cancelCreateEntity : closeEntityGuarded}
            >
              返回资料库
            </Button>
          ) : null}
          <div className="relative flex items-center gap-1">
            <h2 className="text-display font-semibold">{face === 'entities' ? '故事资料' : currentFace?.label}</h2>
            <button
              type="button"
              aria-label="切换资料面"
              aria-expanded={faceMenuOpen}
              aria-haspopup="menu"
              onClick={() => setFaceMenuOpen((open) => !open)}
              className="grid size-5 place-items-center rounded-full text-ink-3 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <NavArrowDown className="size-3.5" aria-hidden />
            </button>
            {faceMenuOpen ? (
              <div
                role="menu"
                aria-label="资料面"
                className="absolute left-0 top-7 z-30 w-44 rounded-control border border-line bg-surface p-1 shadow-overlay"
              >
                {FACE_MENU.map((section) => (
                  <div key={section.group ?? 'primary'}>
                    {section.group ? (
                      <p className="px-2 pt-1.5 pb-1 text-meta text-ink-3">{section.group}</p>
                    ) : null}
                    {section.faces.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        role="menuitem"
                        aria-current={face === item.id ? 'true' : undefined}
                        onClick={() => {
                          setFaceMenuOpen(false);
                          changeFace(item.id);
                        }}
                        className={cn(
                          'block w-full rounded-control px-2 py-1.5 text-left text-ui hover:bg-hover',
                          face === item.id ? 'text-ink' : 'text-ink-2',
                        )}
                      >
                        {item.label}
                      </button>
                    ))}
                  </div>
                ))}
              </div>
            ) : null}
          </div>
          {face !== 'entities' ? (
            <span className="text-ink-3">{currentFace?.hint}</span>
          ) : null}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {face === 'entities' ? (
              <>
            <div className="relative">
              <button
                type="button"
                aria-label="筛选"
                aria-expanded={filterOpen}
                aria-controls="story-entity-filters"
                onClick={() => {
                  setMaterialManagementOpen(false);
                  setFilterOpen((open) => !open);
                }}
                className="grid size-8 place-items-center rounded-control text-ink-3 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <Filter className="size-4" aria-hidden />
              </button>
              {filterOpen ? (
                <div id="story-entity-filters" className="absolute right-0 top-9 z-30 w-56 space-y-2 rounded-control border border-line bg-surface p-3 shadow-overlay">
                  <label className="flex items-center justify-between gap-2 text-ink-3">
                    条目类别
                    <select
                      aria-label="条目类别"
                      value={filters.kind}
                      onChange={(event) => {
                        setFilters({ kind: event.target.value });
                        searchEntityTree();
                      }}
                      className="h-7 rounded-control bg-field px-1.5 text-ui text-ink-2"
                    >
                      <option value="">全部</option>
                      {entityTypes.map((type) => (
                        <option key={type.id} value={type.id}>
                          {storyEntityKindLabel(type.id, type.label)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="flex items-center justify-between gap-2 text-ink-3">
                    状态
                    <select
                      aria-label="状态"
                      value={filters.status}
                      onChange={(event) => {
                        setFilters({ status: event.target.value });
                        searchEntityTree();
                      }}
                      className="h-7 rounded-control bg-field px-1.5 text-ui text-ink-2"
                    >
                      <option value="">全部</option>
                      {ENTITY_STATUSES.map((status) => (
                        <option key={status} value={status}>
                          {storyEntityStatusLabel(status)}
                        </option>
                      ))}
                    </select>
                  </label>
                  {materialTypes.length > 0 ? (
                    <label className="flex items-center justify-between gap-2 text-ink-3">
                      资料类型
                      <select
                        aria-label="按资料类型筛选"
                        value={materialTypeFilter ?? ''}
                        onChange={(event) => {
                          setMaterialTypeFilter(event.target.value || null);
                          setEntityPageStart(0);
                          setListPageStart(0);
                        }}
                        className="h-7 min-w-0 max-w-32 rounded-control bg-field px-1.5 text-ui text-ink-2"
                      >
                        <option value="">全部资料类型</option>
                        {materialTypes.map((type) => (
                          <option key={type.id} value={type.id}>
                            {type.active ? type.label : `${type.label}（已停用）`}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : null}
                </div>
              ) : null}
            </div>
            <div ref={materialManagementRef} className="relative">
              <button
                ref={materialManagementTriggerRef}
                type="button"
                aria-expanded={materialManagementOpen}
                aria-controls="story-material-management-menu"
                onClick={() => {
                  setFilterOpen(false);
                  setMaterialManagementOpen((open) => !open);
                }}
                className="inline-flex h-8 items-center gap-1 rounded-control px-2 text-ui text-ink-2 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                管理
                <NavArrowDown className="size-3" aria-hidden />
              </button>
              {materialManagementOpen ? (
                <div
                  id="story-material-management-menu"
                  role="group"
                  aria-label="故事资料管理选项"
                  className="absolute right-0 top-9 z-30 w-36 rounded-control border border-line bg-surface p-1 shadow-overlay"
                >
                  <button
                    type="button"
                    onClick={() => openMaterialManager('types')}
                    className="block w-full rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    类型管理
                  </button>
                  <button
                    type="button"
                    onClick={() => openMaterialManager('templates')}
                    className="block w-full rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    模板管理
                  </button>
                </div>
              ) : null}
            </div>
            <button
              type="button"
              aria-label="重新读取"
              disabled={loading}
              onClick={() => {
                setDetailRefreshToken((token) => token + 1);
                void load(projectId);
              }}
              className="grid size-8 place-items-center rounded-control text-ink-3 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
            >
              <Refresh className="size-4" aria-hidden />
            </button>
            <div className="relative">
              <button
                ref={entitySearchButtonRef}
                type="button"
                aria-label={entitySearchOpen ? '关闭搜索' : '搜索设定'}
                aria-expanded={entitySearchOpen}
                aria-controls="story-entity-search"
                onClick={() => setEntitySearchOpen((open) => !open)}
                className="grid size-8 place-items-center rounded-control text-ink-3 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <Search className="size-4" aria-hidden />
              </button>
              {entitySearchOpen ? (
                <div className="absolute right-0 top-9 z-30 w-56 rounded-control border border-line bg-surface p-1 shadow-overlay">
                  <input
                    ref={entitySearchInputRef}
                    id="story-entity-search"
                    aria-label="搜索设定"
                    className="h-8 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink placeholder:text-ink-3"
                    placeholder="按名字或简介搜索"
                    value={filters.q}
                    onChange={(event) => setFilters({ q: event.target.value })}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') {
                        event.preventDefault();
                        searchEntityTree();
                        setEntitySearchOpen(false);
                        entitySearchButtonRef.current?.focus();
                      } else if (event.key === 'Escape') {
                        event.preventDefault();
                        setEntitySearchOpen(false);
                        entitySearchButtonRef.current?.focus();
                      }
                    }}
                  />
                </div>
              ) : null}
            </div>
            <Button
              size="sm"
              variant="accent"
              className="h-8 rounded-control! bg-accent-ink px-3.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent dark:bg-accent dark:text-canvas"
              aria-label="新建资料"
              onClick={(event) => {
                lastEntityButtonRef.current = event.currentTarget;
                beginCreateEntity();
              }}
            >
              <Plus className="size-3.5" aria-hidden />
              新建资料
            </Button>
              </>
            ) : (
              <Button
                size="sm"
                variant="ghost"
                aria-label="重新读取"
                disabled={loading}
                onClick={() => {
                  setDetailRefreshToken((token) => token + 1);
                  void load(projectId);
                }}
              >
                重新读取
              </Button>
            )}
          </div>
      </header>

      {notice ? (
        // 这一条是**这一面自己的回执**（“已写入 人物.md”）。面板里还有别的 role=status
        // （各个分段自己的读取中），所以给它一个稳定的名字，量具才不用去猜第几个。
        <p role="status" data-testid="story-notice" className="text-ui text-ink-2">
          {notice}
        </p>
      ) : null}

      {copySourceId && entities.some((row) => row.id === copySourceId) ? (
        <MaterialCopyDialog
          projectId={projectId}
          source={entities.find((row) => row.id === copySourceId) as (typeof entities)[number]}
          onClose={() => setCopySourceId(null)}
          onCopied={(entityId) => {
            setCopySourceId(null);
            openEntityGuarded(entityId);
          }}
        />
      ) : null}

      {leaveRequest ? (
        <MaterialLeaveDialog
          reason={leaveRequest.reason}
          entityName={selectedEntity?.name}
          onChoose={(choice) => {
            const resolve = leaveRequest.resolve;
            setLeaveRequest(null);
            resolve(choice);
          }}
        />
      ) : null}

      {typeManagerOpen ? (
        <MaterialManagerDialog title="类型管理" onClose={closeMaterialManagers}>
          <MaterialTypeManager
            projectId={projectId}
            onChanged={() => {
              materialLibrary.refresh();
              // 目录变了，筛选控件的选项也要跟着变，不然刚建的类型要刷新才出现。
              loadMaterialTypes();
              // 改名/停用/新建字段都会影响详情里的类型档（字段目录、模板块、图标颜色）。
              setDetailRefreshToken((token) => token + 1);
            }}
            onCreated={(entityId) => {
              closeMaterialManagers();
              openEntityGuarded(entityId);
            }}
          />
        </MaterialManagerDialog>
      ) : null}

      {templateManagerOpen ? (
        <MaterialManagerDialog title="模板管理" onClose={closeMaterialManagers}>
          <MaterialTemplateManager
            projectId={projectId}
            onChanged={() => {
              materialLibrary.refresh();
              // 模板变了，详情里的“应用模板”要重新读一次目录。
              setDetailRefreshToken((token) => token + 1);
            }}
          />
        </MaterialManagerDialog>
      ) : null}

      {face === 'entities' ? (
        <>
          {/* 两栏常驻（Figma 204）：左边是资料列表，右边是统一卡片 —— 选中一条不是"换页"，
              列表留在原地，作者还能接着点下一条。 */}
          <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 md:grid-cols-[minmax(15rem,18.75rem)_minmax(0,1fr)]">
            <div
              className={cn(
                'min-h-0 flex-col',
                selectedEntityId || creatingEntity ? 'hidden md:flex' : 'flex',
              )}
              data-testid="story-entity-list-pane"
            >
              {materialNotice ? (
                <p role="status" data-testid="material-notice" className="shrink-0 px-1 pb-1 text-ui text-ink-2">
                  {materialNotice}
                </p>
              ) : null}
              <MaterialLibrary
                entities={materialTypedRows ?? visibleEntities}
                typeLabels={entityTypeLabels}
                selectedEntityId={selectedEntityId}
                collapsedGroups={collapsedEntityKinds}
                onToggleGroup={toggleEntityGroup}
                treeRef={entityTreeRef}
                onTreeKeyDown={handleEntityTreeKeyDown}
                onTreeFocus={setActiveTreeKey}
                tabIndexFor={entityTreeTabIndex}
                error={detail}
                emptyText={emptyText(entities.length)}
                start={materialTypedRows ? 0 : entityPageStart}
                hasMore={materialTypedRows ? materialLibrary.hasMore : entitiesHasMore}
                loading={materialTypedRows ? materialLibrary.loading : loadingMoreEntities}
                onPageStartChange={materialTypedRows ? () => {} : setEntityPageStart}
                onLoadMore={
                  materialTypedRows
                    ? async () => {
                        await materialLibrary.loadMore();
                        return 0;
                      }
                    : loadEntityNextPage
                }
                onOpen={openEntityGuarded}
                onEdit={editEntity}
                onOpenSource={openEntitySource}
                highlights={materialLibrary.highlights}
                highlightsHasMore={materialLibrary.highlightsHasMore}
                highlightsLoading={materialLibrary.highlightsLoading}
                highlightsError={materialLibrary.highlightsError}
                highlightedIds={materialHighlightIds}
                onToggleHighlight={toggleMaterialHighlight}
                onLoadMoreHighlights={() => void materialLibrary.loadMoreHighlights()}
                tagsById={materialTagsById}
                onEditTags={saveMaterialTags}
                onCopyEntity={setCopySourceId}
                displayEntriesById={materialDisplayById}
                typeFilter={materialTypeFilter}
                entityTypes={materialEntityTypes}
                onTypeFilterChange={(typeId) => {
                  setMaterialTypeFilter(typeId);
                  setListPageStart(0);
                }}
              />
            </div>
            {creatingEntity ? (
              <EntityCreatePanel
                entityTypes={entityTypes}
                kind={kind}
                name={name}
                summary={summary}
                busy={busy}
                onKindChange={setKind}
                onNameChange={setName}
                onSummaryChange={setSummary}
                onCreate={() => void submitEntity()}
                onBack={cancelCreateEntity}
              />
            ) : selectedEntity ? (
              <EntityDetailPanel
                key={`${projectId}:${selectedEntity.id}`}
                projectId={projectId}
                entity={selectedEntity}
                kindLabel={storyEntityKindLabel(selectedEntity.kind, entityTypes.find((type) => type.id === selectedEntity.kind)?.label)}
                namesById={namesById}
                entityOptions={entities.map((row) => ({ id: row.id, label: row.name }))}
                entitySummaries={Object.fromEntries(entities.map((row) => [row.id, row.summary]))}
                relationTypes={relationTypes}
                sourcePath={sourceOf(selectedEntity)}
                refreshToken={detailRefreshToken}
                onOpenSource={openSource}
                materialTypeId={materialLibrary.itemsById.get(selectedEntity.id)?.type_id ?? null}
                onOpenEntity={openEntity}
                onEditStoryline={(threadId) => void openRelatedStoryline(threadId)}
                onOpenLegacyManager={openLegacyManager}
                onUpdate={patchSelectedEntity}
                onUpdateRelationship={(row, patch) => patchRelationship(row, patch)}
                onEntityReloaded={acceptEntityReload}
                onDeleteEntity={() => handleEntityDeleted(selectedEntity.id)}
                onCreateRelationship={(args) => addRelationship(args)}
                onRelationshipCreated={() => setDetailRefreshToken((token) => token + 1)}
                startInEdit={editTarget?.id === selectedEntity.id}
                editRequestToken={editTarget?.token ?? 0}
              />
            ) : remoteEntityState.kind !== 'idle' ? (
              <div className="flex min-h-0 items-center justify-center rounded-control border border-dashed border-line p-4 text-center text-ui text-ink-3">
                {remoteEntityState.kind === 'loading' ? (
                  <p role="status">正在读取这条资料…</p>
                ) : (
                  <div>
                    <p role="alert">无法打开资料：{remoteEntityState.message}</p>
                  </div>
                )}
              </div>
            ) : (
              <div className="hidden min-h-0 items-center justify-center rounded-control border border-dashed border-line text-center text-ui text-ink-3 md:flex">
                选择一条资料查看关联关系、事实与原文证据。
              </div>
            )}
          </div>
        </>
      ) : null}

      {face === 'relationships' ? (
        <>
          <ul className="min-h-0 flex-1 overflow-auto text-ui">
            {visibleRelationships.map((row) => (
              <li key={row.id} className="flex items-center gap-2 border-b border-line py-1.5" data-story-result-card>
                <span className="font-medium">{namesById.get(row.source_entity_id) ?? row.source_entity_id}</span>
                <span className="text-ink-2">{storyRelationTypeLabel(row.relation_type, relationTypes)}</span>
                <span className="font-medium">{namesById.get(row.target_entity_id) ?? row.target_entity_id}</span>
                <span className="ml-auto text-ink-3">{storyConfidenceLabel(row.confidence)}</span>
              </li>
            ))}
            {relationships.length === 0 ? (
              <li className="py-2 text-ink-3">{emptyText(relationships.length)}</li>
            ) : null}
          </ul>
          <StoryResultPagination
            label="关系"
            start={listPageStart}
            count={relationships.length}
            hasMore={listHasMore}
            loading={loadingMoreList}
            onPageStartChange={setListPageStart}
            onLoadMore={loadListNextPage}
          />
          {entities.length < 2 ? (
            <p className="border-t border-line pt-2 text-ui text-ink-3">
              登记关系需要两条已读取的设定：先切到「设定」读到至少两条，再回来。
            </p>
          ) : (
            <div className="flex items-end gap-2 border-t border-line pt-2 text-ui">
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
                    {storyRelationTypeLabel(type.id, relationTypes)}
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
          <ul className="min-h-0 flex-1 overflow-auto text-ui" data-testid="story-fact-list">
            {visibleFacts.map((row) => (
              <li
                key={row.id}
                className="flex items-center gap-2 border-b border-line py-1.5"
                data-testid="story-fact-row"
                data-story-result-card
              >
                <span className="font-medium">{namesById.get(row.subject_entity_id) ?? row.subject_entity_id}</span>
                <span className="text-ink-2">{row.predicate}</span>
                <span className="font-medium">
                  {row.object_entity_id
                    ? namesById.get(row.object_entity_id) ?? row.object_entity_id
                    : row.object_value}
                </span>
                <span className="ml-auto shrink-0 text-ink-3">{storyConfidenceLabel(row.confidence)}</span>
                {/* 状态是这一行的事实，选项只给服务端接受的那几个；答复回来之前不许再改一次。 */}
                <select
                  aria-label="事实状态"
                  value={row.status}
                  disabled={patchingFact !== null}
                  onChange={(event) => void patchFact(row.id, { status: event.target.value })}
                >
                  {FACT_STATUSES.map((status) => (
                    <option key={status} value={status}>
                      {storyFactStatusLabel(status)}
                    </option>
                  ))}
                </select>
              </li>
            ))}
            {facts.length === 0 ? <li className="py-2 text-ink-3">{emptyText(facts.length)}</li> : null}
          </ul>
          <StoryResultPagination
            label="事实"
            start={listPageStart}
            count={facts.length}
            hasMore={listHasMore}
            loading={loadingMoreList}
            onPageStartChange={setListPageStart}
            onLoadMore={loadListNextPage}
          />
          {entities.length === 0 ? (
            <p className="border-t border-line pt-2 text-ui text-ink-3">
              登记事实要先有主体：切到「设定」读到至少一条设定，再回来 —— 主体只能从服务端列出的设定里挑。
            </p>
          ) : (
          <div className="flex items-end gap-2 border-t border-line pt-2 text-ui">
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
              className="w-24 rounded-chip border border-line bg-inset px-2 py-1"
              value={factForm.predicate}
              onChange={(event) => setFactForm((current) => ({ ...current, predicate: event.target.value }))}
              placeholder="守着 / 认识"
            />
            <input
              aria-label="事实对象"
              className="min-w-0 flex-1 rounded-chip border border-line bg-inset px-2 py-1"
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
          {!projectEventsOpen ? (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="quiet"
                data-testid="project-events-trigger"
                onClick={() => openProjectEvents(null)}
              >
                项目事件
              </Button>
              <span className="text-meta text-ink-3">集中维护跨故事线复用的事件。</span>
            </div>
          ) : null}
          {!projectEventsOpen ? <ul
            className="min-h-0 flex-1 overflow-auto text-ui"
            data-testid="story-thread-list"
          >
            {openingThreadId ? <li role="status" className="py-2 text-ui text-ink-3">正在打开关联故事线…</li> : null}
            {visibleThreads.map((row) => (
              <li
                key={row.id}
                className="border-b border-line py-2"
                data-testid="story-thread-row"
                data-story-result-card
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span className="min-w-0 truncate font-medium" title={row.title}>{row.title}</span>
                  <span className="min-w-0 flex-1 truncate text-ink-2" title={row.summary}>{row.summary}</span>
                  <span className="shrink-0 text-ink-3" title={storyThreadStatusLabel(row.status)}>
                    {storyThreadStatusLabel(row.status)}
                  </span>
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`编辑故事线 ${row.title}`}
                    disabled={patchingThread !== null || openingThreadId !== null}
                    onClick={() => {
                      if (editingThreadId === row.id) {
                        setEditingThreadId(null);
                        return;
                      }
                      beginThreadEdit(row);
                    }}
                  >
                    {editingThreadId === row.id ? '取消编辑' : '编辑'}
                  </Button>
                </div>
                {editingThreadId === row.id ? (
                  <div className="mt-2 grid gap-2 rounded-chip bg-inset p-2 sm:grid-cols-2" aria-label={`编辑 ${row.title}`}>
                    <label className="grid gap-1 text-meta text-ink-2">
                      标题
                      <input
                        aria-label="编辑故事线标题"
                        className="min-w-0 rounded-chip border border-line bg-surface px-2 py-1 text-ui text-ink"
                        value={threadEditForm.title}
                        onChange={(event) => setThreadEditForm((current) => ({ ...current, title: event.target.value }))}
                      />
                    </label>
                    <label className="grid gap-1 text-meta text-ink-2">
                      状态
                      <select
                        aria-label="故事线状态"
                        className="rounded-chip border border-line bg-surface px-2 py-1 text-ui text-ink"
                        value={threadEditForm.status}
                        onChange={(event) => setThreadEditForm((current) => ({ ...current, status: event.target.value }))}
                      >
                        {THREAD_STATUSES.map((status) => (
                          <option key={status} value={status}>
                            {storyThreadStatusLabel(status)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="grid gap-1 text-meta text-ink-2 sm:col-span-2">
                      简介
                      <textarea
                        aria-label="编辑故事线简介"
                        className="min-h-16 resize-y rounded-chip border border-line bg-surface px-2 py-1 text-ui text-ink"
                        value={threadEditForm.summary}
                        onChange={(event) => setThreadEditForm((current) => ({ ...current, summary: event.target.value }))}
                      />
                    </label>
                    <fieldset className="grid gap-2 rounded-chip border border-line p-2 sm:col-span-2">
                      <legend className="px-1 text-meta text-ink-2">关联人物与地点</legend>
                      <ul className="flex flex-wrap gap-1" aria-label="已关联人物与地点">
                        {threadEditForm.entityIds.map((id) => {
                          const label = threadEntityLabels[id] ?? id;
                          return (
                            <li key={id}>
                              <Button
                                size="xs"
                                variant="quiet"
                                aria-label={`移除关联 ${label}`}
                                onClick={() => toggleThreadEntity(id)}
                              >
                                {label} ×
                              </Button>
                            </li>
                          );
                        })}
                        {threadEditForm.entityIds.length === 0 ? <li className="text-meta text-ink-3">尚未关联人物或地点。</li> : null}
                      </ul>
                      <div className="flex flex-wrap gap-2">
                        <input
                          aria-label="搜索可关联人物与地点"
                          className="min-w-0 flex-1 rounded-chip border border-line bg-surface px-2 py-1 text-ui text-ink"
                          value={threadEntityQuery}
                          onChange={(event) => {
                            setThreadEntityQuery(event.target.value);
                            setThreadEntityOptions({ kind: 'idle' });
                          }}
                          placeholder="按名字或简介搜索"
                        />
                        <Button size="sm" variant="ghost" onClick={() => void searchThreadEntities()}>
                          搜索人物与地点
                        </Button>
                      </div>
                      {threadEntityOptions.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">搜索人物与地点中…</p> : null}
                      {threadEntityOptions.kind === 'failed' ? <p role="status" className="text-meta text-red">人物与地点选项读不到：{threadEntityOptions.detail}</p> : null}
                      {threadEntityOptions.kind === 'ok' ? (
                        <ul className="max-h-32 space-y-1 overflow-auto text-ui" aria-label="人物与地点搜索结果">
                          {threadEntityOptions.rows.map((entity) => {
                            const selected = threadEditForm.entityIds.includes(entity.id);
                            return (
                              <li key={entity.id} className="flex items-center gap-2">
                                <span className="min-w-0 flex-1 truncate" title={entity.name}>
                                  {entity.name} · {storyEntityKindLabel(entity.kind)} · {storyEntityStatusLabel(entity.status)}
                                </span>
                                <Button
                                  size="xs"
                                  variant="quiet"
                                  aria-pressed={selected}
                                  aria-label={`${selected ? '已关联' : '关联'} ${entity.name}`}
                                  disabled={selected}
                                  onClick={() => toggleThreadEntity(entity.id)}
                                >
                                  {selected ? '已关联' : '关联'}
                                </Button>
                              </li>
                            );
                          })}
                          {threadEntityOptions.rows.length === 0 ? <li className="text-ink-3">没有匹配的设定。</li> : null}
                        </ul>
                      ) : null}
                      <p className="text-meta text-ink-3">搜索覆盖服务端列出的各状态；每档最多显示 200 条，缩小关键词可继续查找。保存使用稳定 ID。</p>
                    </fieldset>
                    <fieldset className="grid gap-2 rounded-chip border border-line p-2 sm:col-span-2">
                      <legend className="px-1 text-meta text-ink-2">关联章节</legend>
                      <ul className="flex flex-wrap gap-1" aria-label="已关联章节">
                        {threadEditForm.chapterIds.map((id) => {
                          const chapter = threadChapterOptions.kind === 'ok'
                            ? threadChapterOptions.rows.find((item) => item.id === id)
                            : undefined;
                          const label = chapter?.title ?? id;
                          return (
                            <li key={id}>
                              <Button
                                size="xs"
                                variant="quiet"
                                aria-label={`移除章节关联 ${label}`}
                                onClick={() => toggleThreadChapter(id)}
                              >
                                {label} ×
                              </Button>
                            </li>
                          );
                        })}
                        {threadEditForm.chapterIds.length === 0 ? <li className="text-meta text-ink-3">尚未关联章节。</li> : null}
                      </ul>
                      <label className="grid gap-1 text-meta text-ink-2">
                        筛选已登记章节
                        <input
                          aria-label="筛选可关联章节"
                          className="min-w-0 rounded-chip border border-line bg-surface px-2 py-1 text-ui text-ink"
                          value={threadChapterQuery}
                          onChange={(event) => setThreadChapterQuery(event.target.value)}
                          placeholder="章节标题或文稿路径"
                        />
                      </label>
                      {threadChapterOptions.kind === 'loading' ? <p role="status" className="text-meta text-ink-3">读取章节中…</p> : null}
                      {threadChapterOptions.kind === 'failed' ? <p role="status" className="text-meta text-red">章节选项读不到：{threadChapterOptions.detail}</p> : null}
                      {threadChapterOptions.kind === 'ok' ? (
                        <ul className="max-h-32 space-y-1 overflow-auto text-ui" aria-label="可关联章节列表">
                          {threadChapterOptions.rows
                            .filter((chapter) => !threadChapterQuery.trim()
                              || `${chapter.title} ${chapter.note_path}`.toLocaleLowerCase().includes(threadChapterQuery.trim().toLocaleLowerCase()))
                            .map((chapter) => (
                              <li key={chapter.id}>
                                <label className="flex min-w-0 items-center gap-2">
                                  <input
                                    type="checkbox"
                                    aria-label={`关联章节 ${chapter.title}`}
                                    checked={threadEditForm.chapterIds.includes(chapter.id)}
                                    onChange={() => toggleThreadChapter(chapter.id)}
                                  />
                                  <span className="min-w-0 truncate" title={chapter.note_path}>
                                    {chapter.title} · {chapter.status} · {chapter.note_path}
                                  </span>
                                </label>
                              </li>
                            ))}
                          {threadChapterOptions.rows.filter((chapter) => !threadChapterQuery.trim()
                            || `${chapter.title} ${chapter.note_path}`.toLocaleLowerCase().includes(threadChapterQuery.trim().toLocaleLowerCase())).length === 0
                            ? <li className="text-ink-3">没有匹配章节。</li>
                            : null}
                        </ul>
                      ) : null}
                    </fieldset>
                    <label className="grid gap-1 text-meta text-ink-2 sm:col-span-2">
                      本次修改说明（将写入 Story Commit）
                      <textarea
                        aria-label="本次修改说明"
                        className="min-h-14 resize-y rounded-chip border border-line bg-surface px-2 py-1 text-ui text-ink"
                        value={threadEditForm.message}
                        onChange={(event) => setThreadEditForm((current) => ({ ...current, message: event.target.value }))}
                        placeholder="例如：第八章揭晓了门外人的身份"
                      />
                    </label>
                    <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
                      <Button
                        size="sm"
                        onClick={() => void submitThreadEdit()}
                        disabled={patchingThread !== null || !threadEditForm.title.trim() || !threadEditForm.message.trim()}
                      >
                        {patchingThread === row.id ? '正在保存…' : '保存故事线'}
                      </Button>
                      <span className="text-meta text-ink-3">保存会创建 Story Commit；状态和修改说明由你确认。</span>
                    </div>
                  </div>
                ) : null}
                <StoryThreadNodesPanel
                  key={`${projectId}:${row.id}:${detailRefreshToken}`}
                  projectId={projectId}
                  threadId={row.id}
                  refreshToken={detailRefreshToken}
                  eventRefreshToken={eventRefreshToken}
                  expanded={activeThreadNodesId === row.id}
                  onExpandedChange={(expanded) => setActiveThreadNodesId(expanded ? row.id : null)}
                  onEventCardsRendered={restoreThreadEventFocus}
                  onOpenEvidence={openSource}
                  onOpenEvent={openProjectEvent}
                />
              </li>
            ))}
            {threads.length === 0 ? <li className="py-2 text-ink-3">{emptyText(threads.length)}</li> : null}
          </ul> : null}
          {!projectEventsOpen ? <StoryResultPagination
            label="故事线"
            start={listPageStart}
            count={threads.length}
            pageSize={listPageSize}
            hasMore={listHasMore}
            loading={loadingMoreList}
            onPageStartChange={(start) => {
              setListPageStart(start);
              setActiveThreadNodesId(null);
            }}
            onLoadMore={loadListNextPage}
          /> : null}
          <div hidden={projectEventsOpen} className="flex items-end gap-2 border-t border-line pt-2 text-ui">
            <input
              aria-label="伏笔标题"
              className="w-40 rounded-chip border border-line bg-inset px-2 py-1"
              value={threadForm.title}
              onChange={(event) => setThreadForm((current) => ({ ...current, title: event.target.value }))}
              placeholder="还没收束的那件事"
            />
            <input
              aria-label="伏笔简介"
              className="min-w-0 flex-1 rounded-chip border border-line bg-inset px-2 py-1"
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
          <p hidden={projectEventsOpen} className="text-ui text-ink-3">
            修改标题、简介或状态需填写 Story Commit 说明；状态仅提供服务端接受的选项。
          </p>
          {projectEventsOpen ? (
            <StoryEventsPanel
              projectId={projectId}
              focusEventId={projectEventFocusId}
              onBack={() => {
                setProjectEventsOpen(false);
                setProjectEventFocusId(null);
              }}
              onChanged={() => setEventRefreshToken((token) => token + 1)}
              onOpenEvidence={openSource}
            />
          ) : null}
        </>
      ) : null}
    </section>
  );
}
