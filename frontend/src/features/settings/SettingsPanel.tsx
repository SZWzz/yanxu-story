import { reasoningOptionLabel } from '../../lib/reasoningLabels';
import { SettingsDetails } from './SettingsDetails';
import { type Ref, useEffect, useRef, useState } from 'react';
import { Description, Input, Label, ListBox, Select, TextField } from '@heroui/react';

import './settings-heroui.css';
import { PROJECT_FIELD_CLASS, PROJECT_FIELD_LABEL_CLASS } from '../../components/forms/fieldStyles';
import { ProjectComboBox } from '../../components/forms/ProjectComboBox';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { fetchProviderModels, fetchProviderOptions, type ModelMetadata, type ProviderOption } from '../../services/retrieval';
import { TEST_LABEL, useSettingsStore, type ModelSettings } from '../../state/settings';
import { SharedProviderPool } from '../providers/SharedProviderPool';
import { notifySimulationsChanged, type ProviderPoolItem } from '../../services/simulations';

type ReasoningEffortOption = { value: string; label?: string };

type SettingsSelectOption = { id: string; label: string };

const settingsInputClass = `${PROJECT_FIELD_CLASS} h-9 w-full min-w-0 px-3`;
const settingsSelectTriggerClass = `${settingsInputClass} flex items-center justify-between gap-2 text-left`;

