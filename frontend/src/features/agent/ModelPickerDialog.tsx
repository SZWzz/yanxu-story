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
}

const EDGE = 8;
const LIST_WIDTH = 320;
const MAX_WIDTH = 560;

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

export function ModelPickerDialog({
  projectId,
  settings,
  saving,
  anchor,
  onClose,
  onApply,
}: ModelPickerDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const busyRef = useRef(saving);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [position, setPosition] = useState({ left: EDGE, top: EDGE, width: LIST_WIDTH, maxHeight: 480 });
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
  const [applyError, setApplyError] = useState('');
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

  useLayoutEffect(() => {
    if (!anchor) return;
    const updatePosition = () => {
      const triggerRect = anchor.getBoundingClientRect();
      const viewportWidth = window.innerWidth;
      const viewportHeight = window.innerHeight;
      const desiredWidth = detailModel ? MAX_WIDTH : LIST_WIDTH;
      const width = Math.max(0, Math.min(desiredWidth, viewportWidth - EDGE * 2));
      const maxHeight = Math.max(0, viewportHeight - EDGE * 2);
      const height = Math.min(dialogRef.current?.scrollHeight || 400, maxHeight);
      const spaceAbove = triggerRect.top - EDGE;
      const spaceBelow = viewportHeight - triggerRect.bottom - EDGE;
      const openAbove = spaceAbove >= height || spaceAbove >= spaceBelow;
      const proposedTop = openAbove ? triggerRect.top - height - EDGE : triggerRect.bottom + EDGE;
      const proposedLeft = triggerRect.right - width;
      setPosition({
        left: Math.max(EDGE, Math.min(proposedLeft, viewportWidth - width - EDGE)),
        top: Math.max(EDGE, Math.min(proposedTop, viewportHeight - height - EDGE)),
        width,
        maxHeight,
      });
    };
    updatePosition();

    const outside = (event: PointerEvent) => {
      if (!anchor.contains(event.target as Node) && !dialogRef.current?.contains(event.target as Node) && !busyRef.current) {
        onClose();
      }
    };
    document.addEventListener('pointerdown', outside);
    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', updatePosition, true);
    return () => {
      document.removeEventListener('pointerdown', outside);
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', updatePosition, true);
    };
  }, [anchor, onClose, catalogState, selectedModel, detailModel, applyError, position.width]);

  useLayoutEffect(() => {
    dialogRef.current?.focus({ preventScroll: true });
  }, [anchor]);

  const catalog = catalogState.kind === 'ready' ? catalogState.catalog : null;
  const models = useMemo(() => {
    const available = catalog?.models ?? [];
    return [...new Set([settings.model, ...available].filter((model) => model.trim() !== ''))];
  }, [catalog?.models, settings.model]);
  function optionsFor(model: string): ReasoningOption[] {
    const listedOptions = catalog?.reasoningEffortOptionsByModel?.[model];
    if (listedOptions?.length) return listedOptions;
    return model === settings.model ? settings.reasoningEffortOptions : [];
  }

  const selectedOptions = optionsFor(selectedModel);
  const effectiveSelectedEffort = defaultEffort(selectedOptions, selectedEffort);
  const currentEffort = settings.reasoningEffort || settings.effectiveReasoningEffort || 'none';
  const hasChanges = selectedModel !== settings.model
    || (selectedOptions.length > 0 && selectedEffort !== currentEffort);
  const detailOptions = detailModel ? optionsFor(detailModel) : [];
  const detailIsSelected = detailModel === selectedModel;
  const detailEffort = defaultEffort(
    detailOptions,
    detailIsSelected
      ? effectiveSelectedEffort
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

  function selectModel(model: string) {
    const options = optionsFor(model);
    const preferred = model === settings.model ? currentEffort : 'none';
    setSelectedModel(model);
    setSelectedEffort(defaultEffort(options, preferred));
    setDetailModel(model);
    setApplyError('');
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
    setSelectedModel(detailModel);
    setSelectedEffort(nextEffort);
    setApplyError('');
  }

  function updateStrength(value: string) {
    if (!detailModel || busy) return;
    setSelectedModel(detailModel);
    setSelectedEffort(value);
    setApplyError('');
  }

  async function applySelection() {
    if (!hasChanges || busy || !selectedModel) return;
    setApplyError('');
    setApplying(true);
    let outcome: { ok: true } | { ok: false; message: string };
    try {
      outcome = await onApply(selectedModel, selectedOptions.length > 0 ? effectiveSelectedEffort : undefined);
    } catch {
      outcome = { ok: false, message: '模型设置没有保存，当前配置仍然有效。' };
    }
    setApplying(false);
    if (outcome.ok) close(true);
    else setApplyError(outcome.message);
  }

  if (!anchor || typeof document === 'undefined') return null;

  return createPortal(
    <div
      ref={dialogRef}
      tabIndex={-1}
      role="dialog"
      aria-modal="false"
      aria-label="选择模型"
      style={{ position: 'fixed', left: `${position.left}px`, top: `${position.top}px`, width: `${position.width}px`, maxHeight: `${position.maxHeight}px` }}
      className="z-50 flex flex-col overflow-hidden rounded-card border border-line bg-surface p-2 text-ink shadow-card outline-none"
      data-testid="model-picker-dialog"
      onPointerLeave={() => setDetailModel(null)}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !busyRef.current) {
          event.preventDefault();
          close(true);
        }
      }}
    >
      <div
        className="grid min-h-0 gap-2 overflow-y-auto px-2 pb-1 pt-1"
        style={{
          gridTemplateColumns: detailModel && position.width >= 520
            ? 'minmax(0,1.1fr) minmax(13rem,0.9fr)'
            : 'minmax(0,1fr)',
        }}
      >
        <section aria-label="服务商模型" className="min-w-0">
          <div className="mb-1 flex min-h-8 items-center justify-between gap-2">
            <h3 className="text-ui font-medium text-ink-2">模型</h3>
            <span role="status" className="ml-auto min-w-0 truncate text-meta text-ink-3">
              {catalogState.kind === 'loading'
                ? '正在读取…'
                : catalogState.kind === 'ready'
                  ? catalogState.refreshing ? '正在刷新…' : savedTimeLabel(catalogState.savedAt)
                  : null}
            </span>
            <Button
              size="xs"
              variant="quiet"
              disabled={refreshing}
              aria-label="刷新模型清单"
              onClick={() => setRefreshVersion((value) => value + 1)}
            >
              {refreshing ? '刷新中…' : '刷新'}
            </Button>
          </div>

          {catalogState.kind === 'failed' ? (
            <p role="alert" className="mb-2 rounded-control bg-inset px-3 py-2 text-ui text-red">
              {catalogState.message}
            </p>
          ) : null}
          {catalogState.kind === 'ready' && catalogState.refreshError ? (
            <p role="status" className="mb-2 rounded-control bg-inset px-3 py-2 text-ui text-orange">
              {catalogState.refreshError}
            </p>
          ) : null}
          {catalogState.kind === 'ready' && catalogState.warning ? (
            <p role="status" className="mb-2 rounded-control bg-inset px-3 py-2 text-ui text-orange">
              {catalogState.warning}
            </p>
          ) : null}

          <ul className="max-h-[38vh] space-y-0.5 overflow-y-auto">
            {models.map((model) => {
              const isCurrent = model === settings.model;
              const isSelected = model === selectedModel;
              return (
                <li key={model}>
                  <button
                    type="button"
                    data-model-option
                    data-model-id={model}
                    aria-pressed={isSelected}
                    onClick={() => selectModel(model)}
                    onPointerEnter={() => setDetailModel(model)}
                    onFocus={() => setDetailModel(model)}
                    className={`flex min-h-[42px] w-full items-center justify-between gap-3 rounded-control px-2 text-left text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${isSelected ? 'bg-hover text-ink' : 'text-ink-2 hover:bg-hover'}`}
                  >
                    <span className="min-w-0 break-all">{model}</span>
                    <span className="flex shrink-0 items-center gap-2 text-meta text-ink-3">
                      {isCurrent ? '当前' : null}
                      {isSelected ? <span aria-hidden className="size-1.5 rounded-full bg-accent" /> : null}
                    </span>
                  </button>
                </li>
              );
            })}
            {catalogState.kind === 'loading' ? (
              <li role="status" aria-label="正在读取模型清单" className="space-y-1.5 py-1">
                <span className="sr-only">正在读取模型清单</span>
                {[0, 1, 2].map((row) => (
                  <span key={row} className="block h-10 rounded-control bg-inset" />
                ))}
              </li>
            ) : null}
            {catalogState.kind === 'ready' && models.length === 0 ? (
              <li className="px-2 py-3 text-ui text-ink-3">服务商没有返回模型清单。</li>
            ) : null}
          </ul>
        </section>

        {detailModel ? (
          <section aria-label="模型思考设置" className="min-w-0 rounded-control bg-inset p-3">
            <p className="text-meta text-ink-3">{detailIsSelected ? '已选择模型' : '模型预览'}</p>
            <h3 className="mt-1 break-all text-ui font-medium text-ink">{detailModel}</h3>

            <div className="mt-3 flex items-center justify-between gap-3 border-t border-line pt-3">
              <div>
                <p className="text-ui font-medium text-ink-2">思考</p>
                <p className="mt-0.5 text-meta text-ink-3">
                  {supportsThinking ? thinkingEnabled ? '开启' : '关闭' : '不支持'}
                </p>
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
                  <span
                    aria-hidden
                    className={`size-5 rounded-full bg-white shadow-sm transition-transform ${thinkingEnabled ? 'translate-x-[22px]' : 'translate-x-0.5'}`}
                  />
                </button>
              ) : (
                <span className="text-meta text-ink-3">未提供</span>
              )}
            </div>

            <div className="mt-3 border-t border-line pt-3">
              <h4 className="text-ui font-medium text-ink-2">推理强度</h4>
              {strengthOptions.length > 0 ? (
                <div className="mt-2 flex flex-wrap gap-1.5" role="group" aria-label="推理强度">
                  {strengthOptions.map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      aria-pressed={detailEffort === option.value}
                      disabled={!thinkingEnabled || busy}
                      onClick={() => updateStrength(option.value)}
                      className={`min-h-8 rounded-full border px-3 text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45 ${detailEffort === option.value ? 'border-accent bg-accent text-white' : 'border-line bg-surface text-ink-2 hover:bg-hover'}`}
                    >
                      {effortLabel(option)}
                    </button>
                  ))}
                </div>
              ) : binaryThinkingMode ? (
                <p className="mt-2 text-meta leading-relaxed text-ink-3">该模型只支持开启或关闭思考，不支持强度控制。</p>
              ) : (
                <p className="mt-2 text-meta leading-relaxed text-ink-3">服务商没有提供该模型的思考或推理选项。</p>
              )}
            </div>
            <p className="mt-3 text-meta leading-relaxed text-ink-3">
              模型设置对所有项目生效；模型清单缓存 6 小时。
            </p>
          </section>
        ) : null}
      </div>

      <footer className="mt-1 flex flex-wrap items-center justify-between gap-3 border-t border-line px-2 pt-2">
        <p
          role={applyError ? 'alert' : 'status'}
          aria-live="polite"
          className={`min-w-0 text-ui ${applyError ? 'text-red' : 'text-ink-3'}`}
        >
          {applyError}
        </p>
        <div className="ml-auto flex shrink-0 items-center gap-2">
          <Button size="sm" variant="quiet" disabled={busy} onClick={() => close(true)}>取消</Button>
          <Button size="sm" variant="accent" disabled={!hasChanges || busy} onClick={() => void applySelection()}>
            {busy ? '保存中…' : '应用模型'}
          </Button>
        </div>
      </footer>
    </div>,
    document.body,
  );
}
