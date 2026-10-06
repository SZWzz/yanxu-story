import { type Ref, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { fetchProviderModels, fetchProviderOptions, type ProviderOption } from '../../services/retrieval';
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
  const [providerCatalog, setProviderCatalog] = useState<{
    kind: 'loading' | 'ready' | 'failed'; providers: ProviderOption[]; message: string;
  }>({ kind: 'loading', providers: [], message: '' });
  /** Provider 与 Model 的下拉选项分别来自服务端的 provider/model 清单接口。 */
  const [catalog, setCatalog] = useState<{
    kind: 'loading' | 'ready' | 'failed';
    models: string[];
    message: string;
    reasoningEffortOptionsByModel: Record<string, ReasoningEffortOption[]>;
  }>({
    kind: 'loading', models: [], message: '', reasoningEffortOptionsByModel: {},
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
    setDraft((current) => {
      const provider = current.provider || settings.provider;
      const reasoningEffort = current.reasoningEffort || settings.reasoningEffort;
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
    setCatalog({ kind: 'loading', models: [], message: '', reasoningEffortOptionsByModel: {} });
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
            models: result.catalog.models,
            message: result.catalog.status === 'failed'
              ? result.catalog.message ?? result.catalog.code ?? '模型清单没列出来'
              : '',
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
          setCatalog({ kind: 'failed', models: [], message: result.message, reasoningEffortOptionsByModel: {} });
        } else if (result.kind === 'unauthorized') {
          setCatalog({ kind: 'failed', models: [], message: '需要登录。', reasoningEffortOptionsByModel: {} });
        } else {
          setCatalog({ kind: 'failed', models: [], message: result.detail, reasoningEffortOptionsByModel: {} });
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

  const submit = async () => {
    const patch: Parameters<typeof save>[0] = {};
    if (draft.provider && draft.provider !== settings?.provider) patch.provider = draft.provider;
    if (draft.baseUrl && draft.baseUrl !== settings?.baseUrl) patch.baseUrl = draft.baseUrl;
    if (draft.model && draft.model !== settings?.model) patch.model = draft.model;
    if (draft.reasoningEffort && draft.reasoningEffort !== settings?.reasoningEffort) {
      patch.reasoningEffort = draft.reasoningEffort;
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
      className="flex h-full min-h-0 flex-col gap-3 overflow-auto rounded-control border border-line bg-surface p-4 text-ui"
      data-testid="settings-panel"
    >
      <header className="flex items-center gap-2">
        <h1 className="text-title font-semibold">模型设置</h1>
        <span className="text-ui text-ink-3">
          {settings ? `${settings.provider} · ${settings.status}` : loading ? '读取中' : '未读取'}
        </span>
        <Button className="ml-auto" size="sm" variant="ghost" onClick={onClose}>
          关闭
        </Button>
      </header>

      {detail ? (
        <p role="alert" className="text-orange">
          读不到设置：{detail}
        </p>
      ) : null}
      {notice ? (
        <p role="status" data-testid="settings-notice" className="text-ink-2">
          {notice}
        </p>
      ) : null}

      <div className="grid gap-2 sm:grid-cols-2">
        <label className="flex flex-col gap-1">
          Provider
          <select
            aria-label="provider"
            className="rounded-chip border border-line bg-inset px-2 py-1"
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
        <label className="flex flex-col gap-1">
          Model
          {catalog.kind === 'ready' && catalog.models.length > 0 ? (
            <select
              aria-label="model"
              className="rounded-chip border border-line bg-inset px-2 py-1"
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
              className="rounded-chip border border-line bg-inset px-2 py-1"
              value={draft.model}
              onChange={(event) => setDraft((current) => ({
                ...current,
                model: event.target.value,
                reasoningEffort: compatibleReasoningEffort(
                  current.reasoningEffort,
                  reasoningEffortOptionsForModel(
                    current.provider,
                    event.target.value,
                    catalog.reasoningEffortOptionsByModel,
                    settings?.reasoningEffortOptions,
                  ),
                ),
              }))}
            />
          )}
          {catalog.kind === 'loading' ? <span className="text-meta text-ink-3">正在列模型…</span> : null}
          {catalog.kind === 'failed' || catalog.message !== '' ? (
            <span role="status" data-testid="model-catalog-note" className="text-meta text-ink-3">
              模型清单：{catalog.kind === 'failed' ? '没列出来' : '按服务端给的算'}（{catalog.message}）
            </span>
          ) : null}
        </label>
        <label className="flex flex-col gap-1 sm:col-span-2">
          Base URL
          <input
            aria-label="base url"
            className="rounded-chip border border-line bg-inset px-2 py-1"
            value={draft.baseUrl}
            placeholder="切换 Provider 后留空会使用服务端默认地址"
            onChange={(event) => setDraft((current) => ({ ...current, baseUrl: event.target.value }))}
          />
        </label>
        <label className="flex flex-col gap-1 sm:col-span-2">
          API Key（{settings?.hasApiKey ? '已配置' : '未配置'}；写入后不再回显）
          {/* 名字只有一个来源：可见的那句「API Key（…）」；再给一个 aria-label 会让两边说法不一致。 */}
          <input
            type="password"
            autoComplete="off"
            className="rounded-chip border border-line bg-inset px-2 py-1"
            value={draft.apiKey}
            onChange={(event) => setDraft((current) => ({ ...current, apiKey: event.target.value }))}
          />
        </label>
        <label className="flex flex-col gap-1">
          推理强度
          <select
            aria-label="reasoning effort"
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

      <div className="flex items-center gap-2 border-t border-line pt-2 text-ui" data-testid="theme-row">
        <span>主题</span>
        <SegmentedControl
          ariaLabel="主题"
          options={['浅色', '深色', '跟随系统']}
          value={theme === 'dark' ? '深色' : theme === 'system' ? '跟随系统' : '浅色'}
          onChange={(label) => setTheme(label === '深色' ? 'dark' : label === '跟随系统' ? 'system' : 'light')}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2">
        <Button size="sm" onClick={() => void submit()} disabled={saving}>
          保存
        </Button>
        {settings?.hasApiKey ? (
          <Button size="sm" variant="secondary" onClick={() => void save({ clearApiKey: true })} disabled={saving}>
            清除已存的密钥
          </Button>
        ) : null}
        <Button
          size="sm"
          variant="secondary"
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
        <span data-testid="connection-verdict" role="status" className="text-ink-2">
          {test.kind === 'unreachable'
            ? `${TEST_LABEL.unreachable}：${test.code}`
            : test.kind === 'connected'
              ? `${TEST_LABEL.connected}：${test.provider}/${test.model}`
              : TEST_LABEL[test.kind]}
        </span>
      </div>
    </section>
  );
}