function SettingsSelect({
  ariaLabel,
  label,
  value,
  options,
  onChange,
  placeholder,
  disabled = false,
}: {
  ariaLabel: string;
  label: string;
  value: string;
  options: SettingsSelectOption[];
  onChange: (value: string) => void;
  placeholder: string;
  disabled?: boolean;
}) {
  return (
    <Select
      aria-label={ariaLabel}
      className="w-full min-w-0"
      isDisabled={disabled}
      onChange={(next) => {
        if (typeof next === 'string') onChange(next);
      }}
      placeholder={placeholder}
      value={value || null}
      variant="secondary"
    >
      <Label className={PROJECT_FIELD_LABEL_CLASS}>{label}</Label>
      <Select.Trigger className={settingsSelectTriggerClass}>
        <Select.Value className="text-ui leading-5" />
        <Select.Indicator />
      </Select.Trigger>
      <Select.Popover className="rounded-control border border-line bg-surface p-1 shadow-raised">
        <ListBox>
          {options.map((option) => (
            <ListBox.Item
              key={option.id}
              className="project-field-option rounded-chip px-2 py-1.5 text-ui text-ink data-[focused=true]:bg-hover data-[selected=true]:bg-hover-2"
              id={option.id}
              textValue={option.label}
            >
              {option.label}
              <ListBox.ItemIndicator />
            </ListBox.Item>
          ))}
        </ListBox>
      </Select.Popover>
    </Select>
  );
}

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
  embedded = false,
  setupOnly = false,
  onDirtyChange,
  discardToken,
  onOpenAgents,
}: {
  projectId: string;
  onClose: () => void;
  /** 弹层要把焦点送进对话框本体，所以容器由外面递进来（React 19：ref 就是一个 prop）。 */
  ref?: Ref<HTMLElement>;
  embedded?: boolean;
  /** First-use setup reuses the model form without loading unrelated connection tools. */
  setupOnly?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
  onOpenAgents?: () => void;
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

  const [draft, setDraft] = useState({ provider: '', baseUrl: '', model: '', apiKey: '', reasoningEffort: '' });
  const [draftLoaded, setDraftLoaded] = useState(false);
  const previousSettingsRef = useRef<ModelSettings | null>(null);
  const [poolProviders, setPoolProviders] = useState<ProviderPoolItem[]>([]);
  const [poolDirty, setPoolDirty] = useState(false);
  const [fastProvider, setFastProvider] = useState('');
  const [fastModel, setFastModel] = useState('');
  const [fastNotice, setFastNotice] = useState<string | null>(null);
  const previousFastRef = useRef<{ provider: string; model: string } | null>(null);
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
    return () => { if (!setupOnly) forgetProject(projectId); };
  }, [projectId, load, forgetProject, setupOnly]);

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
    const previous = previousSettingsRef.current;
    previousSettingsRef.current = settings;
    setContextWindowOverride(
      settings.contextWindowSource === 'manual' && settings.contextWindow !== null
        ? String(settings.contextWindow)
        : '',
    );
    setDraftLoaded(true);
    setDraft((current) => {
      const provider = !previous || current.provider === previous.provider
        ? settings.provider
        : current.provider;
      const usesBinaryThinkingMode = settings.reasoningEffortOptions.some(
        (option) => option.value === 'enabled',
      );
      const reasoningEffort = !previous || current.reasoningEffort === previous.reasoningEffort
        ? (usesBinaryThinkingMode ? settings.effectiveReasoningEffort : settings.reasoningEffort)
        : current.reasoningEffort;
      return {
        provider,
        baseUrl: !previous || current.baseUrl === previous.baseUrl
          ? settings.baseUrl
          : current.baseUrl,
        model: !previous || current.model === previous.model
          ? settings.model
          : current.model,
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

  const visibleProviders = providerCatalog.providers.filter(
    (option) => option.id !== 'offline' && option.id !== 'fake',
  );
  const providerOptions = draft.provider
    && draft.provider !== 'offline'
    && draft.provider !== 'fake'
    && !visibleProviders.some((option) => option.id === draft.provider)
    ? [{ id: draft.provider, label: `${draft.provider}（当前）`, baseUrl: '', model: '' }, ...visibleProviders]
    : visibleProviders;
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
  const changeModel = (model: string) => {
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
  };

  const draftDirty = Boolean(draft.apiKey) || (draftLoaded && Boolean(
    (draft.provider && draft.provider !== settings?.provider)
    || (draft.baseUrl && draft.baseUrl !== settings?.baseUrl)
    || (draft.model && draft.model !== settings?.model)
    || (draft.reasoningEffort && draft.reasoningEffort !== settings?.reasoningEffort && draft.reasoningEffort !== settings?.effectiveReasoningEffort)
    || (contextWindowOverride.trim() !== '' && (settings?.contextWindowSource !== 'manual' || Number(contextWindowOverride) !== settings.contextWindow))
    || (contextWindowOverride.trim() === '' && settings?.contextWindowSource === 'manual'),
  ));
  useEffect(() => {
    if (!setupOnly) return;
    onDirtyChange?.(draftDirty);
  }, [setupOnly, draftDirty, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined || !settings) return;
    const usesBinaryThinkingMode = settings.reasoningEffortOptions.some(
      (option) => option.value === 'enabled',
    );
    const reasoningEffort = usesBinaryThinkingMode ? settings.effectiveReasoningEffort : settings.reasoningEffort;
    setDraft({
      provider: settings.provider,
      baseUrl: settings.baseUrl,
      model: settings.model,
      apiKey: '',
      reasoningEffort: settings.provider === 'command-code'
        ? compatibleReasoningEffort(reasoningEffort, COMMAND_CODE_REASONING_EFFORT_OPTIONS)
        : reasoningEffort,
    });
    setContextWindowOverride(
      settings.contextWindowSource === 'manual' && settings.contextWindow !== null
        ? String(settings.contextWindow)
        : '',
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);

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
    if (outcome === 'ok') {
      const latest = useSettingsStore.getState().settings;
      setDraft((current) => ({
        ...current,
        ...(latest ? {
          provider: latest.provider,
          baseUrl: latest.baseUrl,
          model: latest.model,
          reasoningEffort: latest.reasoningEffort,
        } : {}),
        apiKey: '',
      }));
      notifySimulationsChanged();
    }
  };

  useEffect(() => {
    if (!settings) return;
    const nextSavedFast = {
      provider: settings.subagentFastProvider ?? '',
      model: settings.subagentFastModel ?? '',
    };
    const prevFast = previousFastRef.current;
    previousFastRef.current = nextSavedFast;
    setFastProvider((current) => (!prevFast || current === prevFast.provider ? nextSavedFast.provider : current));
    setFastModel((current) => (!prevFast || current === prevFast.model ? nextSavedFast.model : current));
  }, [settings]);

  const savedFastProvider = settings?.subagentFastProvider ?? '';
  const savedFastModel = settings?.subagentFastModel ?? '';
  const fastDirty = !setupOnly && Boolean(settings) && (
    fastProvider.trim() !== savedFastProvider
    || fastModel.trim() !== savedFastModel
  );
  useEffect(() => {
    if (setupOnly) return;
    onDirtyChange?.(poolDirty || fastDirty);
  }, [setupOnly, poolDirty, fastDirty, onDirtyChange]);
  useEffect(() => {
    if (setupOnly || discardToken === undefined) return;
    setFastProvider(savedFastProvider);
    setFastModel(savedFastModel);
    setFastNotice(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken, setupOnly]);

  const submitFastSubagent = async () => {
    setFastNotice(null);
    const outcome = await save({
      subagentFastProvider: fastProvider.trim(),
      subagentFastModel: fastModel.trim(),
    });
    if (outcome === 'ok') {
      setFastNotice('已保存快速子代理设置。');
      return;
    }
    setFastNotice(useSettingsStore.getState().notice || '保存快速子代理设置失败。');
  };

  if (!setupOnly) {
    const enabledPoolProviders = poolProviders.filter((item) => !item.disabled);
    const hasCurrentFastProvider = fastProvider !== ''
      && enabledPoolProviders.some((item) => item.id === fastProvider);
    return (
      <section
        aria-label="模型与连接设置"
        ref={ref}
        className="flex w-full flex-col gap-4 text-ui"
        data-testid="settings-panel"
      >
        <SharedProviderPool
          projectId={projectId}
          allowSetGlobalDefault
          onProvidersUpdated={setPoolProviders}
          onDirtyChange={setPoolDirty}
          discardToken={discardToken}
          onOpenAgents={onOpenAgents}
        />
        <div
          className="rounded-card border border-line bg-surface p-4"
          data-testid="fast-subagent-settings"
        >
          <h3 className="text-ui font-semibold text-ink">快速子代理模型（可选）</h3>
          <p className="mt-1 text-meta text-ink-3">
            供快速档位子代理使用；留空则跟随主模型并仅关闭深度推理。
          </p>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">供应商</span>
              <select
                aria-label="快速子代理供应商"
                value={fastProvider}
                onChange={(event) => {
                  setFastProvider(event.target.value);
                  setFastNotice(null);
                }}
                className="h-9 rounded-control border border-line-strong bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <option value="">跟随主模型（仅关闭深度推理）</option>
                {!hasCurrentFastProvider && fastProvider ? (
                  <option value={fastProvider}>{fastProvider}（当前）</option>
                ) : null}
                {enabledPoolProviders.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}（{item.id}）
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">模型名称（可选）</span>
              <input
                aria-label="快速子代理模型名称"
                value={fastModel}
                onChange={(event) => {
                  setFastModel(event.target.value);
                  setFastNotice(null);
                }}
                placeholder="留空则使用所选供应商默认模型"
                className="h-9 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
            </label>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            {fastNotice ? (
              <span role="status" className="text-meta text-ink-2">
                {fastNotice}
              </span>
            ) : (
              <span />
            )}
            <Button
              size="sm"
              variant="secondary"
              disabled={saving || !fastDirty}
              onClick={() => void submitFastSubagent()}
            >
              {saving ? '保存中…' : '保存快速子代理设置'}
            </Button>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section
      aria-label="模型与连接设置"
      ref={ref}
      className="flex w-full flex-col text-ui"
      data-testid="settings-panel"
    >
      <div>
        {!setupOnly ? <header className="flex min-h-8 flex-wrap items-center gap-2">
          <h2 className="text-title font-semibold">模型设置</h2>
          <span className="inline-flex h-[22px] items-center rounded-chip bg-field px-2 text-meta text-ink-2">
            {settings ? settings.provider === 'offline' ? '离线模式'
              : settings.provider === 'fake' ? '模拟模式'
                : settings.status === 'configured_unverified' ? '已配置，尚未验证'
                  : settings.status === 'offline' ? '尚未配置' : '配置状态待核对'
              : loading ? '读取中' : '未读取'}
          </span>
          {!embedded ? <Button className="ml-auto h-7 rounded-chip! bg-field px-3 text-ui text-ink-2 shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={onClose}>
            关闭
          </Button> : null}
        </header> : null}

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
          <div className="flex min-w-0 flex-col gap-2 text-meta text-ink-3">
            <SettingsSelect
              ariaLabel="服务商"
              label="服务商"
              value={providerOptions.some((option) => option.id === draft.provider) ? draft.provider : ''}
              options={providerOptions.map((option) => ({ id: option.id, label: option.label }))}
              placeholder={providerCatalog.kind === 'loading' ? '正在读取…' : '选择服务商'}
              disabled={providerCatalog.kind !== 'ready' || saving}
              onChange={(provider) => {
                const selected = visibleProviders.find((option) => option.id === provider);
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
            />
            {providerCatalog.kind === 'loading' ? <span className="text-meta text-ink-3">正在读取服务商目录…</span> : null}
            {providerCatalog.kind === 'failed' ? (
              <span role="status" data-testid="provider-catalog-note" className="text-meta text-ink-3">
                服务商目录暂不可用（{providerCatalog.message}）
              </span>
            ) : null}
          </div>
          <div className="flex min-w-0 flex-col gap-2 text-meta text-ink-3">
            {catalog.kind === 'ready' && catalog.models.length > 0 ? (
              <ProjectComboBox
                ariaLabel="模型"
                label="模型"
                value={draft.model}
                placeholder="选择或输入模型名"
                description="可输入目录之外的模型名。"
                options={[
                  ...(!draft.model || catalog.models.includes(draft.model)
                    ? []
                    : [{ id: draft.model, label: draft.model }]),
                  ...catalog.models.map((model) => ({ id: model, label: model })),
                ]}
                onChange={changeModel}
              />
            ) : (
              <ProjectTextField
                ariaLabel="模型"
                label="模型"
                value={draft.model}
                onChange={changeModel}
              />
            )}
            {catalog.kind === 'loading' ? <span className="text-meta text-ink-3">正在列模型…</span> : null}
            {catalog.kind === 'failed' || catalog.message !== '' ? (
              <span role="status" data-testid="model-catalog-note" className="text-meta text-ink-3">
                模型清单：{catalog.kind === 'failed' ? '没列出来' : '按服务端给的算'}（{catalog.message}）
              </span>
            ) : null}
          </div>
          {draft.provider === 'local-openai' ? (
            <p className="sm:col-span-2 text-meta text-ink-3" data-testid="local-model-note">
              本地模型通常不需要 API 密钥；默认连接本机 127.0.0.1:11434（Ollama 的 OpenAI 兼容端点），
              也可改成 LM Studio 或 llama.cpp 的地址。该服务需要你先在另一进程启动。
            </p>
          ) : null}
          <ProjectTextField
            className="sm:col-span-2"
            label={`API 密钥（${settings?.hasApiKey ? '已配置' : '未配置'}；写入后不再回显）`}
            type="password"
            autoComplete="off"
            value={draft.apiKey}
            placeholder={settings?.hasApiKey ? '已配置；输入新密钥以替换' : '未配置'}
            onChange={(apiKey) => setDraft((current) => ({ ...current, apiKey }))}
          />
          <SettingsSelect
            ariaLabel={isBinaryThinkingMode ? '思考模式' : '推理强度'}
            label={reasoningControlLabel}
            value={draft.reasoningEffort}
            options={reasoningEffortOptions.map((option) => ({
              id: option.value,
              label: reasoningOptionLabel(option),
            }))}
            placeholder="选择"
            onChange={(reasoningEffort) => setDraft((current) => ({ ...current, reasoningEffort }))}
          />
        </div>

        <SettingsDetails title="高级连接参数" className="mt-4">
          {settings ? <p data-testid="model-config-diagnostics" className="break-words text-meta text-ink-3 sm:col-span-2">连接标识：{settings.provider} · {settings.status}</p> : null}
          <TextField className="flex min-w-0 flex-col gap-1 text-meta text-ink-3 sm:col-span-2">
            <Label className="text-meta text-ink-3">上下文长度</Label>
            <span className="text-ui text-ink" data-testid="context-window-summary">{contextWindowSummary}</span>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                variant="secondary"
                id="context-window-override"
                aria-label="模型上下文窗口"
                type="text"
                inputMode="numeric"
                className={`${settingsInputClass} sm:max-w-sm`}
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
            <Description className={invalidContextWindowOverride ? 'text-meta text-orange' : 'text-meta text-ink-3'}>
              {invalidContextWindowOverride
                ? '请输入正整数令牌数。'
                : hasProviderContextWindow
                  ? '已填入当前模型的默认值；修改后保存为手动覆盖。'
                  : '服务商未提供默认值，可手动填写覆盖。'}
            </Description>
          </TextField>
          <ProjectTextField
            className="sm:col-span-2"
            ariaLabel="服务地址"
            label="服务地址（Base URL）"
            value={draft.baseUrl}
            placeholder="切换服务商后留空会使用服务端默认地址"
            onChange={(baseUrl) => setDraft((current) => ({ ...current, baseUrl }))}
          />
        </SettingsDetails>
        {invalidContextWindowOverride ? <p role="alert" className="mt-2 text-meta text-orange">上下文长度需为正整数。</p> : null}

        <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-line-soft pt-5">
          <Button className="h-8 rounded-control! px-3.5" size="sm" variant="accent" onClick={() => void submit()} disabled={saving || invalidContextWindowOverride}>
            {setupOnly ? '保存 AI 配置' : '保存'}
          </Button>
          {settings?.hasApiKey && !setupOnly ? (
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
              ? `${TEST_LABEL.unreachable}：${test.message || '服务商返回错误'}（${test.code}）`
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

      </div>
    </section>
  );
}
