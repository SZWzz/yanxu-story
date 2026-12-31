import { reasoningOptionLabel } from '../../lib/reasoningLabels';
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { Button, ListBox, Radio, RadioGroup, SearchField, Switch } from '@heroui/react';

import './model-picker.css';
import type { ModelCatalog } from '../../services/retrieval';
import type { ModelSettings } from '../../services/settings';
import {
  MODEL_CATALOG_CACHE_TTL_MS,
  requestModelCatalog,
  readModelCatalogCache,
  type ModelCatalogResult,
} from './modelCatalogCache';

type ReasoningOption = { value: string; label?: string };
type CatalogState =
  | { kind: 'loading' }
  | {
      kind: 'ready';
      catalog: ModelCatalog;
      warning: string;
      refreshError: string;
      savedAt: number;
      refreshing: boolean;
    }
  | { kind: 'failed'; message: string };

interface ModelPickerDialogProps {
  projectId: string;
  settings: ModelSettings;
  saving: boolean;
  anchor: HTMLButtonElement | null;
  onClose: () => void;
  onApply: (model: string, reasoningEffort?: string) => Promise<{ ok: true } | { ok: false; message: string }>;
  onEditModels: () => void;
}

const EDGE = 8;
const GAP = 8;
const LIST_WIDTH = 336;
const OPTIONS_WIDTH = 264;
const MIN_OPTIONS_WIDTH = 256;
const PANEL_MAX_HEIGHT = 560;
const DESKTOP_MIN_RESERVE_HEIGHT = 460;
const DETAIL_RESERVE_HEIGHT = 320;

type PickerPosition = {
  detailLeft: number;
  detailTop: number;
  detailWidth: number;
  detailInline: boolean;
  popoverHeight: number;
  maxHeight: number;
  detailMaxHeight: number;
};

function defaultEffort(options: ReasoningOption[], preferred: string): string {
  if (options.some((option) => option.value === preferred)) return preferred;
  return options.find((option) => option.value === 'none')?.value ?? options[0]?.value ?? '';
}


function requestErrorMessage(result: Exclude<ModelCatalogResult, { kind: 'ok' }>): string {
  if (result.kind === 'unauthorized') return '需要登录才能读取服务商模型清单。';
  if (result.kind === 'refused') return result.message;
  return result.detail;
}

function catalogWarning(catalog: ModelCatalog): string {
  return catalog.status === 'failed'
    ? catalog.message || '暂时无法从模型服务获取清单，以下是已知的模型。'
    : '';
}

function savedTimeLabel(savedAt: number): string {
  const date = new Date(savedAt);
  return Number.isNaN(date.getTime())
    ? ''
    : `已保存 · ${date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })}`;
}

function readyState(
  catalog: ModelCatalog,
  savedAt: number,
  refreshing: boolean,
  refreshError = '',
): CatalogState {
  return {
    kind: 'ready',
    catalog,
    warning: catalogWarning(catalog),
    refreshError,
    savedAt,
    refreshing,
  };
}

