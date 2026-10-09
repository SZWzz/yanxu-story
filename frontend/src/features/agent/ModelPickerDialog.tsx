import { useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchProviderModels, type ModelCatalog } from '../../services/retrieval';
import type { ModelSettings } from '../../services/settings';

type ReasoningOption = { value: string; label?: string };
type CatalogState =
  | { kind: 'loading' }
  | { kind: 'ready'; catalog: ModelCatalog; warning: string }
  | { kind: 'failed'; message: string };

interface ModelPickerDialogProps {
  projectId: string;
  settings: ModelSettings;
  saving: boolean;
  onClose: () => void;
  onApply: (model: string, reasoningEffort?: string) => Promise<{ ok: true } | { ok: false; message: string }>;
}

function defaultEffort(options: ReasoningOption[], preferred: string): string {
  if (options.some((option) => option.value === preferred)) return preferred;
  return options.find((option) => option.value === 'none')?.value ?? options[0]?.value ?? '';
}

function requestErrorMessage(result: Exclude<Awaited<ReturnType<typeof fetchProviderModels>>, { kind: 'ok' }>): string {
  if (result.kind === 'unauthorized') return '需要登录才能读取服务商模型清单。';
  if (result.kind === 'refused') return result.message;
  return result.detail;
}

export function ModelPickerDialog({ projectId, settings, saving, onClose, onApply }: ModelPickerDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const busyRef = useRef(saving);
  const [catalogState, setCatalogState] = useState<CatalogState>({ kind: 'loading' });
  const [selectedModel, setSelectedModel] = useState(settings.model);
  const [selectedEffort, setSelectedEffort] = useState(
    settings.reasoningEffort || settings.effectiveReasoningEffort || 'none',
  );
  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState('');
  const busy = saving || applying;
  busyRef.current = busy;

  useEffect(() => {
    let live = true;
    setCatalogState({ kind: 'loading' });
    // No provider, URL, or secret is submitted. The server reads the saved connection.
    void fetchProviderModels(projectId).then((result) => {
      if (!live) return;
      if (result.kind !== 'ok') {
        setCatalogState({ kind: 'failed', message: requestErrorMessage(result) });
        return;
      }
      const warning = result.catalog.status === 'failed'
        ? result.catalog.message || '服务商暂时没有返回模型清单，以下为服务端已知模型。'
        : '';
      setCatalogState({ kind: 'ready', catalog: result.catalog, warning });
    }).catch(() => {
      if (live) setCatalogState({ kind: 'failed', message: '模型清单读取失败，请稍后重试。' });
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  useEffect(() => {
    const previouslyFocused = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
    dialogRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busyRef.current) {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== 'Tab') return;
      const dialog = dialogRef.current;
      if (!dialog) return;
      const focusable = [...dialog.querySelectorAll<HTMLElement>(
        'button:not([disabled]), select:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
      )];
      if (!focusable.length) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      previouslyFocused?.focus();
    };
  }, [onClose]);

  const catalog = catalogState.kind === 'ready' ? catalogState.catalog : null;
  const models = useMemo(() => {
    const available = catalog?.models ?? [];
    return [...new Set([settings.model, ...available].filter((model) => model.trim() !== ''))];
  }, [catalog?.models, settings.model]);
  const selectedOptions: ReasoningOption[] = (() => {
    const listedOptions = catalog?.reasoningEffortOptionsByModel?.[selectedModel];
    if (listedOptions?.length) return listedOptions;
    return selectedModel === settings.model ? settings.reasoningEffortOptions : [];
  })();
  const binaryThinkingMode = selectedOptions.some((option) => option.value === 'enabled');
  const effectiveSelectedEffort = defaultEffort(selectedOptions, selectedEffort);
  const currentEffort = settings.reasoningEffort || settings.effectiveReasoningEffort || 'none';
  const hasChanges = selectedModel !== settings.model
    || (selectedOptions.length > 0 && selectedEffort !== currentEffort);

  function selectModel(model: string) {
    const listedOptions = catalog?.reasoningEffortOptionsByModel?.[model];
    const options = listedOptions?.length
      ? listedOptions
      : model === settings.model ? settings.reasoningEffortOptions : [];
    const preferred = model === settings.model ? currentEffort : 'none';
    setSelectedModel(model);
    setSelectedEffort(defaultEffort(options, preferred));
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
    if (outcome.ok) onClose();
    else setApplyError(outcome.message);
  }

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-canvas/80 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="model-picker-title"
        aria-describedby="model-picker-description"
        className="flex max-h-[88vh] w-[min(54rem,100%)] flex-col overflow-hidden rounded-window border border-line bg-surface shadow-overlay outline-none focus-visible:ring-2 focus-visible:ring-accent"
        data-testid="model-picker-dialog"
      >
        <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2 id="model-picker-title" className="text-title font-semibold text-ink">选择模型</h2>
            <p id="model-picker-description" className="mt-1 text-ui text-ink-3">
              {settings.provider} 支持的模型。选择后可以查看该模型的思考设置。
            </p>
          </div>
          <Button size="xs" variant="quiet" aria-label="关闭模型选择" disabled={busy} onClick={onClose}>
            关闭
          </Button>
        </header>

        <div className="grid min-h-0 gap-3 overflow-y-auto p-4 md:grid-cols-[minmax(0,1.15fr)_minmax(16rem,0.85fr)]">
          <section aria-label="服务商模型" className="min-h-0">
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-ui font-medium text-ink-2">模型</h3>
              {catalogState.kind === 'loading' ? <span role="status" className="text-meta text-ink-3">正在读取…</span> : null}
            </div>
            {catalogState.kind === 'failed' ? (
              <p role="alert" className="mb-2 rounded-control bg-inset px-3 py-2 text-ui text-red">
                {catalogState.message}
              </p>
            ) : null}
            {catalogState.kind === 'ready' && catalogState.warning ? (
              <p role="status" className="mb-2 rounded-control bg-inset px-3 py-2 text-ui text-orange">
                {catalogState.warning}
              </p>
            ) : null}
            <ul className="max-h-[48vh] space-y-1 overflow-y-auto rounded-control border border-line p-1">
              {models.map((model) => {
                const isCurrent = model === settings.model;
                const isSelected = model === selectedModel;
                return (
                  <li key={model}>
                    <button
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => selectModel(model)}
                      className={`flex min-h-10 w-full items-center justify-between gap-3 rounded-control px-3 py-2 text-left text-ui transition-colors ${isSelected ? 'bg-hover text-ink' : 'text-ink-2 hover:bg-hover'}`}
                    >
                      <span className="min-w-0 break-all">{model}</span>
                      {isCurrent ? <span className="shrink-0 text-meta text-ink-3">当前</span> : null}
                    </button>
                  </li>
                );
              })}
              {catalogState.kind === 'ready' && models.length === 0 ? (
                <li className="px-3 py-4 text-ui text-ink-3">服务商没有返回模型清单。</li>
              ) : null}
            </ul>
          </section>

          <section aria-label="所选模型设置" className="rounded-control border border-line bg-inset p-3">
            <p className="text-meta text-ink-3">所选模型</p>
            <h3 className="mt-1 break-all text-ui font-medium text-ink">{selectedModel || '尚未选择'}</h3>
            <div className="mt-4 border-t border-line pt-3">
              <label htmlFor="model-picker-reasoning" className="text-ui font-medium text-ink-2">
                {binaryThinkingMode ? '思考模式' : '推理强度'}
              </label>
              {selectedOptions.length > 1 ? (
                <select
                  id="model-picker-reasoning"
                  value={effectiveSelectedEffort}
                  onChange={(event) => {
                    setSelectedEffort(event.target.value);
                    setApplyError('');
                  }}
                  className="mt-2 h-9 w-full rounded-control bg-field px-3 text-ui text-ink"
                >
                  {selectedOptions.map((option) => (
                    <option key={option.value} value={option.value}>{option.label || option.value}</option>
                  ))}
                </select>
              ) : selectedOptions.length === 1 ? (
                <p className="mt-2 rounded-control bg-field px-3 py-2 text-ui text-ink">
                  {selectedOptions[0].label || selectedOptions[0].value}
                </p>
              ) : (
                <p className="mt-2 text-ui text-ink-3">服务端没有提供该模型的思考选项。</p>
              )}
            </div>
            <p className="mt-4 text-meta leading-relaxed text-ink-3">
              模型设置对所有项目生效。查询模型清单不会生成文本。
            </p>
          </section>
        </div>

        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3">
          <p
            role={applyError ? 'alert' : 'status'}
            aria-live="polite"
            className={`min-w-0 text-ui ${applyError ? 'text-red' : 'text-ink-3'}`}
          >
            {applyError}
          </p>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <Button size="sm" variant="quiet" disabled={busy} onClick={onClose}>取消</Button>
            <Button size="sm" variant="accent" disabled={!hasChanges || busy} onClick={() => void applySelection()}>
              {busy ? '保存中…' : '应用模型'}
            </Button>
          </div>
        </footer>
      </div>
    </div>
  );
}
