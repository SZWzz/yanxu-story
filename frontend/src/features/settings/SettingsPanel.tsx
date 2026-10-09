import { type Ref, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { fetchProviderModels, fetchProviderOptions, type ModelMetadata, type ProviderOption } from '../../services/retrieval';
import { TEST_LABEL, useSettingsStore } from '../../state/settings';
import { useThemeStore } from '../../state/theme';

type ReasoningEffortOption = { value: string; label?: string };

const COMMAND_CODE_REASONING_EFFORT_OPTIONS: ReasoningEffortOption[] = [
  { value: 'none' },
  { value: 'low' },
  { value: 'medium' },
  { value: 'high' },
  { value: 'xhigh' },
  { value: 'max' },
];

function defaultReasoningEffort(options: ReasoningEffortOption[] | undefined): string {
  return options?.find((option) => option.value === 'none')?.value ?? options?.[0]?.value ?? 'none';
}

function compatibleReasoningEffort(value: string, options: ReasoningEffortOption[]): string {
  return options.some((option) => option.value === value) ? value : defaultReasoningEffort(options);
}

function contextWindowSourceLabel(source: string): string {
  if (source === 'provider') return '服务商默认';
  if (source === 'zhipu-docs') return '智谱官方文档';
  if (source === 'models.dev') return '模型目录默认';
  if (source === 'mixed') return '多个来源';
  if (source === 'manual') return '手动覆盖';
  return '当前配置值';
}

function reasoningEffortOptionsForModel(
  provider: string,
  model: string,
  byModel: Record<string, ReasoningEffortOption[]>,
  savedOptions: ReasoningEffortOption[] | undefined,
): ReasoningEffortOption[] {
  const modelOptions = byModel[model];
  if (modelOptions?.length) return modelOptions;
  if (provider === 'command-code') return COMMAND_CODE_REASONING_EFFORT_OPTIONS;
  return savedOptions?.length ? savedOptions : [{ value: 'none', label: 'none' }];
}

/**
 * Provider settings and the connection test (T18 第 3 步).
 *
 * The api key field is deliberately write-only: the loaded state carries `hasApiKey` and
 * the field is always empty, so a secret cannot sit in the DOM or come back on a re-render.
 * Clearing it is its own explicit action. The test line shows the server's own verdict —
 * including "this was a simulated reply", which is not the same sentence as 连接成功.
 */

export function SettingsPanel({
  projectId,
  onClose,
  ref,
}: {
  projectId: string;
  onClose: () => void;
  /** 弹层要把焦点送进对话框本体，所以容器由外面递进来（React 19：ref 就是一个 prop）。 */
  ref?: Ref<HTMLElement>;
}) {
  const settings = useSettingsStore((state) => state.settings);
  const loading = useSettingsStore((state) => state.loading);
  const saving = useSettingsStore((state) => state.saving);
  const detail = useSettingsStore((state) => state.detail);
  const notice = useSettingsStore((state) => state.notice);
  const test = useSettingsStore((state) => state.test);
  const load = useSettingsStore((state) => state.load);
  const save = useSettingsStore((state) => state.save);
  const runTest = useSettingsStore((state) => state.runTest);
  const forgetProject = useSettingsStore((state) => state.forgetProject);

  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const [draft, setDraft] = useState({ provider: '', baseUrl: '', model: '', apiKey: '', reasoningEffort: '' });
  const [contextWindowOverride, setContextWindowOverride] = useState('');
  const [providerCatalog, setProviderCatalog] = useState<{
    kind: 'loading' | 'ready' | 'failed'; providers: ProviderOption[]; message: string;
  }>({ kind: 'loading', providers: [], message: '' });
  /** Provider 与 Model 的下拉选项分别来自服务端的 provider/model 清单接口。 */
  const [catalog, setCatalog] = useState<{
    kind: 'loading' | 'ready' | 'failed';
    provider: string;
    models: string[];
    message: string;
    modelMetadata: Record<string, ModelMetadata>;
    reasoningEffortOptionsByModel: Record<string, ReasoningEffortOption[]>;
  }>({
    kind: 'loading', provider: '', models: [], message: '', modelMetadata: {}, reasoningEffortOptionsByModel: {},
  });

  useEffect(() => {
    void load(projectId);
    return () => forgetProject(projectId);
  }, [projectId, load, forgetProject]);

  useEffect(() => {
    let live = true;
    setProviderCatalog({ kind: 'loading', providers: [], message: '' });
    void fetchProviderOptions(projectId).then((result) => {
      if (!live) return;
      if (result.kind === 'ok') {
        setProviderCatalog({ kind: 'ready', providers: result.providers, message: '' });
      } else if (result.kind === 'unauthorized') {
        setProviderCatalog({ kind: 'failed', providers: [], message: '需要登录。' });
      } else {
        setProviderCatalog({ kind: 'failed', providers: [], message: result.detail });
      }
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  useEffect(() => {
    if (!settings) return;
    setContextWindowOverride(
      settings.contextWindowSource === 'manual' && settings.contextWindow !== null
        ? String(settings.contextWindow)
        : '',
    );
    setDraft((current) => {
      const provider = current.provider || settings.provider;
      const usesBinaryThinkingMode = settings.reasoningEffortOptions.some(
        (option) => option.value === 'enabled',
      );
      const reasoningEffort = current.reasoningEffort || (
        usesBinaryThinkingMode ? settings.effectiveReasoningEffort : settings.reasoningEffort
      );
      return {
        provider,
        baseUrl: current.baseUrl || settings.baseUrl,
        model: current.model || settings.model,
        apiKey: '',
        reasoningEffort: provider === 'command-code'
          ? compatibleReasoningEffort(reasoningEffort, COMMAND_CODE_REASONING_EFFORT_OPTIONS)
          : reasoningEffort,
      };
    });
  }, [settings]);

  // 换 provider 之后模型清单就不再是上一家的了；列不出来时保留手填那一格，并把服务端的话说出来。
  useEffect(() => {
    if (!draft.provider) return;
    let live = true;
    setCatalog({
      kind: 'loading',
      provider: draft.provider,
      models: [],
      message: '',
      modelMetadata: {},
      reasoningEffortOptionsByModel: {},
    });
    const timeout = window.setTimeout(() => {
      void fetchProviderModels(projectId, {
        provider: draft.provider,
        ...(draft.baseUrl ? { baseUrl: draft.baseUrl } : {}),
        ...(draft.model ? { model: draft.model } : {}),
        ...(draft.apiKey ? { apiKey: draft.apiKey } : {}),
      }).then((result) => {
        if (!live) return;
        if (result.kind === 'ok') {
          const reasoningEffortOptionsByModel = result.catalog.reasoningEffortOptionsByModel ?? {};
          setCatalog({
            kind: 'ready',
            provider: result.catalog.provider,
            models: result.catalog.models,
            message: result.catalog.status === 'failed'
              ? result.catalog.message ?? result.catalog.code ?? '模型清单没列出来'
              : '',
            modelMetadata: result.catalog.modelMetadata ?? {},
            reasoningEffortOptionsByModel,
          });
          setDraft((current) => {
            const currentModelIsListed = result.catalog.models.includes(current.model);
            const model = current.model && (currentModelIsListed || current.provider !== 'command-code')
              ? current.model
              : result.catalog.models[0] ?? current.model;
            const effortOptions = reasoningEffortOptionsByModel[model]?.length
              ? reasoningEffortOptionsByModel[model]
              : current.provider === 'command-code'
                ? COMMAND_CODE_REASONING_EFFORT_OPTIONS
                : undefined;
            const reasoningEffort = effortOptions
              ? compatibleReasoningEffort(current.reasoningEffort, effortOptions)
              : current.reasoningEffort;
            if (model === current.model && reasoningEffort === current.reasoningEffort) return current;
            return { ...current, model, reasoningEffort };
          });
          return;
        }
        if (result.kind === 'refused') {
          setCatalog({
            kind: 'failed',
            provider: draft.provider,
            models: [],
            message: result.message,
            modelMetadata: {},
            reasoningEffortOptionsByModel: {},
          });
        } else if (result.kind === 'unauthorized') {
          setCatalog({
            kind: 'failed',
            provider: draft.provider,
            models: [],
            message: '需要登录。',
            modelMetadata: {},
            reasoningEffortOptionsByModel: {},
          });
        } else {
          setCatalog({
            kind: 'failed',
            provider: draft.provider,
            models: [],
            message: result.detail,
            modelMetadata: {},
            reasoningEffortOptionsByModel: {},
          });
        }
      });
    }, draft.apiKey ? 350 : 0);
    return () => {
      live = false;
      window.clearTimeout(timeout);
    };
  }, [projectId, draft.provider, draft.baseUrl, draft.apiKey]);

  const providerOptions = draft.provider && !providerCatalog.providers.some((option) => option.id === draft.provider)
    ? [{ id: draft.provider, label: `${draft.provider}（当前）`, baseUrl: '', model: '' }, ...providerCatalog.providers]
    : providerCatalog.providers;
  const reasoningEffortOptions = reasoningEffortOptionsForModel(
    draft.provider,
    draft.model,
    catalog.reasoningEffortOptionsByModel,
    settings?.reasoningEffortOptions,
  );
  const isBinaryThinkingMode = reasoningEffortOptions.some((option) => option.value === 'enabled');
  const reasoningControlLabel = isBinaryThinkingMode ? '思考模式' : '推理强度';
  const selectedModelMetadata = catalog.provider === draft.provider
    ? catalog.modelMetadata?.[draft.model]
    : undefined;
  const isSavedModel = draft.provider === settings?.provider && draft.model === settings?.model;
  const providerContextWindow = selectedModelMetadata?.contextWindow
    ?? (isSavedModel && settings?.contextWindowSource !== 'manual' ? settings?.contextWindow ?? null : null);
  const contextWindowSource = selectedModelMetadata?.contextWindowSource
    || (isSavedModel ? settings?.contextWindowSource ?? '' : '');
  const parsedContextWindowOverride = Number(contextWindowOverride);
  const hasProviderContextWindow = providerContextWindow !== null;
  const hasValidContextWindowOverride = contextWindowOverride.trim() !== ''
    && Number.isSafeInteger(parsedContextWindowOverride)
    && parsedContextWindowOverride > 0;
  const invalidContextWindowOverride = contextWindowOverride.trim() !== '' && !hasValidContextWindowOverride;
  const contextWindowSummary = hasValidContextWindowOverride
    ? contextWindowSourceLabel('manual')
    : hasProviderContextWindow
      ? contextWindowSourceLabel(contextWindowSource)
      : '服务商尚未提供此模型的上下文长度';
  const contextWindowInputValue = contextWindowOverride !== ''
    ? contextWindowOverride
    : hasProviderContextWindow
      ? String(providerContextWindow)
      : '';

  const submit = async () => {
    const patch: Parameters<typeof save>[0] = {};
    if (draft.provider && draft.provider !== settings?.provider) patch.provider = draft.provider;
    if (draft.baseUrl && draft.baseUrl !== settings?.baseUrl) patch.baseUrl = draft.baseUrl;
    if (draft.model && draft.model !== settings?.model) patch.model = draft.model;
    if (draft.reasoningEffort && draft.reasoningEffort !== settings?.reasoningEffort) {
      patch.reasoningEffort = draft.reasoningEffort;
    }
    if (hasValidContextWindowOverride) {
      if (
        !isSavedModel
        || settings?.contextWindowSource !== 'manual'
        || parsedContextWindowOverride !== settings.contextWindow
      ) {
        patch.contextWindow = parsedContextWindowOverride;
      }
    } else if (
      contextWindowOverride.trim() === ''
      && isSavedModel
      && settings?.contextWindowSource === 'manual'
    ) {
      patch.contextWindow = null;
    }
    if (draft.apiKey) patch.apiKey = draft.apiKey.trim();
    if (Object.keys(patch).length === 0) return;
    const outcome = await save(patch);
    if (outcome === 'ok') setDraft((current) => ({ ...current, apiKey: '' }));
  };

  return (
    <section
      aria-label="模型与连接设置"
      ref={ref}
      className="flex w-full flex-col text-ui"
      data-testid="settings-panel"
    >
      <header className="flex h-8 items-center gap-2">
        <h1 className="text-title font-semibold">模型设置</h1>
        <span className="inline-flex h-[22px] items-center rounded-chip bg-field px-2 font-mono text-meta text-ink-2">
          {settings ? `${settings.provider} · ${settings.status}` : loading ? '读取中' : '未读取'}
        </span>
        <Button className="ml-auto h-7 rounded-chip! bg-field px-3 text-ui text-ink-2 shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={onClose}>
          关闭
        </Button>
      </header>

      {detail ? (
        <p role="alert" className="mt-3 rounded-control bg-orange-tint px-3 py-2 text-ui text-orange">
          读不到设置：{detail}
        </p>
      ) : null}
      {notice ? (
        <p role="status" data-testid="settings-notice" className="mt-3 text-ui text-ink-2">
          {notice}
        </p>
      ) : null}

      <div className="mt-5 grid gap-x-4 gap-y-4 sm:grid-cols-2">
        <label className="flex min-w-0 flex-col gap-2 text-meta text-ink-3">
          <span>Provider</span>
          <select
            aria-label="provider"
            className="h-9 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:bg-inset disabled:text-ink-3"
            value={draft.provider}
            disabled={providerCatalog.kind !== 'ready' || saving}
            onChange={(event) => {
              const provider = event.target.value;
              const selected = providerCatalog.providers.find((option) => option.id === provider);
              setDraft((current) => ({
                ...current,
                provider,
                baseUrl: selected?.baseUrl ?? '',
                model: selected?.model ?? '',
                apiKey: '',
                reasoningEffort: provider === 'command-code'
                  ? compatibleReasoningEffort(current.reasoningEffort, COMMAND_CODE_REASONING_EFFORT_OPTIONS)
                  : current.reasoningEffort,
              }));
              setContextWindowOverride('');
            }}
          >
            {!draft.provider ? <option value="">{providerCatalog.kind === 'loading' ? '正在读取…' : '选择 Provider'}</option> : null}
            {providerOptions.map((option) => (
              <option key={option.id} value={option.id}>{option.label}</option>
            ))}
          </select>
          {providerCatalog.kind === 'loading' ? <span className="text-meta text-ink-3">正在列 Provider…</span> : null}
          {providerCatalog.kind === 'failed' ? (
            <span role="status" data-testid="provider-catalog-note" className="text-meta text-ink-3">
              Provider 清单：没列出来（{providerCatalog.message}）
            </span>
          ) : null}
        </label>
        <label className="flex min-w-0 flex-col gap-2 text-meta text-ink-3">
          <span>Model</span>
          {catalog.kind === 'ready' && catalog.models.length > 0 ? (
            <select
              aria-label="model"
              className="h-9 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              value={draft.model}
              onChange={(event) => {
                const model = event.target.value;
                setDraft((current) => ({
                  ...current,
                  model,
                  reasoningEffort: compatibleReasoningEffort(
                    current.reasoningEffort,
                    reasoningEffortOptionsForModel(
                      current.provider,
                      model,
                      catalog.reasoningEffortOptionsByModel,
                      settings?.reasoningEffortOptions,
                    ),
                  ),
                }));
                setContextWindowOverride(
                  model === settings?.model
                    && draft.provider === settings?.provider
                    && settings.contextWindowSource === 'manual'
                    && settings.contextWindow !== null
                    ? String(settings.contextWindow)
                    : '',
                );
              }}
            >
              {catalog.models.includes(draft.model) ? null : (
                <option value={draft.model}>{draft.model || '（当前未设置）'}</option>
              )}
              {catalog.models.map((option) => (
                <option key={option} value={option}>{option}</option>
              ))}
            </select>
          ) : (
            <input
              aria-label="model"
              className="h-9 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              value={draft.model}
              onChange={(event) => {
                const model = event.target.value;
                setDraft((current) => ({
                  ...current,
                  model,
                  reasoningEffort: compatibleReasoningEffort(
                    current.reasoningEffort,
                    reasoningEffortOptionsForModel(
                      current.provider,
                      model,
                      catalog.reasoningEffortOptionsByModel,
                      settings?.reasoningEffortOptions,
                    ),
                  ),
                }));
                setContextWindowOverride(
                  model === settings?.model
                    && draft.provider === settings?.provider
                    && settings.contextWindowSource === 'manual'
                    && settings.contextWindow !== null
                    ? String(settings.contextWindow)
                    : '',
                );
              }}
            />
          )}
          {catalog.kind === 'loading' ? <span className="text-meta text-ink-3">正在列模型…</span> : null}
          {catalog.kind === 'failed' || catalog.message !== '' ? (
            <span role="status" data-testid="model-catalog-note" className="text-meta text-ink-3">
              模型清单：{catalog.kind === 'failed' ? '没列出来' : '按服务端给的算'}（{catalog.message}）
            </span>
          ) : null}
        </label>
        <div className="flex min-w-0 flex-col gap-2 text-meta text-ink-3 sm:col-span-2">
          <label htmlFor="context-window-override">上下文长度</label>
          <span className="text-ui text-ink" data-testid="context-window-summary">{contextWindowSummary}</span>
          <div className="flex flex-wrap items-center gap-2">
            <input
              id="context-window-override"
              aria-label="context window override"
              type="number"
              min="1"
              step="1"
              inputMode="numeric"
              className="h-9 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent sm:max-w-sm"
              value={contextWindowInputValue}
              placeholder={hasProviderContextWindow ? undefined : '服务商未提供默认值'}
              aria-invalid={invalidContextWindowOverride}
              onChange={(event) => setContextWindowOverride(event.target.value)}
            />
            {contextWindowOverride !== '' ? (
              <Button
                className="h-8 rounded-control! bg-field px-3 shadow-none hover:bg-hover"
                size="sm"
                variant="quiet"
                onClick={() => setContextWindowOverride('')}
                disabled={saving}
              >
                恢复服务商默认
              </Button>
            ) : null}
          </div>
          <span className={invalidContextWindowOverride ? 'text-meta text-orange' : 'text-meta text-ink-3'}>
            {invalidContextWindowOverride
              ? '请输入正整数令牌数。'
              : hasProviderContextWindow
                ? '已填入当前模型的默认值；修改后保存为手动覆盖。'
                : '服务商未提供默认值，可手动填写覆盖。'}
          </span>
        </div>
        <label className="flex min-w-0 flex-col gap-2 text-meta text-ink-3 sm:col-span-2">
          <span>Base URL</span>
          <input
            aria-label="base url"
            className="h-9 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={draft.baseUrl}
            placeholder="切换 Provider 后留空会使用服务端默认地址"
            onChange={(event) => setDraft((current) => ({ ...current, baseUrl: event.target.value }))}
          />
        </label>
        <label className="flex min-w-0 flex-col gap-2 text-meta text-ink-3 sm:col-span-2">
          <span>API Key（{settings?.hasApiKey ? '已配置' : '未配置'}；写入后不再回显）</span>
          {/* 名字只有一个来源：可见的那句「API Key（…）」；再给一个 aria-label 会让两边说法不一致。 */}
          <input
            type="password"
            autoComplete="off"
            className="h-9 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={draft.apiKey}
            placeholder={settings?.hasApiKey ? '已配置；输入新密钥以替换' : '未配置'}
            onChange={(event) => setDraft((current) => ({ ...current, apiKey: event.target.value }))}
          />
        </label>
        <label className="flex min-w-0 flex-col gap-2 text-meta text-ink-3">
          <span>{reasoningControlLabel}</span>
          <select
            aria-label={isBinaryThinkingMode ? 'thinking mode' : 'reasoning effort'}
            className="h-9 w-full min-w-0 rounded-control bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            value={draft.reasoningEffort}
            onChange={(event) => setDraft((current) => ({ ...current, reasoningEffort: event.target.value }))}
          >
            {reasoningEffortOptions.map(
              (option) => (
                <option key={option.value} value={option.value}>
                  {option.label ?? option.value}
                </option>
              ),
            )}
          </select>
        </label>
      </div>

      <div className="mt-5 flex flex-col items-start gap-2 border-t border-line-soft pt-5" data-testid="theme-row">
        <span className="text-meta text-ink-3">主题</span>
        <SegmentedControl
          ariaLabel="主题"
          options={['浅色', '深色', '跟随系统']}
          value={theme === 'dark' ? '深色' : theme === 'system' ? '跟随系统' : '浅色'}
          onChange={(label) => setTheme(label === '深色' ? 'dark' : label === '跟随系统' ? 'system' : 'light')}
          className="w-[208px] rounded-control! bg-field! [&>button]:rounded-chip [&>button]:px-2 [&>span]:rounded-chip"
        />
      </div>

      <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-line-soft pt-5">
        <Button className="h-8 rounded-control! px-3.5" size="sm" variant="accent" onClick={() => void submit()} disabled={saving || invalidContextWindowOverride}>
          保存
        </Button>
        {settings?.hasApiKey ? (
          <Button className="h-8 rounded-control! bg-field px-3.5 shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={() => void save({ clearApiKey: true })} disabled={saving}>
            清除已存的密钥
          </Button>
        ) : null}
        <Button
          className="h-8 rounded-control! bg-field px-3.5 shadow-none hover:bg-hover"
          size="sm"
          variant="quiet"
          onClick={() => void runTest({
            provider: draft.provider,
            baseUrl: draft.baseUrl,
            model: draft.model,
            apiKey: draft.apiKey,
            reasoningEffort: draft.reasoningEffort,
          })}
          disabled={test.kind === 'testing'}
        >
          测试连接
        </Button>
        <span data-testid="connection-verdict" role="status" className="min-w-0 max-w-full break-words text-ui text-ink-2">
          {test.kind === 'unreachable'
            ? `${TEST_LABEL.unreachable}：${test.message || 'Provider 返回错误'}（${test.code}）`
            : test.kind === 'failed'
              ? `${TEST_LABEL.failed}：${test.detail}`
              : test.kind === 'connected'
                ? `${TEST_LABEL.connected}：${test.provider}/${test.model}`
                : TEST_LABEL[test.kind]}
        </span>
        {draft.provider === 'fake' || draft.provider === 'offline' ? (
          <span data-testid="connection-test-note" className="basis-full text-meta text-ink-3">
            {draft.provider === 'fake'
              ? '模拟模式不会访问服务商或消耗 token。'
              : '离线模式不会发起网络请求。'}
          </span>
        ) : null}
      </div>
    </section>
  );
}
