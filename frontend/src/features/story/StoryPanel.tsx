import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { BookStack, Filter, NavArrowDown, Plus, Refresh } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { WorkspaceEmptyState } from '../../components/ui/WorkspaceEmptyState';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { cn } from '../../lib/utils';
import { useDismissibleMenu } from '../../lib/useDismissibleMenu';

import { useDocumentsStore } from '../../state/documents';
import type { EvidenceSelection } from '../../state/documents';
import { useLayoutStore } from '../../state/layout';
import {
  FACT_STATUSES,
  fetchChapters,
  fetchEntities,
  fetchEntity,
  fetchStoryThread,
  type StoryChapterRow,
  type StoryEntityRow,
  type StoryThreadRow,
} from '../../services/story';
import { StoryThreadsPanel } from './StoryThreadsPanel';
import { emptyThreadEditForm } from './StoryThreadPayoffControls';
import { useStoryStore, type StoryFace } from '../../state/story';
import { EntityCreatePanel, EntityDetailPanel } from './EntityDetailPanel';
import { MaterialManagerDialog } from './material-library/MaterialManagerDialog';
import { StoryResultPagination, STORY_RESULT_CARD_LIMIT } from './StoryResultPagination';
import { StoryFaceBar } from './StoryFaceBar';
import { useMaterialLibrary } from './material-library/useMaterialLibrary';
import { MaterialTypeManager } from './material-types/MaterialTypeManager';
import { MaterialTemplateManager } from './material-templates/MaterialTemplateManager';
import { MaterialCopyDialog } from './material-copy/MaterialCopyDialog';
import { EntityDeletionDialog } from './entity-deletion/EntityDeletionAction';
import { patchMaterialPreferences, type MaterialLibraryItem } from '../../services/storyMaterials';
import { MaterialLibrary, materialGroups } from './material-library/MaterialLibrary';
import { MaterialSearchField } from './material-library/MaterialSearchField';
import { MaterialTypeNavigation } from './material-library/MaterialTypeNavigation';
import { MaterialQuickAccess } from './material-library/MaterialQuickAccess';
import { RecentMaterialShortcuts } from './material-library/RecentMaterialShortcuts';
import { EMPTY_RECENT_MATERIALS, useMaterialRecents } from './material-library/materialRecents';
import { materialDisplayEntries } from './material-library/materialDisplay';
import { materialProjectionRows } from './material-library/materialProjection';
import { fetchMaterialTypes, type MaterialType } from '../../services/storyMaterials';
import { MaterialLeaveDialog } from './material-editing/MaterialLeaveDialog';
import {
  activeSection,
  applyLeaveChoice,
  closeSection,
  hasDirtyActiveSection,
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

const PRIMARY_FACES: ReadonlyArray<{ id: StoryFace; label: string; hint: string }> = [
  { id: 'entities', label: '资料库', hint: '人物、组织、地点、物件、世界与规则条目' },
  { id: 'threads', label: '故事线', hint: '故事线、伏笔回收窗口与它们的收束状态' },
];

export const ADVANCED_FACES: ReadonlyArray<{ id: StoryFace; label: string; hint: string }> = [
  { id: 'facts', label: '事实', hint: '主谓宾形式的事实，含未确认的' },
];
/** 名字后面那份菜单的顺序：先常用三面，再高级三面（设计里没有标签条，这是它唯一的入口）。 */
export const FACE_MENU: ReadonlyArray<{ group: string | null; faces: ReadonlyArray<{ id: StoryFace; label: string }> }> = [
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
export function StoryPanel({
  projectId,
  onContinueWorkflow,
  docked = false,
}: {
  projectId: string;
  onContinueWorkflow?: (prompt: string) => void;
  onOpenVersion?: () => void;
  /** 停靠在右侧 Dock 时隐藏页面自己的标题行，避免与 Dock 标签重复。 */
  docked?: boolean;
}) {
  const face = useStoryStore((state) => state.face);
  const filters = useStoryStore((state) => state.filters);
  const entities = useStoryStore((state) => state.entities);
  const entitiesHasMore = useStoryStore((state) => state.entitiesHasMore);
  const loadingMoreEntities = useStoryStore((state) => state.loadingMoreEntities);
  const listHasMore = useStoryStore((state) => state.listHasMore);
  const loadingMoreList = useStoryStore((state) => state.loadingMoreList);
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
  const [factForm, setFactForm] = useState({ subject: '', predicate: '', object: '' });
  const [editingThreadId, setEditingThreadId] = useState<string | null>(null);
  const [openingThreadId, setOpeningThreadId] = useState<string | null>(null);
  const [threadEditForm, setThreadEditForm] = useState(() => emptyThreadEditForm());
  const [threadEntityQuery, setThreadEntityQuery] = useState('');
  const [threadEntityLabels, setThreadEntityLabels] = useState<Record<string, string>>({});
  const [threadEntityOptions, setThreadEntityOptions] = useState<OptionsState<StoryEntityRow>>({ kind: 'idle' });
  const [threadChapterQuery, setThreadChapterQuery] = useState('');
  const [threadChapterOptions, setThreadChapterOptions] = useState<OptionsState<StoryChapterRow>>({ kind: 'idle' });
  const [busy, setBusy] = useState(false);
  const [faceMenuOpen, setFaceMenuOpen] = useState(false);
  const faceMenuRef = useRef<HTMLDivElement | null>(null);
  const faceMenuTriggerRef = useRef<HTMLButtonElement | null>(null);
  const [filterOpen, setFilterOpen] = useState(false);
  const filterMenuRef = useRef<HTMLDivElement | null>(null);
  const filterTriggerRef = useRef<HTMLButtonElement | null>(null);
  const [materialManagementOpen, setMaterialManagementOpen] = useState(false);
  const materialManagementRef = useRef<HTMLDivElement | null>(null);
  const materialManagementTriggerRef = useRef<HTMLButtonElement | null>(null);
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
  const [deleteTarget, setDeleteTarget] = useState<{ entity: StoryEntityRow; request: number } | null>(null);
  const deleteRequest = useRef(0);
  useEffect(() => {
    deleteRequest.current += 1;
    setDeleteTarget(null);
    return () => { deleteRequest.current += 1; };
  }, [projectId]);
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

  useDismissibleMenu(faceMenuOpen, () => setFaceMenuOpen(false), faceMenuRef, faceMenuTriggerRef);
  useDismissibleMenu(filterOpen, () => setFilterOpen(false), filterMenuRef, filterTriggerRef);
  useDismissibleMenu(
    materialManagementOpen,
    () => setMaterialManagementOpen(false),
    materialManagementRef,
    materialManagementTriggerRef,
  );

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
  const visibleFacts = facts.slice(listPageStart, listPageStart + listPageSize);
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
  const activeDocumentPath = useDocumentsStore((state) => state.openDocuments.find((row) => row.documentId === state.activeDocumentId)?.path ?? null);
  const recentMaterials = useMaterialRecents((state) => state.byProject[projectId] ?? EMPTY_RECENT_MATERIALS);
  const openDock = useLayoutStore((state) => state.openDock);

  const openSource = (path: string, selection?: EvidenceSelection) => {
    // The dock owns what "open" means; this panel only asks for the path the server named.
    openDock();
    requestOpenPath(path, selection);
  };

  const openEntity = (entityId: string) => {
    setCreatingEntity(false);
    const listed = entities.find((row) => row.id === entityId);
    if (listed && listed.project_id === projectId) {
      useMaterialRecents.getState().remember(projectId, listed);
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
        useMaterialRecents.getState().remember(projectId, result.entity);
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

  const hasDirtySection = () => hasDirtyActiveSection();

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

  const beginThreadEdit = (row: StoryThreadRow) => {
    setEditingThreadId(row.id);
    setThreadEditForm(emptyThreadEditForm(row));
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
      if (updated) {
        setSelectedEntityRow(updated);
        useMaterialRecents.getState().remember(projectId, updated);
      }
    }
    return outcome;
  };

  const acceptEntityReload = (updated: StoryEntityRow) => {
    if (updated.project_id !== projectId || updated.id !== selectedEntityId) return;
    useMaterialRecents.getState().remember(projectId, updated);
    useStoryStore.setState((state) => ({
      entities: state.entities.map((row) => row.id === updated.id ? updated : row),
    }));
    setSelectedEntityRow(updated);
  };

  const handleEntityDeleted = (entityId?: string) => {
    if (entityId) useMaterialRecents.getState().remove(projectId, entityId);
    // 这条资料没了，它名下的草稿也不该留在浏览器里。
    if (entityId) clearEntityDrafts(projectId, entityId);
    const section = activeSection();
    if (section !== null && (entityId === undefined || section.entityId === entityId)) closeSection(section);
    if (entityId === undefined || selectedEntityId === entityId) {
      entityOpenRequest.current += 1;
      entityDeleteFocusPending.current = true;
      lastEntityButtonRef.current = null;
      setSelectedEntityId(null);
      setSelectedEntityRow(null);
      setRemoteEntityState({ kind: 'idle' });
    } else {
      setDetailRefreshToken((token) => token + 1);
    }
    setEntityPageStart(0);
    void searchEntities(projectId);
    materialLibrary.refresh();
  };

  const focusDeleteOrigin = (entityId: string) => {
    window.requestAnimationFrame(() => {
      const row = [...(entityTreeRef.current?.querySelectorAll<HTMLElement>('[data-material-id]') ?? [])]
        .find((item) => item.dataset.materialId === entityId);
      (row?.querySelector<HTMLButtonElement>('.material-row-more')
        ?? document.getElementById('story-entity-search'))?.focus();
    });
  };

  const requestEntityDeletion = async (entity: StoryEntityRow) => {
    if (entity.project_id !== projectId) return;
    const request = ++deleteRequest.current;
    if (!await canLeave('delete-entity') || request !== deleteRequest.current) {
      if (request === deleteRequest.current) focusDeleteOrigin(entity.id);
      return;
    }
    setMaterialNotice('正在读取待删除资料…');
    try {
      const result = await fetchEntity(projectId, entity.id);
      if (request !== deleteRequest.current) return;
      if (result.kind === 'ok' && result.entity.id === entity.id && result.entity.project_id === projectId) {
        setMaterialNotice(null);
        setDeleteTarget({ entity: result.entity, request });
      } else {
        setMaterialNotice(result.kind === 'not-found' ? '这条资料已不存在，目录已刷新。'
          : '无法读取待删除资料，请重新读取后再试。');
        if (result.kind === 'not-found') handleEntityDeleted(entity.id);
        focusDeleteOrigin(entity.id);
      }
    } catch {
      if (request !== deleteRequest.current) return;
      setMaterialNotice('无法读取待删除资料，请重新读取后再试。');
      focusDeleteOrigin(entity.id);
    }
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

  /**
   * 2026-11-23 第三轮审计 P2-2：错误文案原来直接把服务端的 `detail` 丢给作者
   * （「entities 不是一行列表」「http_500」）。作者看不懂，也不知道该做什么。
   * 这里只留一句人话；技术细节留在 `role="alert"` 的 `title` 里给排查用。
   */
  const emptyText = (count: number) => {
    if (loading) return '读取中';
    if (detail) return '读不到这一面。';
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

  const hasMaterialFilters = Boolean(filters.q.trim() || filters.kind || materialTypeFilter
    || (filters.status && filters.status !== 'active'));
  // Only a successfully read empty first page is an empty workspace. Failures,
  // deep links and pages beyond the first keep their existing recovery controls.
  const showEmptyLibrary = !creatingEntity && !selectedEntity
    && remoteEntityState.kind === 'idle' && !loading && !detail
    && !materialLibrary.loading && !materialLibrary.error
    && (materialTypedRows !== null ? materialTypedRows.length === 0 : entities.length === 0 && entityPageStart === 0);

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

  const searchMaterials = useCallback((q: string) => {
    setFilters({ q });
    setCollapsedEntityKinds([]);
    setActiveTreeKey('');
    setEntityPageStart(0);
    void searchEntities(projectId);
  }, [projectId, setFilters, searchEntities]);

  const loadEntityNextPage = async () => {
    const nextStart = entities.length;
    return await loadMoreEntities() ? nextStart : null;
  };

  const loadListNextPage = async () => {
    const nextStart = face === 'facts' ? facts.length : threads.length;
    return await loadMoreList() ? nextStart : null;
  };

  const materialQuickAccess = (
    <MaterialQuickAccess
      key={projectId}
      projectId={projectId}
      recent={recentMaterials.map((row) => {
        const current = entities.find((item) => item.id === row.id && item.project_id === projectId);
        return current ?? row;
      })}
      activePath={activeDocumentPath}
      onOpen={openEntityGuarded}
      onClear={() => useMaterialRecents.getState().clear(projectId)}
    />
  );

  return (
    <section
      aria-label="故事资料"
      className={cn(
        '@container/materials flex h-full min-h-0 flex-col gap-4 overflow-hidden bg-surface',
        docked ? 'p-3' : 'p-3 @2xl/materials:p-6',
      )}
      data-testid="story-panel"
    >
        {/* 页头一行：左边是这一面的名字与切面入口，右边是搜索与「＋ 新建资料」。
            设计里没有标签条 —— 六条面都挂到名字后面那颗小箭头上（`切换资料面`）。 */}
        <header className={cn('flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line-soft pb-3 text-ui', docked ? 'min-h-10' : 'min-h-12')}>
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
          {!docked ? <div ref={faceMenuRef} className="relative flex items-center gap-1">
            <h2 className="text-display font-semibold">{face === 'entities' ? '故事资料' : currentFace?.label}</h2>
            <button
              ref={faceMenuTriggerRef}
              type="button"
              aria-label="切换资料面"
              aria-expanded={faceMenuOpen}
              aria-haspopup="menu"
              onClick={() => setFaceMenuOpen((open) => !open)}
              className="story-face-toggle grid size-5 place-items-center rounded-full text-ink-3 hover:bg-hover-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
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
          </div> : null}
          {!docked && face !== 'entities' ? (
            <span className="text-ink-3">{currentFace?.hint}</span>
          ) : null}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {face === 'entities' ? (
              <>
            <div ref={filterMenuRef} className="relative">
              <button
                ref={filterTriggerRef}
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
                  <ProjectSelect
                    label="条目类别"
                    ariaLabel="条目类别"
                    className="w-full"
                    triggerClassName="h-7 rounded-control bg-field px-1.5 text-ui text-ink-2"
                    value={filters.kind}
                    placeholder="全部"
                    options={[
                      { id: '', label: '全部' },
                      ...entityTypes.map((type) => ({
                        id: type.id, label: storyEntityKindLabel(type.id, type.label),
                      })),
                    ]}
                    onChange={(kind) => {
                      setFilters({ kind: kind ?? '' });
                      searchEntityTree();
                    }}
                  />
                  <ProjectSelect
                    label="状态"
                    ariaLabel="状态"
                    triggerClassName="h-7 rounded-control bg-field px-1.5 text-ui text-ink-2"
                    value={filters.status}
                    placeholder="全部"
                    options={[
                      { id: '', label: '全部' },
                      ...ENTITY_STATUSES.map((status) => ({
                        id: status, label: storyEntityStatusLabel(status),
                      })),
                    ]}
                    onChange={(status) => {
                      setFilters({ status: status ?? '' });
                      searchEntityTree();
                    }}
                  />
                  {materialTypes.length > 0 ? (
                    <ProjectSelect
                      label="按资料类型筛选"
                      ariaLabel="按资料类型筛选"
                      className="w-full"
                      triggerClassName="h-7 min-w-0 rounded-control bg-field px-1.5 text-ui text-ink-2"
                      value={materialTypeFilter ?? ''}
                      placeholder="全部资料类型"
                      options={[
                        { id: '', label: '全部资料类型' },
                        ...materialTypes.map((type) => ({
                          id: type.id, label: type.active ? type.label : `${type.label}（已停用）`,
                        })),
                      ]}
                      onChange={(typeId) => {
                        setMaterialTypeFilter(typeId || null);
                        setEntityPageStart(0);
                        setListPageStart(0);
                      }}
                    />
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

      <StoryFaceBar face={face} onChangeFace={(next) => { setFaceMenuOpen(false); void changeFace(next); }} />

      {face === 'entities' ? (
        <div className={cn('shrink-0 space-y-3', selectedEntityId || creatingEntity ? 'hidden @min-[48rem]/materials:block' : '')}>
          <MaterialSearchField key={projectId} value={filters.q} onSearch={searchMaterials} />
          <MaterialTypeNavigation
            types={materialTypes}
            value={materialTypeFilter}
            onChange={(typeId) => {
              // A visible type choice replaces the older base-kind filter, while keeping query/status.
              setFilters({ kind: '' });
              setMaterialTypeFilter(typeId);
              setListPageStart(0);
              searchEntityTree();
            }}
          />
        </div>
      ) : null}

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

      {deleteTarget && deleteTarget.entity.project_id === projectId ? (
        <EntityDeletionDialog
          key={`${projectId}:${deleteTarget.entity.id}`}
          projectId={projectId}
          entity={deleteTarget.entity}
          onCancel={() => {
            setDeleteTarget(null);
            focusDeleteOrigin(deleteTarget.entity.id);
          }}
          onEntityReloaded={(entity) => {
            if (deleteTarget.request !== deleteRequest.current || entity.project_id !== projectId
              || entity.id !== deleteTarget.entity.id) return;
            setDeleteTarget({ ...deleteTarget, entity });
            useStoryStore.setState((state) => ({ entities: state.entities.map((row) => row.id === entity.id ? entity : row) }));
            acceptEntityReload(entity);
          }}
          onDeleted={() => {
            if (deleteTarget.request !== deleteRequest.current) return;
            setDeleteTarget(null);
            handleEntityDeleted(deleteTarget.entity.id);
            setMaterialNotice(`已删除“${deleteTarget.entity.name}”。`);
            focusDeleteOrigin(deleteTarget.entity.id);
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
          {showEmptyLibrary ? (
            <div className="flex min-h-0 flex-1 flex-col">
              {materialQuickAccess}
            <WorkspaceEmptyState
              label="资料库空状态"
              title={hasMaterialFilters ? '没有找到匹配的资料' : '从一条故事资料开始'}
              icon={<BookStack className="size-8" />}
              description={hasMaterialFilters
                ? '试试其他关键词，或清除筛选后查看资料。'
                : '记录人物、地点或世界设定。'}
              action={hasMaterialFilters
                ? { label: '清除资料筛选', onClick: () => {
                  setFilters({ q: '', kind: '', status: 'active' });
                  setMaterialTypeFilter(null);
                  searchEntityTree();
                } }
                : { label: '建立第一条资料', onClick: beginCreateEntity }}
            />
            </div>
          ) : (
          /* 按资料面板自身宽度切换，正文并排时优先给详情留下阅读空间。 */
          <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 @min-[48rem]/materials:grid-cols-[minmax(15rem,18.75rem)_minmax(0,1fr)]">
            <div
              className={cn(
                '@container/library min-h-0 flex-col rounded-card border border-line-soft bg-surface p-2',
                selectedEntityId || creatingEntity ? 'hidden @min-[48rem]/materials:flex' : 'flex',
              )}
              data-testid="story-entity-list-pane"
            >
              {materialNotice ? (
                <p role="status" data-testid="material-notice" className="shrink-0 px-1 pb-1 text-ui text-ink-2">
                  {materialNotice}
                </p>
              ) : null}
              {materialQuickAccess}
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
                onRetry={() => void searchEntities(projectId)}
                emptyText={emptyText(entities.length)}
                start={materialTypedRows ? 0 : entityPageStart}
                hasMore={materialTypedRows ? materialLibrary.hasMore : entitiesHasMore}
                // 首次读取与「加载更多」都要算加载中：原来只传了后者，
                // 于是首屏「读取中」既没有 role="status" 也没有分页条（2026-11-23 审计 P2-3）。
                loading={materialTypedRows ? materialLibrary.loading : loading || loadingMoreEntities}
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
                onDeleteEntity={(entity) => { void requestEntityDeletion(entity); }}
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
                onOpenEntity={openEntityGuarded}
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
              <WorkspaceEmptyState
                label="资料阅读提示"
                title="选择一条资料"
                description="左侧按人物、地点、势力等分组；选中一条资料后，可以用「最近查看」「本章资料」继续。"
                icon={<BookStack className="size-8 text-accent-ink" aria-hidden />}
                className="hidden rounded-card bg-surface @min-[48rem]/materials:flex"
              >
                <RecentMaterialShortcuts recent={recentMaterials} onOpen={openEntityGuarded} />
              </WorkspaceEmptyState>
            )}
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
                <ProjectSelect
                  label="事实状态"
                  ariaLabel="事实状态"
                  labelClassName="sr-only"
                  className="w-auto shrink-0"
                  triggerClassName="h-7 rounded-control bg-field px-1.5 text-ui text-ink-2"
                  value={row.status}
                  disabled={patchingFact !== null}
                  options={FACT_STATUSES.map((status) => ({
                    id: status, label: storyFactStatusLabel(status),
                  }))}
                  onChange={(status) => {
                    if (status !== null) void patchFact(row.id, { status });
                  }}
                />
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
          <div className="grid grid-cols-1 gap-2 border-t border-line pt-2 text-ui sm:grid-cols-[minmax(9rem,13rem)_minmax(6rem,9rem)_minmax(0,1fr)_auto] sm:items-end">
            <ProjectSelect
              label="事实主体"
              ariaLabel="事实主体"
              labelClassName="sr-only"
              className="w-full min-w-0"
              value={factForm.subject}
              placeholder="选择主体"
              options={entities.map((row) => ({ id: row.id, label: row.name }))}
              onChange={(subject) => setFactForm((current) => ({ ...current, subject: subject ?? '' }))}
            />
            <ProjectTextField
              label="事实谓语"
              ariaLabel="事实谓语"
              labelClassName="sr-only"
              className="w-full min-w-0"
              inputClassName="bg-inset"
              value={factForm.predicate}
              onChange={(predicate) => setFactForm((current) => ({ ...current, predicate }))}
              placeholder="守着 / 认识"
            />
            <ProjectTextField
              label="事实对象"
              ariaLabel="事实对象"
              labelClassName="sr-only"
              className="min-w-0 flex-1"
              inputClassName="bg-inset"
              value={factForm.object}
              onChange={(object) => setFactForm((current) => ({ ...current, object }))}
              placeholder="对象（设定名或一句话）"
            />
            <Button
              size="sm"
              className="justify-self-start sm:justify-self-end"
              onClick={() => void submitFact()}
              disabled={!factForm.subject || !factForm.predicate.trim() || busy}
            >
              登记事实
            </Button>
          </div>
          )}
        </>
      ) : null}

      {face === 'threads' ? (
        <StoryThreadsPanel
          projectId={projectId}
          threads={threads}
          busy={busy}
          patchingThread={patchingThread}
          listPageStart={listPageStart}
          listPageSize={listPageSize}
          listHasMore={listHasMore}
          loadingMoreList={loadingMoreList}
          emptyText={emptyText}
          projectEventsOpen={projectEventsOpen}
          projectEventFocusId={projectEventFocusId}
          detailRefreshToken={detailRefreshToken}
          eventRefreshToken={eventRefreshToken}
          activeThreadNodesId={activeThreadNodesId}
          openingThreadId={openingThreadId}
          editingThreadId={editingThreadId}
          threadEditForm={threadEditForm}
          threadEntityQuery={threadEntityQuery}
          threadEntityLabels={threadEntityLabels}
          threadEntityOptions={threadEntityOptions}
          threadChapterQuery={threadChapterQuery}
          threadChapterOptions={threadChapterOptions}
          onActiveThreadNodesIdChange={setActiveThreadNodesId}
          onListPageStartChange={setListPageStart}
          onLoadMore={loadListNextPage}
          onOpenProjectEvents={openProjectEvents}
          onCloseProjectEvents={() => {
            setProjectEventsOpen(false);
            setProjectEventFocusId(null);
          }}
          onEventChanged={() => setEventRefreshToken((token) => token + 1)}
          restoreThreadEventFocus={restoreThreadEventFocus}
          openSource={openSource}
          onAddThread={addThread}
          onPatchThread={patchThread}
          onContinueWorkflow={onContinueWorkflow}
          onBeginThreadEdit={beginThreadEdit}
          onCancelThreadEdit={() => setEditingThreadId(null)}
          onThreadEditFormChange={setThreadEditForm}
          onThreadEntityQueryChange={(query) => {
            setThreadEntityQuery(query);
            setThreadEntityOptions({ kind: 'idle' });
          }}
          onSearchThreadEntities={searchThreadEntities}
          onToggleThreadEntity={toggleThreadEntity}
          onThreadChapterQueryChange={setThreadChapterQuery}
          onToggleThreadChapter={toggleThreadChapter}
        />
      ) : null}
    </section>
  );
}
