import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import { Button } from '../../components/ui/Button';
import { fetchProviderModels, type ModelCatalog } from '../../services/retrieval';
import type { ModelSettings } from '../../services/settings';
import {
  MODEL_CATALOG_CACHE_TTL_MS,
  readModelCatalogCache,
  writeModelCatalogCache,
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
const PANEL_MAX_HEIGHT = 560;

function defaultEffort(options: ReasoningOption[], preferred: string): string {
  if (options.some((option) => option.value === preferred)) return preferred;
  return options.find((option) => option.value === 'none')?.value ?? options[0]?.value ?? '';
}

function effortLabel(option: ReasoningOption): string {
  if (option.label) return option.label;
  const labels: Record<string, string> = {
    minimal: '极低',
    low: '低',
    medium: '中',
    high: '高',
    xhigh: '极高',
    max: '最高',
    ultra: '超高',
  };
  return labels[option.value] ?? option.value;
}

function requestErrorMessage(result: Exclude<Awaited<ReturnType<typeof fetchProviderModels>>, { kind: 'ok' }>): string {
  if (result.kind === 'unauthorized') return '需要登录才能读取服务商模型清单。';
  if (result.kind === 'refused') return result.message;
  return result.detail;
}

function catalogWarning(catalog: ModelCatalog): string {
  return catalog.status === 'failed'
    ? catalog.message || '服务商暂时没有返回模型清单，以下为服务端已知模型。'
    : '';
}

function savedTimeLabel(savedAt: number): string {
  const date = new Date(savedAt);
  return Number.isNaN(date.getTime())
    ? ''
    : `已保存 · ${date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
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

type PickerPosition = {
  left: number;
  top: number;
  width: number;
  maxHeight: number;
  optionsLeft: number;
  optionsTop: number;
  optionsWidth: number;
  optionsMaxHeight: number;
};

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
  const optionsRef = useRef<HTMLElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const modelRowsRef = useRef(new Map<string, HTMLButtonElement>());
  const hideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const busyRef = useRef(saving);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [searchTerm, setSearchTerm] = useState('');
  const [position, setPosition] = useState<PickerPosition>({
    left: EDGE,
    top: EDGE,
    width: LIST_WIDTH,
    maxHeight: 480,
    optionsLeft: EDGE,
    optionsTop: EDGE,
    optionsWidth: OPTIONS_WIDTH,
    optionsMaxHeight: 480,
  });
  const [catalogState, setCatalogState] = useState<CatalogState>(() => {
    const cached = readModelCatalogCache(projectId, settings.provider);
    return cached ? readyState(cached.catalog, cached.savedAt, false) : { kind: 'loading' };
  });
  const [selectedModel, setSelectedModel] = useState(settings.model);
  const [selectedEffort, setSelectedEffort] = useState(
    settings.reasoningEffort || settings.effectiveReasoningEffort || 'none',
  );
  const [detailModel, setDetailModel] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [saveMessage, setSaveMessage] = useState('');
  const busy = saving || applying;
  busyRef.current = busy;

  useEffect(() => {
    let live = true;
    const cached = readModelCatalogCache(projectId, settings.provider);
    if (cached) setCatalogState(readyState(cached.catalog, cached.savedAt, false));
    else setCatalogState({ kind: 'loading' });

    const cacheIsFresh = cached !== null
      && cached.catalog.status !== 'failed'
      && Date.now() - cached.savedAt < MODEL_CATALOG_CACHE_TTL_MS;
    if (cacheIsFresh && refreshVersion === 0) return () => { live = false; };

    if (cached) setCatalogState(readyState(cached.catalog, cached.savedAt, true));
    // The server uses its saved provider connection. No provider URL or credential is sent here.
    void fetchProviderModels(projectId).then((result) => {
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
      writeModelCatalogCache(projectId, settings.provider, result.catalog);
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
  }, [projectId, settings.provider, refreshVersion]);

  const catalog = catalogState.kind === 'ready' ? catalogState.catalog : null;
  const models = useMemo(() => {
    const available = catalog?.models ?? [];
    return [...new Set([settings.model, ...available].filter((model) => model.trim() !== ''))];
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

  function close(returnFocus: boolean) {
    onClose();
    if (returnFocus) anchor?.focus();
  }

  function clearHideTimer() {
    if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
    hideTimerRef.current = null;
  }

  function scheduleHideOptions() {
    clearHideTimer();
    hideTimerRef.current = setTimeout(() => {
      const active = document.activeElement;
      if (!dialogRef.current?.contains(active) && !optionsRef.current?.contains(active)) {
        setDetailModel(null);
      }
    }, 180);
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
    setDetailModel(model);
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
    if (!anchor) return;
    const updatePosition = () => {
      const triggerRect = anchor.getBoundingClientRect();
      const viewportWidth = window.innerWidth;
      const viewportHeight = window.innerHeight;
      const width = Math.max(0, Math.min(LIST_WIDTH, viewportWidth - EDGE * 2));
      const maxHeight = Math.max(160, Math.min(PANEL_MAX_HEIGHT, viewportHeight - EDGE * 2));
      const height = Math.min(dialogRef.current?.offsetHeight || 420, maxHeight);
      const spaceAbove = triggerRect.top - EDGE;
      const spaceBelow = viewportHeight - triggerRect.bottom - EDGE;
      const openAbove = spaceAbove >= height || spaceAbove >= spaceBelow;
      const proposedTop = openAbove ? triggerRect.top - height - GAP : triggerRect.bottom + GAP;
      const proposedLeft = triggerRect.right - width;
      const left = Math.max(EDGE, Math.min(proposedLeft, viewportWidth - width - EDGE));
      const top = Math.max(EDGE, Math.min(proposedTop, viewportHeight - height - EDGE));

      const rowRect = detailModel ? modelRowsRef.current.get(detailModel)?.getBoundingClientRect() : null;
      const optionsHeight = Math.min(optionsRef.current?.offsetHeight || 320, maxHeight);
      const roomLeft = left - EDGE - GAP;
      const roomRight = viewportWidth - EDGE - (left + width) - GAP;
      const optionsWidth = Math.max(0, Math.min(OPTIONS_WIDTH, Math.max(roomLeft, roomRight)));
      const optionsOnLeft = roomLeft >= optionsWidth || roomLeft >= roomRight;
      const proposedOptionsLeft = optionsOnLeft ? left - optionsWidth - GAP : left + width + GAP;
      const optionsLeft = Math.max(EDGE, Math.min(proposedOptionsLeft, viewportWidth - optionsWidth - EDGE));
      const proposedOptionsTop = rowRect?.top ?? top;
      const optionsTop = Math.max(EDGE, Math.min(proposedOptionsTop, viewportHeight - optionsHeight - EDGE));
      const next = {
        left,
        top,
        width,
        maxHeight,
        optionsLeft,
        optionsTop,
        optionsWidth,
        optionsMaxHeight: maxHeight,
      };
      setPosition((current) => Object.keys(next).every((key) => (
        current[key as keyof PickerPosition] === next[key as keyof PickerPosition]
      )) ? current : next);
    };

    updatePosition();
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      const insideDialog = dialogRef.current?.contains(target) || optionsRef.current?.contains(target);
      if (!anchor.contains(target) && !insideDialog && !busyRef.current) onClose();
    };
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busyRef.current) {
        event.preventDefault();
        close(true);
      }
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', keyboard);
    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', updatePosition, true);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', keyboard);
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', updatePosition, true);
    };
  }, [anchor, onClose, detailModel, catalogState, selectedModel, searchTerm, saveMessage]);

  useLayoutEffect(() => {
    searchRef.current?.focus({ preventScroll: true });
  }, [anchor]);

  useEffect(() => () => {
    if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
  }, []);

  useEffect(() => {
    if (detailModel && !filteredModels.includes(detailModel)) setDetailModel(null);
  }, [detailModel, filteredModels]);

  if (!anchor || typeof document === 'undefined') return null;

  const listStatus = catalogState.kind === 'loading'
    ? '正在读取…'
    : catalogState.kind === 'ready'
      ? catalogState.refreshing ? '正在刷新…' : savedTimeLabel(catalogState.savedAt)
      : '';

  return createPortal(
    <>
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="false"
        aria-label="选择模型"
        style={{ position: 'fixed', left: `${position.left}px`, top: `${position.top}px`, width: `${position.width}px`, maxHeight: `${position.maxHeight}px` }}
        className="z-50 flex flex-col overflow-hidden rounded-card border border-line bg-surface text-ink shadow-card outline-none"
        data-testid="model-picker-dialog"
        onPointerEnter={clearHideTimer}
        onPointerLeave={scheduleHideOptions}
      >
        <div className="border-b border-line p-3 pb-2">
          <input
            ref={searchRef}
            type="search"
            aria-label="搜索模型"
            placeholder="搜索模型…"
            value={searchTerm}
            onChange={(event) => setSearchTerm(event.target.value)}
            className="h-9 w-full rounded-control border border-line bg-inset px-3 text-ui text-ink outline-none placeholder:text-ink-3 focus:border-accent focus:ring-2 focus:ring-accent/20"
          />
        </div>

        <div className="flex min-h-9 items-center gap-2 px-3 pt-1">
          <h3 className="text-ui font-medium text-ink-2">模型</h3>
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

        <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 py-1" style={{ maxHeight: `${Math.max(96, position.maxHeight - 200)}px` }}>
          {filteredModels.map((model) => {
            const isCurrent = model === selectedModel;
            return (
              <li key={model}>
                <button
                  ref={(node) => {
                    if (node) modelRowsRef.current.set(model, node);
                    else modelRowsRef.current.delete(model);
                  }}
                  type="button"
                  data-model-option
                  data-model-id={model}
                  aria-pressed={isCurrent}
                  disabled={busy}
                  onClick={() => selectModel(model)}
                  onPointerEnter={() => { clearHideTimer(); setDetailModel(model); }}
                  onFocus={() => { clearHideTimer(); setDetailModel(model); }}
                  className={`flex min-h-[40px] w-full items-center justify-between gap-3 rounded-control px-2.5 text-left text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50 ${isCurrent ? 'bg-inset text-ink' : 'text-ink-2 hover:bg-hover'}`}
                >
                  <span className="min-w-0 break-all">{model}</span>
                  {isCurrent ? <span aria-label="当前模型" className="shrink-0 text-accent">✓</span> : null}
                </button>
              </li>
            );
          })}
          {catalogState.kind === 'loading' ? (
            <li role="status" aria-label="正在读取模型清单" className="space-y-1.5 py-1">
              <span className="sr-only">正在读取模型清单</span>
              {[0, 1, 2].map((row) => <span key={row} className="block h-9 rounded-control bg-inset" />)}
            </li>
          ) : null}
          {filteredModels.length === 0 && catalogState.kind !== 'loading' ? (
            <li className="px-2.5 py-4 text-ui text-ink-3">
              {models.length ? '没有匹配的模型。' : '服务商没有返回模型清单。'}
            </li>
          ) : null}
        </ul>

        <footer className="flex items-center justify-between gap-2 border-t border-line px-2 py-2">
          <Button
            size="sm"
            variant="quiet"
            disabled={refreshing}
            aria-label="刷新模型清单"
            onClick={() => setRefreshVersion((value) => value + 1)}
          >
            {refreshing ? '刷新中…' : '刷新模型'}
          </Button>
          <Button size="sm" variant="quiet" onClick={editModels}>编辑模型…</Button>
        </footer>
      </div>

      {detailModel ? (
        <section
          ref={optionsRef}
          aria-label={`${detailModel} 的思考设置`}
          style={{ position: 'fixed', left: `${position.optionsLeft}px`, top: `${position.optionsTop}px`, width: `${position.optionsWidth}px`, maxHeight: `${position.optionsMaxHeight}px` }}
          className="z-50 flex flex-col overflow-y-auto rounded-card border border-line bg-surface p-3 text-ink shadow-card"
          onPointerEnter={clearHideTimer}
          onPointerLeave={scheduleHideOptions}
        >
          <h3 className="text-ui font-medium text-ink">选项</h3>
          <p className="mt-1 break-all text-meta text-ink-3">{detailModel}</p>

          <div className="mt-3 flex items-center justify-between gap-3">
            <div>
              <p className="text-ui font-medium text-ink-2">思考</p>
              <p className="mt-0.5 text-meta text-ink-3">{supportsThinking ? thinkingEnabled ? '开启' : '关闭' : '不支持'}</p>
            </div>
            {supportsThinking ? (
              <button
                type="button"
                role="switch"
                aria-label="思考开关"
                aria-checked={thinkingEnabled}
                disabled={busy}
                onClick={() => updateThinking(!thinkingEnabled)}
                className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-surface disabled:opacity-50 ${thinkingEnabled ? 'bg-accent' : 'bg-line-strong'}`}
              >
                <span aria-hidden className={`size-5 rounded-full bg-white shadow-sm transition-transform ${thinkingEnabled ? 'translate-x-[22px]' : 'translate-x-0.5'}`} />
              </button>
            ) : (
              <span className="text-meta text-ink-3">未提供</span>
            )}
          </div>

          <div className="mt-3 border-t border-line pt-3">
            <h4 className="text-ui font-medium text-ink-2">推理强度</h4>
            {strengthOptions.length > 0 ? (
              <div className="mt-2 grid gap-1" role="group" aria-label="推理强度">
                {strengthOptions.map((option) => {
                  const selected = detailEffort === option.value;
                  return (
                    <button
                      key={option.value}
                      type="button"
                      aria-pressed={selected}
                      disabled={!thinkingEnabled || busy}
                      onClick={() => updateStrength(option.value)}
                      className={`flex min-h-8 items-center justify-between rounded-control px-2.5 text-left text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45 ${selected ? 'bg-inset text-ink' : 'text-ink-2 hover:bg-hover'}`}
                    >
                      <span>{effortLabel(option)}</span>
                      {selected ? <span aria-hidden className="text-accent">✓</span> : null}
                    </button>
                  );
                })}
              </div>
            ) : binaryThinkingMode ? (
              <p className="mt-2 text-meta leading-relaxed text-ink-3">该模型只支持开启或关闭思考，不支持强度控制。</p>
            ) : (
              <p className="mt-2 text-meta leading-relaxed text-ink-3">服务商没有提供该模型的思考或推理选项。</p>
            )}
          </div>
        </section>
      ) : null}
    </>,
    document.body,
  );
}