export function ModelPickerDialog({
  projectId,
  settings,
  saving,
  anchor,
  onClose,
  onApply,
  onEditModels,
}: ModelPickerDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const listPanelRef = useRef<HTMLDivElement>(null);
  const optionsRef = useRef<HTMLElement>(null);
  const detailRowRef = useRef<HTMLElement | null>(null);
  const modelRowsRef = useRef(new Map<string, HTMLElement>());
  const interactionRef = useRef<'mouse' | 'keyboard' | 'touch'>('mouse');
  const searchRef = useRef<HTMLInputElement>(null);
  const hideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pointerInDetailRef = useRef(false);
  const busyRef = useRef(saving);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [searchTerm, setSearchTerm] = useState('');
  const [catalogState, setCatalogState] = useState<CatalogState>(() => {
    const cached = readModelCatalogCache(projectId, settings.provider);
    return cached ? readyState(cached.catalog, cached.savedAt, false) : { kind: 'loading' };
  });
  const [selectedModel, setSelectedModel] = useState(settings.model);
  const [selectedEffort, setSelectedEffort] = useState(
    settings.reasoningEffort || settings.effectiveReasoningEffort || 'none',
  );
  const [detailModel, setDetailModel] = useState<string | null>(null);
  const [position, setPosition] = useState<PickerPosition>({
    detailLeft: EDGE,
    detailTop: EDGE,
    detailWidth: OPTIONS_WIDTH,
    detailInline: false,
    popoverHeight: 0,
    maxHeight: 480,
    detailMaxHeight: 480,
  });
  const [applying, setApplying] = useState(false);
  const [saveMessage, setSaveMessage] = useState('');
  const busy = saving || applying;
  busyRef.current = busy;

  useEffect(() => {
    let live = true;
    const cached = readModelCatalogCache(projectId, settings.provider, settings.baseUrl);
    if (cached) setCatalogState(readyState(cached.catalog, cached.savedAt, false));
    else setCatalogState({ kind: 'loading' });

    const cacheIsFresh = cached !== null
      && cached.catalog.status !== 'failed'
      && Date.now() - cached.savedAt < MODEL_CATALOG_CACHE_TTL_MS;
    if (cacheIsFresh && refreshVersion === 0) return () => { live = false; };

    if (cached) setCatalogState(readyState(cached.catalog, cached.savedAt, true));
    // The server uses its saved provider connection. No provider URL or credential is sent here.
    void requestModelCatalog(projectId, settings.provider, settings.baseUrl).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        if (cached) {
          setCatalogState(readyState(
            cached.catalog,
            cached.savedAt,
            false,
            `刷新失败，继续使用已保存的清单（${requestErrorMessage(result)}）`,
          ));
        } else {
          setCatalogState({ kind: 'failed', message: requestErrorMessage(result) });
        }
        return;
      }
      setCatalogState(readyState(result.catalog, Date.now(), false));
    }).catch(() => {
      if (!live) return;
      if (cached) {
        setCatalogState(readyState(cached.catalog, cached.savedAt, false, '刷新失败，继续使用已保存的清单。'));
      } else {
        setCatalogState({ kind: 'failed', message: '模型清单读取失败，请稍后重试。' });
      }
    });
    return () => {
      live = false;
    };
  }, [projectId, settings.provider, settings.baseUrl, refreshVersion]);

  useEffect(() => {
    setSelectedModel(settings.model);
    setSelectedEffort(settings.reasoningEffort || settings.effectiveReasoningEffort || 'none');
  }, [settings.model, settings.reasoningEffort, settings.effectiveReasoningEffort]);

  const catalog = catalogState.kind === 'ready' ? catalogState.catalog : null;
  const models = useMemo(() => {
    const available = catalog?.models ?? [];
    const saved = settings.model.trim();
    if (!saved) return available;
    return [saved, ...available.filter((model) => model !== saved)];
  }, [catalog?.models, settings.model]);
  const filteredModels = useMemo(() => {
    const query = searchTerm.trim().toLocaleLowerCase();
    return query ? models.filter((model) => model.toLocaleLowerCase().includes(query)) : models;
  }, [models, searchTerm]);

  function optionsFor(model: string): ReasoningOption[] {
    const listedOptions = catalog?.reasoningEffortOptionsByModel?.[model];
    if (listedOptions?.length) return listedOptions;
    return model === settings.model ? settings.reasoningEffortOptions : [];
  }

  const currentEffort = settings.reasoningEffort || settings.effectiveReasoningEffort || 'none';
  const detailOptions = detailModel ? optionsFor(detailModel) : [];
  const detailEffort = defaultEffort(
    detailOptions,
    detailModel === selectedModel
      ? selectedEffort
      : detailModel === settings.model ? currentEffort : 'none',
  );
  const binaryThinkingMode = detailOptions.some((option) => option.value === 'enabled')
    && !detailOptions.some((option) => option.value !== 'none' && option.value !== 'enabled');
  const strengthOptions = detailOptions.filter((option) => option.value !== 'none' && option.value !== 'enabled');
  const supportsThinking = binaryThinkingMode || strengthOptions.length > 0;
  const thinkingEnabled = binaryThinkingMode
    ? detailEffort === 'enabled'
    : detailEffort !== 'none' && detailEffort !== '';
  const refreshing = catalogState.kind === 'loading'
    || (catalogState.kind === 'ready' && catalogState.refreshing);

  function clearHideTimer() {
    if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
    hideTimerRef.current = null;
  }

  function scheduleHideOptions() {
    if (interactionRef.current === 'touch') return;
    clearHideTimer();
    hideTimerRef.current = setTimeout(() => {
      if (pointerInDetailRef.current) return;
      const active = document.activeElement;
      if (optionsRef.current?.contains(active)) return;
      if (interactionRef.current === 'keyboard' && detailRowRef.current?.contains(active)) return;
      setDetailModel(null);
    }, 220);
  }

  function showOptions(model: string, row = modelRowsRef.current.get(model) ?? null) {
    clearHideTimer();
    detailRowRef.current = row;
    setDetailModel(model);
  }

  async function saveConfiguration(model: string, effort: string, options: ReasoningOption[]) {
    if (!model || busyRef.current) return;
    busyRef.current = true;
    setApplying(true);
    setSaveMessage('保存中…');
    let outcome: { ok: true } | { ok: false; message: string };
    try {
      outcome = await onApply(model, options.length > 0 ? effort : undefined);
    } catch {
      outcome = { ok: false, message: '模型设置没有保存，当前配置仍然有效。' };
    }
    setApplying(false);
    busyRef.current = saving;
    if (outcome.ok) {
      setSelectedModel(model);
      setSelectedEffort(effort);
      setSaveMessage('已保存');
    } else {
      setSaveMessage(outcome.message);
    }
  }

  function selectModel(model: string) {
    showOptions(model);
    setSaveMessage('');
    if (model === selectedModel) return;
    const options = optionsFor(model);
    const effort = defaultEffort(options, model === settings.model ? currentEffort : 'none');
    void saveConfiguration(model, effort, options);
  }

  function updateThinking(enabled: boolean) {
    if (!detailModel || !supportsThinking || busy) return;
    const nextEffort = enabled
      ? binaryThinkingMode
        ? 'enabled'
        : detailEffort !== 'none' && detailEffort !== ''
          ? detailEffort
          : strengthOptions[0]?.value ?? 'none'
      : 'none';
    void saveConfiguration(detailModel, nextEffort, detailOptions);
  }

  function updateStrength(value: string) {
    if (!detailModel || busy) return;
    void saveConfiguration(detailModel, value, detailOptions);
  }

  function editModels() {
    onClose();
    onEditModels();
  }

  useLayoutEffect(() => {
    searchRef.current?.focus({ preventScroll: true });
  }, [anchor]);

  useLayoutEffect(() => {
    if (!anchor) return;
    const updatePosition = () => {
      const listPanel = listPanelRef.current;
      if (!listPanel) return;

      const viewportWidth = window.innerWidth;
      const viewportHeight = window.innerHeight;
      const maxHeight = Math.max(160, Math.min(PANEL_MAX_HEIGHT, viewportHeight - EDGE * 2));
      const listRect = listPanel.getBoundingClientRect();
      const rowRect = detailRowRef.current?.getBoundingClientRect();
      const roomLeft = listRect.left - EDGE - GAP;
      const roomRight = viewportWidth - EDGE - listRect.right - GAP;
      const sideRoom = Math.max(roomLeft, roomRight);
      const canFitBesideList = sideRoom >= MIN_OPTIONS_WIDTH;
      const detailInline = Boolean(detailModel) && !canFitBesideList;
      // Keep the popover's box stable while the detail pane opens without forcing
      // an oversized empty void below short lists on desktop.
      const measuredListHeight = Math.min(maxHeight, Math.max(listRect.height, listPanel.offsetHeight));
      const anchorRect = anchor.getBoundingClientRect();
      const spaceAboveAnchor = Math.max(0, anchorRect.top - EDGE - GAP);
      const spaceBelowAnchor = Math.max(0, viewportHeight - anchorRect.bottom - EDGE - GAP);
      // The trigger prefers the top. When the two sides differ by less than
      // the gap, reserve only what fits above instead of forcing a flip.
      const availableHeight = canFitBesideList && spaceAboveAnchor + GAP >= spaceBelowAnchor
        ? Math.floor(spaceAboveAnchor) : Math.max(spaceAboveAnchor, spaceBelowAnchor);
      const sideAvailableHeight = Math.max(160, Math.min(maxHeight, availableHeight));
      const popoverHeight = Math.min(
        viewportHeight - EDGE * 2,
        canFitBesideList
          ? Math.max(Math.min(measuredListHeight, sideAvailableHeight), Math.min(sideAvailableHeight, DESKTOP_MIN_RESERVE_HEIGHT))
          : Math.min(sideAvailableHeight, measuredListHeight + GAP + DETAIL_RESERVE_HEIGHT),
      );
      const detailWidth = canFitBesideList
        ? Math.min(OPTIONS_WIDTH, sideRoom)
        : Math.min(OPTIONS_WIDTH, viewportWidth - EDGE * 2);
      const detailOnLeft = roomLeft >= detailWidth || roomLeft >= roomRight;
      const detailX = canFitBesideList
        ? detailOnLeft ? listRect.left - detailWidth - GAP : listRect.right + GAP
        : listRect.left;
      const desiredTop = canFitBesideList ? (rowRect?.top ?? listRect.top) : listRect.bottom + GAP;
      const surfaceBottom = canFitBesideList
        ? Math.min(viewportHeight - EDGE, listRect.top + popoverHeight)
        : viewportHeight - EDGE;
      // On desktop keep the flyout aligned with its row. Scroll long settings
      // inside the pane before moving it up to preserve a usable minimum height.
      const detailMaxHeight = canFitBesideList
        ? Math.min(maxHeight, Math.max(160, Math.floor(surfaceBottom - desiredTop)))
        : Math.min(320, Math.max(140, viewportHeight - EDGE * 2 - Math.min(200, measuredListHeight)));
      const detailHeight = Math.min(optionsRef.current?.offsetHeight || 320, detailMaxHeight);
      const detailY = Math.max(EDGE, Math.min(desiredTop, surfaceBottom - detailHeight));
      const rootRect = dialogRef.current?.getBoundingClientRect() ?? listRect;
      const next = {
        detailLeft: detailX - rootRect.left,
        detailTop: detailY - rootRect.top,
        detailWidth,
        detailInline,
        popoverHeight,
        maxHeight,
        detailMaxHeight,
      };
      setPosition((current) => Object.keys(next).every((key) => (
        current[key as keyof PickerPosition] === next[key as keyof PickerPosition]
      )) ? current : next);
    };

    updatePosition();
    let frame = 0;
    const updateAfterPopoverReposition = () => {
      updatePosition();
      if (frame) window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(updatePosition);
    };
    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(updatePosition);
    if (listPanelRef.current) resizeObserver?.observe(listPanelRef.current);
    if (optionsRef.current) resizeObserver?.observe(optionsRef.current);
    window.addEventListener('resize', updateAfterPopoverReposition);
    window.addEventListener('scroll', updateAfterPopoverReposition, true);
    return () => {
      if (frame) window.cancelAnimationFrame(frame);
      resizeObserver?.disconnect();
      window.removeEventListener('resize', updateAfterPopoverReposition);
      window.removeEventListener('scroll', updateAfterPopoverReposition, true);
    };
  }, [anchor, detailModel, detailOptions.length, strengthOptions.length, supportsThinking, catalogState, selectedModel, searchTerm, saveMessage]);

  useEffect(() => () => {
    if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
  }, []);

  useEffect(() => {
    if (!detailModel) pointerInDetailRef.current = false;
  }, [detailModel]);

  useEffect(() => {
    if (detailModel && !filteredModels.includes(detailModel)) setDetailModel(null);
  }, [detailModel, filteredModels]);

  if (!anchor || typeof document === 'undefined') return null;

  const listStatus = catalogState.kind === 'loading'
    ? '正在读取…'
    : catalogState.kind === 'ready'
      ? catalogState.refreshing ? '正在刷新…' : savedTimeLabel(catalogState.savedAt)
      : '读取失败';

  return (
    <div
      ref={dialogRef}
      data-testid="model-picker-dialog"
      style={{
        width: `min(${LIST_WIDTH}px, calc(100vw - ${EDGE * 2}px))`,
        minHeight: `${position.popoverHeight}px`,
      }}
      className="relative block text-ink"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onKeyDownCapture={(event) => {
        if (['Tab', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'ArrowRight'].includes(event.key)) interactionRef.current = 'keyboard';
      }}
      onPointerMoveCapture={(event) => { interactionRef.current = event.pointerType === 'touch' ? 'touch' : 'mouse'; }}
      onPointerDownCapture={(event) => { interactionRef.current = event.pointerType === 'touch' ? 'touch' : 'mouse'; }}
      onPointerUpCapture={(event) => {
        if (event.pointerType !== 'touch' || busy) return;
        for (const [model, row] of modelRowsRef.current) {
          if (row.contains(event.target as Node)) {
            showOptions(model, row);
            break;
          }
        }
      }}
    >
      <div
        ref={listPanelRef}
        style={{ maxHeight: `${position.maxHeight}px` }}
        className="pointer-events-auto flex min-h-0 min-w-0 w-full flex-col overflow-hidden rounded-window bg-surface shadow-overlay"
        onPointerLeave={(event) => {
          const next = event.relatedTarget;
          if (next instanceof Node && optionsRef.current?.contains(next)) return;
          const under = typeof document.elementFromPoint === 'function'
            ? document.elementFromPoint(event.clientX, event.clientY)
            : null;
          if (under && dialogRef.current?.contains(under)) return;
          scheduleHideOptions();
        }}
      >
        <div className="border-b border-line-soft p-3 pb-2">
          <SearchField
            aria-label="搜索模型"
            value={searchTerm}
            onChange={setSearchTerm}
            variant="secondary"
            className="model-picker-search"
          >
            <SearchField.Group className="flex h-9 w-full items-center gap-2 rounded-control border border-line-soft bg-field px-2.5 transition-colors focus-within:border-accent focus-within:bg-surface focus-within:ring-2 focus-within:ring-accent/20">
              <SearchField.SearchIcon className="size-4 shrink-0 text-ink-3" />
              <SearchField.Input
                ref={searchRef}
                aria-label="搜索模型"
                placeholder="搜索模型…"
                className="min-w-0 flex-1 border-0 bg-transparent p-0 text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:outline-none"
              />
              <SearchField.ClearButton aria-label="清空搜索模型" className="shrink-0 text-ink-3" />
            </SearchField.Group>
          </SearchField>
        </div>

        <div className="flex min-h-8 items-center gap-2 px-3 pt-2">
          <h3 className="text-meta font-medium tracking-wide text-ink-3">模型</h3>
          {catalogState.kind === 'ready' && filteredModels.length > 0 ? (
            <span aria-hidden="true" className="rounded-chip bg-inset px-1.5 py-0.5 text-meta text-ink-3 tabular-nums">
              {filteredModels.length}
            </span>
          ) : null}
          <span className="ml-auto min-w-0 truncate text-meta text-ink-3" role="status">{listStatus}</span>
        </div>

        {catalogState.kind === 'failed' ? (
          <p role="alert" className="mx-3 mt-2 rounded-control bg-inset px-3 py-2 text-ui text-red">
            {catalogState.message}
          </p>
        ) : null}
        {catalogState.kind === 'ready' && catalogState.refreshError ? (
          <p role="status" className="mx-3 mt-2 rounded-control bg-inset px-3 py-2 text-ui text-orange">
            {catalogState.refreshError}
          </p>
        ) : null}
        {catalogState.kind === 'ready' && catalogState.warning ? (
          <p role="status" className="mx-3 mt-2 rounded-control bg-inset px-3 py-2 text-ui text-orange">
            {catalogState.warning}
          </p>
        ) : null}
        {saveMessage ? (
          <p
            role={saveMessage === '保存中…' || saveMessage === '已保存' ? 'status' : 'alert'}
            aria-live="polite"
            className={`mx-3 mt-2 text-meta ${saveMessage === '保存中…' || saveMessage === '已保存' ? 'text-ink-3' : 'text-red'}`}
          >
            {saveMessage}
          </p>
        ) : null}

        <ListBox
          aria-label="模型"
          selectionMode="single"
          onAction={(key) => { if (typeof key === 'string') showOptions(key); }}
          selectedKeys={new Set(selectedModel ? [selectedModel] : [])}
          onSelectionChange={(keys) => {
            if (keys === 'all') return;
            const [model] = Array.from(keys);
            if (typeof model === 'string') selectModel(model);
          }}
          style={{ maxHeight: `${Math.max(96, position.maxHeight - (!position.detailInline ? 200 : 360))}px` }}
          className={`model-picker-listbox min-h-0 flex-1 overflow-y-auto ${filteredModels.length > 0 ? 'p-2' : 'p-0'}`}
        >
          {filteredModels.map((model) => {
            const isCurrent = model === selectedModel;
            return (
              <ListBox.Item
                key={model}
                id={model}
                ref={(element) => {
                  if (element) modelRowsRef.current.set(model, element);
                  else modelRowsRef.current.delete(model);
                }}
                textValue={model}
                isDisabled={busy}
                onPointerEnter={(event) => {
                  if (event.pointerType === 'touch') return;
                  interactionRef.current = 'mouse';
                  showOptions(model, event.currentTarget);
                }}
                onPointerLeave={scheduleHideOptions}
                onBlur={scheduleHideOptions}
                onFocus={(event) => {
                  if (interactionRef.current === 'keyboard') showOptions(model, event.currentTarget);
                }}
                onKeyDown={(event) => {
                  if (event.key !== 'ArrowRight') return;
                  event.preventDefault();
                  showOptions(model, event.currentTarget);
                  window.requestAnimationFrame(() => {
                    const target = optionsRef.current?.querySelector<HTMLElement>('input:not(:disabled), button:not(:disabled), [tabindex="0"]');
                    (target ?? optionsRef.current)?.focus();
                  });
                }}
                className={`group/model flex min-h-10 w-full items-center justify-between gap-3 rounded-control px-3 py-1.5 text-left text-ui text-ink-2 transition-colors data-[focused=true]:bg-hover data-[disabled=true]:opacity-50 ${isCurrent ? 'bg-accent-tint/70 font-medium text-ink data-[selected=true]:bg-accent-tint/70' : ''}`}
              >
                <span className="min-w-0 flex-1 break-all">{model}</span>
                {isCurrent ? <ListBox.ItemIndicator className="shrink-0 text-accent" /> : null}
              </ListBox.Item>
            );
          })}
        </ListBox>
        {catalogState.kind === 'loading' ? (
          <div role="status" aria-label="正在读取模型清单" className="space-y-2 px-3 py-2">
            <span className="sr-only">正在读取模型清单</span>
            {[0, 1, 2].map((row) => <span key={row} className="block h-9 rounded-control bg-inset" />)}
          </div>
        ) : null}
        {filteredModels.length === 0 && catalogState.kind !== 'loading' ? (
          <p className="px-3 py-4 text-ui text-ink-3">
            {models.length ? '没有匹配的模型。' : '服务商没有返回模型清单。'}
          </p>
        ) : null}

        <footer className="flex items-center justify-between gap-2 border-t border-line-soft bg-inset/40 px-3 py-2">
          <Button
            size="sm"
            variant="tertiary"
            isDisabled={refreshing}
            aria-label="刷新模型清单"
            onPress={() => setRefreshVersion((value) => value + 1)}
          >
            {refreshing ? '刷新中…' : '刷新模型'}
          </Button>
          <Button size="sm" variant="tertiary" onPress={editModels}>编辑模型…</Button>
        </footer>
      </div>

      {detailModel ? (
        <section
          ref={optionsRef}
          tabIndex={-1}
          aria-label={`${detailModel} 的思考设置`}
          className="pointer-events-auto absolute z-10 min-h-0 overflow-y-auto rounded-window bg-surface p-3.5 shadow-overlay"
          style={{
            left: position.detailLeft,
            top: position.detailTop,
            width: position.detailWidth,
            maxHeight: position.detailMaxHeight,
          } as CSSProperties}
          onPointerEnter={() => {
            pointerInDetailRef.current = true;
            clearHideTimer();
          }}
          onPointerLeave={() => {
            pointerInDetailRef.current = false;
            scheduleHideOptions();
          }}
          onBlur={scheduleHideOptions}
        >
          <h3 className="text-ui font-semibold text-ink">模型能力与思考选项</h3>
          <p className="mt-1 break-all font-mono text-meta text-ink-3">{detailModel}</p>

          <div className="mt-3 flex items-center justify-between gap-3 rounded-control border border-line-soft bg-inset/50 p-2.5">
            <div>
              <p className="text-ui font-medium text-ink">思考模式</p>
              <p className="mt-1 text-meta text-ink-3">{supportsThinking ? thinkingEnabled ? '已开启' : '已关闭' : '不支持'}</p>
            </div>
            {supportsThinking ? (
              <Switch
                aria-label="思考开关"
                isSelected={thinkingEnabled}
                isDisabled={busy}
                onChange={updateThinking}
                className="shrink-0"
              >
                <Switch.Content>
                  <Switch.Control className="shrink-0">
                    <Switch.Thumb />
                  </Switch.Control>
                </Switch.Content>
              </Switch>
            ) : (
              <span className="text-meta text-ink-3">未提供</span>
            )}
          </div>

          <div className="mt-3 border-t border-line-soft pt-3">
            <h4 className="text-meta font-medium text-ink-2">推理强度</h4>
            {strengthOptions.length > 0 ? (
              <RadioGroup
                aria-label="推理强度"
                value={detailEffort}
                onChange={updateStrength}
                isDisabled={!thinkingEnabled || busy}
                className="mt-2 grid gap-1"
              >
                {strengthOptions.map((option) => (
                  <Radio key={option.value} value={option.value} className="min-w-0">
                    <Radio.Content className="flex min-h-8 w-full items-center gap-2 rounded-control px-2.5 text-ui text-ink-2 transition-colors hover:bg-hover data-[selected=true]:bg-accent-tint/70 data-[selected=true]:font-medium data-[selected=true]:text-ink data-[disabled=true]:cursor-not-allowed data-[disabled=true]:opacity-45">
                      <Radio.Control>
                        <Radio.Indicator />
                      </Radio.Control>
                      {reasoningOptionLabel(option)}
                    </Radio.Content>
                  </Radio>
                ))}
              </RadioGroup>
            ) : binaryThinkingMode ? (
              <p className="mt-2 text-meta leading-relaxed text-ink-3">该模型只支持开启或关闭思考，不支持强度控制。</p>
            ) : (
              <p className="mt-2 text-meta leading-relaxed text-ink-3">服务商没有提供该模型的思考或推理选项。</p>
            )}
          </div>
        </section>
      ) : null}
    </div>
  );
}
