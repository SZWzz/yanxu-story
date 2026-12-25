import { reasoningOptionLabel } from '../../lib/reasoningLabels';
import { SettingsDetails } from './SettingsDetails';
import { type Ref, useCallback, useEffect, useId, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { Disclosure } from '@heroui/react';
import { ProjectSwitch } from '../../components/forms/ProjectSwitch';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectNumberField } from '../../components/forms/ProjectNumberField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { SettingsPanel } from './SettingsPanel';
import { AboutPanel } from './AboutPanel';
import { PluginsSettingsPanel } from './PluginsSettingsPanel';
import { SkillsSettingsPanel } from './SkillsSettingsPanel';
import { PluginSlotHost, type PluginSlotContribution } from '../plugins/PluginSlotHost';
import { PluginSettingsForm } from './PluginSettingsForm';
import { PluginPageHost } from '../plugins/PluginPageHost';
import { fetchPlugins, type PluginPageSummary } from '../../services/plugins';
import { pluginSection, type WorkspaceSection } from '../../domain/workspace';
import { CapabilityGate } from '../../components/licensing/CapabilityNotice';
import { WorkspacePanel } from './WorkspacePanel';
import {
  fetchAgenticRagModels,
  fetchAgenticRagSettings,
  fetchSemanticRoutingSettings,
  saveAgenticRagSettings,
  saveSemanticRoutingSettings,
  type AgenticRagSettings,
  type ModelMetadata,
  type SemanticRoutingSettings,
} from '../../services/retrieval';
import {
  GroupFrame,
  settleSave,
  useSettingsResource,
  type SettingsGroup,
} from './settingsShared';
import { RetrievalGroup } from './SettingsRetrievalSection';
import { ProviderGroup } from './SettingsProviderSection';
import { AppearanceGroup, ProjectGroup } from './SettingsProjectAndAppearance';
import { DefaultAgentQuickCard } from './DefaultAgentQuickCard';

export type { SettingsGroup };

const GROUPS: { id: SettingsGroup; label: string }[] = [
  { id: 'connection', label: '模型供应商' },
  { id: 'knowledge', label: '知识检索' },
  { id: 'agent', label: '默认智能体与技能' },
  { id: 'project', label: '项目与工作区' },
  { id: 'appearance', label: '外观' },
  { id: 'plugins', label: '插件' },
  { id: 'about', label: '关于' },
];

interface PluginSettingsPage {
  section: WorkspaceSection;
  title: string;
  pluginId: string;
}

/** One entry in the settings sidebar: a built-in group or an enabled plugin page. */
type SettingsEntry = SettingsGroup | WorkspaceSection;

type AgenticModelCatalogState = {
  kind: 'idle' | 'loading' | 'ready' | 'failed';
  provider: string;
  baseUrl: string;
  model: string;
  message: string;
  modelMetadata: Record<string, ModelMetadata>;
};

function modelMetadataSourceLabel(source: string): string {
  if (source === 'provider') return '服务商模型清单';
  if (source === 'zhipu-docs') return '智谱官方文档';
  if (source === 'models.dev') return 'models.dev 模型目录';
  if (source === 'mixed') return '多个来源';
  if (source === 'manual') return '手动覆盖';
  return source || '未报';
}

function AgenticGroup({
  projectId,
  active = true,
  onDirtyChange,
  discardToken,
}: {
  projectId: string;
  active?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
}) {
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<AgenticRagSettings>(
    projectId,
    fetchAgenticRagSettings,
  );
  const [apiKey, setApiKey] = useState('');
  const [contextWindowOverride, setContextWindowOverride] = useState('');
  const [catalogRefresh, setCatalogRefresh] = useState(0);
  const [modelCatalog, setModelCatalog] = useState<AgenticModelCatalogState>({
    kind: 'idle', provider: '', baseUrl: '', model: '', message: '', modelMetadata: {},
  });
  const typedKey = apiKey.trim() !== '';
  useEffect(() => {
    onDirtyChange?.(typedKey);
  }, [typedKey, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined) return;
    setApiKey('');
  }, [discardToken]);
  const readyValue = state.kind === 'ready' ? state.value : null;
  const save = useCallback((patch: Parameters<typeof saveAgenticRagSettings>[1]) => {
    setSaving(true);
    void saveAgenticRagSettings(projectId, patch).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存。');
      if (outcome.kind === 'ok' && patch.apiKey) {
        setApiKey('');
        setCatalogRefresh((current) => current + 1);
      }
    });
  }, [projectId, setNotice, setSaving, setState]);

  useEffect(() => {
    if (!readyValue) return;
    setContextWindowOverride(
      readyValue.contextWindowSource === 'manual' && readyValue.contextWindow !== null
        ? String(readyValue.contextWindow)
        : '',
    );
  }, [readyValue?.contextWindow, readyValue?.contextWindowSource]);

  useEffect(() => {
    if (!active || !readyValue || readyValue.provider === 'offline' || readyValue.provider === 'fake' || !readyValue.baseUrl || !readyValue.model) {
      setModelCatalog({ kind: 'idle', provider: '', baseUrl: '', model: '', message: '', modelMetadata: {} });
      return;
    }
    let live = true;
    const config = { provider: readyValue.provider, baseUrl: readyValue.baseUrl, model: readyValue.model };
    setModelCatalog({ ...config, kind: 'loading', message: '', modelMetadata: {} });
    const timeout = window.setTimeout(() => {
      void fetchAgenticRagModels(projectId, config).then((result) => {
        if (!live) return;
        if (result.kind !== 'ok') {
          const message = result.kind === 'unauthorized'
            ? '需要登录。'
            : result.kind === 'refused'
              ? result.message
              : result.detail;
          setModelCatalog({ ...config, kind: 'failed', message, modelMetadata: {} });
          return;
        }
        const catalog = result.catalog;
        const modelMetadata = catalog.modelMetadata ?? {};
        const detail = modelMetadata[config.model];
        setModelCatalog({
          ...config,
          kind: 'ready',
          message: catalog.status === 'failed'
            ? catalog.message ?? catalog.code ?? '服务商没有列出模型'
            : catalog.message ?? '',
          modelMetadata,
        });
        if (
          detail?.contextWindow
          && readyValue.contextWindowSource !== 'manual'
          && (
            readyValue.contextWindow !== detail.contextWindow
            || readyValue.maxOutputTokens !== detail.maxOutputTokens
            || readyValue.contextWindowSource !== (detail.contextWindowSource || detail.metadataSource || 'provider')
          )
        ) {
          save({
            defaultContextWindow: detail.contextWindow,
            maxOutputTokens: detail.maxOutputTokens,
            contextWindowSource: detail.contextWindowSource || detail.metadataSource || 'provider',
          });
        }
      });
    }, 0);
    return () => {
      live = false;
      window.clearTimeout(timeout);
    };
  }, [catalogRefresh, projectId, save, readyValue?.baseUrl, readyValue?.contextWindow,
    readyValue?.contextWindowSource, readyValue?.maxOutputTokens, readyValue?.model, readyValue?.provider, active]);

  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">读取 Agentic 检索设置中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">读不到：{state.message}</p>;
  const value = state.value;
  const selectedCatalog = modelCatalog.provider === value.provider
    && modelCatalog.baseUrl === value.baseUrl
    && modelCatalog.model === value.model
    ? modelCatalog
    : null;
  const reasoningEffortOptions = value.reasoningEffortOptions;
  const isBinaryThinkingMode = reasoningEffortOptions.some((option) => option.value === 'enabled');
  const reasoningControlLabel = isBinaryThinkingMode ? '思考模式' : '推理强度';
  const modelMetadata = selectedCatalog?.modelMetadata[value.model];
  const automaticContextWindow = modelMetadata?.contextWindow
    ?? (value.contextWindowSource !== 'manual' ? value.contextWindow : null);
  const automaticContextSource = modelMetadata?.contextWindowSource
    || (modelMetadata?.contextWindow ? modelMetadata.metadataSource : '')
    || (value.contextWindowSource !== 'manual' ? value.contextWindowSource : '');
  const parsedContextWindowOverride = Number(contextWindowOverride);
  const hasValidContextWindowOverride = contextWindowOverride.trim() !== ''
    && Number.isSafeInteger(parsedContextWindowOverride)
    && parsedContextWindowOverride > 0;
  const invalidContextWindowOverride = contextWindowOverride.trim() !== '' && !hasValidContextWindowOverride;
  const contextWindowInputValue = contextWindowOverride !== ''
    ? contextWindowOverride
    : automaticContextWindow !== null ? String(automaticContextWindow) : '';
  const restoreAutomaticContextWindow = () => {
    setContextWindowOverride('');
    if (value.contextWindowSource !== 'manual' && contextWindowOverride === '') return;
    const patch: Parameters<typeof saveAgenticRagSettings>[1] = { clearContextWindowOverride: true };
    if (automaticContextWindow !== null) {
      patch.defaultContextWindow = automaticContextWindow;
      patch.maxOutputTokens = modelMetadata?.maxOutputTokens ?? value.maxOutputTokens;
      patch.contextWindowSource = automaticContextSource || 'provider';
    }
    save(patch);
  };
  return (
    <GroupFrame
      title="Agentic 检索"
      notice={notice}
    >
      <ProjectSwitch
        checked={value.enabled}
        onChange={(checked) => save({ enabled: checked })}
        label="启用 Agentic 检索"
        description="关着时这一组完全不参与取稿。"
      />
      <ProjectTextField
        ariaLabel="Agentic 服务商"
        label="服务商"
        defaultValue={value.provider}
        onBlur={(event) => {
          if (event.target.value !== value.provider) save({ provider: event.target.value });
        }}
      />
      <ProjectTextField
        ariaLabel="Agentic 服务地址"
        label="服务地址（Base URL）"
        defaultValue={value.baseUrl}
        description="离线模式可留空。"
        onBlur={(event) => {
          if (event.target.value !== value.baseUrl) save({ baseUrl: event.target.value });
        }}
      />
      <ProjectTextField
        ariaLabel="Agentic 模型"
        label="模型"
        defaultValue={value.model}
        description="使用远程服务时必填。"
        onBlur={(event) => {
          if (event.target.value !== value.model) save({ model: event.target.value });
        }}
      />
      {reasoningEffortOptions.length > 1 ? (
        <ProjectSelect
          label={reasoningControlLabel}
          value={value.reasoningEffort}
          options={reasoningEffortOptions.map((option) => ({
            id: option.value,
            label: reasoningOptionLabel(option),
          }))}
          disabled={saving}
          onChange={(next) => {
            if (next !== null && next !== value.reasoningEffort) save({ reasoningEffort: next });
          }}
        />
      ) : null}
      <ProjectTextField
        ariaLabel="Agentic API 密钥"
        label={`API 密钥（${value.hasApiKey ? '已配置' : '未配置'}；写入后不再回显）`}
        type="password"
        autoComplete="off"
        value={apiKey}
        onChange={setApiKey}
        onBlur={() => {
          if (apiKey) save({ apiKey });
        }}
      />
      <ProjectNumberField
        ariaLabel="agentic timeout"
        label="超时（秒）"
        minValue={1}
        maxValue={120}
        defaultValue={value.timeoutSeconds}
        onBlur={(event) => {
          const next = Number(event.target.value);
          if (next !== value.timeoutSeconds) save({ timeoutSeconds: next });
        }}
      />

      <fieldset className="rounded-control border border-line p-3" data-testid="context-budget">
        <legend className="px-1 text-ui text-ink-2">上下文预算</legend>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="quiet"
            disabled={saving || modelCatalog.kind === 'loading' || value.provider === 'offline' || value.provider === 'fake'}
            onClick={() => setCatalogRefresh((current) => current + 1)}
          >
            {modelCatalog.kind === 'loading' ? '正在读取模型清单…' : '刷新模型清单'}
          </Button>
          <span role="status" className="text-meta text-ink-3">
            {selectedCatalog?.kind === 'failed'
              ? `模型清单：${selectedCatalog.message}`
              : modelMetadata?.contextWindow
                ? `模型信息来源：${modelMetadataSourceLabel(modelMetadata.contextWindowSource || modelMetadata.metadataSource)}`
                : selectedCatalog?.kind === 'ready'
                  ? '服务商清单未提供上下文长度；可手动填写。'
                  : value.provider === 'offline' || value.provider === 'fake'
                    ? '离线模型没有服务商清单。'
                    : modelCatalog.kind === 'loading'
                      ? '正在读取当前模型的能力信息。'
                      : '尚未读取当前模型的能力信息。'}
          </span>
        </div>
        <dl className="grid gap-x-4 gap-y-1 text-ui sm:grid-cols-2">
          <div className="min-w-0 sm:col-span-2">
            <ProjectTextField
              ariaLabel="agentic context window override"
              label="上下文窗口"
              inputMode="numeric"
              value={contextWindowInputValue}
              placeholder={automaticContextWindow !== null ? undefined : '服务商未提供默认值'}
              invalid={invalidContextWindowOverride}
              inputClassName="sm:max-w-sm"
              inputRowClassName="flex-wrap items-center gap-2"
              beforeInput={(
                <span className="block text-ui text-ink" data-testid="agentic-context-window-source">
                  {contextWindowOverride !== '' && hasValidContextWindowOverride
                    ? modelMetadataSourceLabel('manual')
                    : automaticContextWindow !== null
                      ? modelMetadataSourceLabel(automaticContextSource)
                      : '服务商尚未提供此模型的上下文长度'}
                </span>
              )}
              inputTrailing={contextWindowOverride !== '' || value.contextWindowSource === 'manual' ? (
                <Button
                  className="h-8 shrink-0 rounded-control! bg-field px-3 shadow-none hover:bg-hover"
                  size="sm"
                  variant="quiet"
                  disabled={saving}
                  data-action="restore-agentic-context"
                  onClick={restoreAutomaticContextWindow}
                >
                  {automaticContextWindow !== null ? '恢复模型默认' : '清除手动值'}
                </Button>
              ) : null}
              description={invalidContextWindowOverride ? (
                <span className="text-orange">请输入正整数令牌数。</span>
              ) : (
                '优先取服务商清单；修改后保存为手动覆盖。'
              )}
              onChange={setContextWindowOverride}
              onBlur={(event) => {
                if (
                  event.relatedTarget instanceof HTMLElement
                  && event.relatedTarget.dataset.action === 'restore-agentic-context'
                ) return;
                if (contextWindowOverride.trim() === '') {
                  if (value.contextWindowSource === 'manual') restoreAutomaticContextWindow();
                  return;
                }
                if (!hasValidContextWindowOverride) return;
                if (value.contextWindowSource === 'manual' && value.contextWindow === parsedContextWindowOverride) return;
                save({ contextWindow: parsedContextWindowOverride });
              }}
            />
          </div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">最大输出</dt><dd>{value.maxOutputTokens ?? '未报'}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">有效输入</dt><dd>{value.effectiveInputTokens === null ? '未报' : `${value.effectiveInputTokens} tokens`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">有效输出</dt><dd>{value.effectiveOutputTokens === null ? '未报' : `${value.effectiveOutputTokens} tokens`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">有效输入字符</dt><dd>{value.effectiveInputChars === null ? '未报' : `${value.effectiveInputChars} 字`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">来源</dt><dd>{modelMetadataSourceLabel(value.contextWindowSource)}</dd></div>
        </dl>
      </fieldset>
      {saving ? <p role="status" className="text-ui text-ink-3">正在保存…</p> : null}
    </GroupFrame>
  );
}

const SEMANTIC_PROVIDER_DEFAULTS: Record<SemanticRoutingSettings['provider'], { label: string; model: string }> = {
  typesafe: { label: 'TypeSafe', model: 'jev-latest' },
  'command-code': { label: 'CommandCode', model: 'typesafe/jev' },
};

function SemanticRoutingGroup({
  projectId,
  onDirtyChange,
  discardToken,
  onOpenConnection,
}: {
  projectId: string;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
  onOpenConnection: () => void;
}) {
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<SemanticRoutingSettings>(
    projectId,
    fetchSemanticRoutingSettings,
  );
  const [strategy, setStrategy] = useState<SemanticRoutingSettings['strategy']>('rules_first');
  const [provider, setProvider] = useState<SemanticRoutingSettings['provider']>('typesafe');
  const [model, setModel] = useState(SEMANTIC_PROVIDER_DEFAULTS.typesafe.model);
  const [timeoutSeconds, setTimeoutSeconds] = useState('5');
  const [apiKey, setApiKey] = useState('');
  const [clearApiKey, setClearApiKey] = useState(false);

  useEffect(() => {
    if (state.kind !== 'ready') return;
    setStrategy(state.value.strategy);
    setProvider(state.value.provider);
    setModel(state.value.model);
    setTimeoutSeconds(String(state.value.timeoutSeconds));
    setApiKey('');
    setClearApiKey(false);
  }, [state]);

  const value = state.kind === 'ready' ? state.value : null;
  const requiresSemanticModel = strategy === 'rules_first' || strategy === 'decision_first';
  const contextWindowTokens = value?.model === model
    ? value.contextWindowTokens
    : model.toLowerCase().includes('jev') ? 32_768 : null;
  const contextWindowLabel = contextWindowTokens === null
    ? '当前模型上下文规格未知。'
    : `Jev 上下文窗口 ${contextWindowTokens === 32_768 ? '32K（32,768 tokens）' : `${contextWindowTokens.toLocaleString()} tokens`}。`;
  const storedCredential = value?.providerCredentials[provider];
  const providerHasKey = !clearApiKey && (storedCredential?.hasApiKey === true
    || (value?.provider === provider && value?.hasApiKey === true));
  const draftHasApiKey = providerHasKey || apiKey.trim() !== '';
  const effectiveRoutingMode = value?.toolRoutingModeExplicit
    ? value.toolRoutingMode
    : strategy === 'off'
      ? 'off'
      : strategy === value?.strategy
        ? value.toolRoutingMode
        : value?.configuredToolRoutingMode === 'shadow'
          ? 'routed'
          : value?.configuredToolRoutingMode ?? 'routed';
  const routingOverrideReason = value?.toolRoutingModeExplicit
    ? value.toolRoutingModeOverrideReason
    : strategy === value?.strategy
      ? value?.toolRoutingModeOverrideReason ?? 'default'
      : 'semantic_strategy';
  const routingStatus = strategy === 'off'
    ? 'routing_off'
    : strategy === 'rules_only'
      ? 'rules_only'
      : draftHasApiKey
        ? 'configured_unverified'
        : 'missing_api_key';
  const parsedTimeout = Number(timeoutSeconds);
  const validTimeout = Number.isFinite(parsedTimeout) && parsedTimeout >= 1 && parsedTimeout <= 30;
  const dirty = value !== null && (
    strategy !== value.strategy
    || (requiresSemanticModel && (
      provider !== value.provider
      || model.trim() !== value.model
      || parsedTimeout !== value.timeoutSeconds
      || apiKey.trim() !== ''
      || clearApiKey
    ))
  );
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined || !value) return;
    setStrategy(value.strategy);
    setProvider(value.provider);
    setModel(value.model);
    setTimeoutSeconds(String(value.timeoutSeconds));
    setApiKey('');
    setClearApiKey(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);

  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">读取语义路由设置中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">语义路由设置读不到：{state.message}</p>;
  const save = () => {
    if (requiresSemanticModel && (!validTimeout || !model.trim())) return;
    setSaving(true);
    void saveSemanticRoutingSettings(projectId, {
      strategy,
      provider: requiresSemanticModel ? provider : value?.provider ?? provider,
      model: requiresSemanticModel ? model.trim() : value?.model ?? model.trim(),
      timeoutSeconds: requiresSemanticModel ? parsedTimeout : value?.timeoutSeconds ?? parsedTimeout,
      ...(requiresSemanticModel && provider === 'typesafe' && apiKey.trim() ? { apiKey: apiKey.trim() } : {}),
      ...(requiresSemanticModel && provider === 'typesafe' && clearApiKey ? { clearApiKey: true } : {}),
    }).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存；下一次新回合生效。');
      if (outcome.kind === 'ok') {
        setApiKey('');
        setClearApiKey(false);
      }
    });
  };
  const changeProvider = (next: SemanticRoutingSettings['provider']) => {
    setProvider(next);
    setModel(SEMANTIC_PROVIDER_DEFAULTS[next].model);
    setApiKey('');
    setClearApiKey(false);
  };

  return (
    <GroupFrame
      title="语义路由"
      notice={notice}
    >
      <div className="flex flex-col gap-1">
        <span className="text-meta text-ink-3">工具路由模式</span>
        <SegmentedControl
          ariaLabel="工具路由模式"
          className="h-auto! min-h-8 w-full [&>button]:min-w-0 [&>button]:whitespace-normal [&>button]:px-2 [&>button]:py-2 [&>button]:leading-snug"
          options={['关闭', '纯规则', '规则优先', '决策模型优先']}
          value={strategy === 'off' ? '关闭' : strategy === 'rules_only' ? '纯规则' : strategy === 'decision_first' ? '决策模型优先' : '规则优先'}
          onChange={(choice) => setStrategy(
            choice === '关闭' ? 'off' : choice === '纯规则' ? 'rules_only' : choice === '决策模型优先' ? 'decision_first' : 'rules_first',
          )}
        />
        <span className="text-meta text-ink-3">
          {strategy === 'off'
            ? '关闭：不按任务裁剪工具。'
            : strategy === 'rules_only'
              ? '纯规则：本地规则识别，不调用模型。'
              : strategy === 'rules_first'
                ? '规则优先：规则命中不调模型；未覆盖时至多调一次。'
                : '决策模型优先：优先模型识别，不可用时回退规则。'}
        </span>
      </div>
      {requiresSemanticModel ? <>
      <ProjectSelect
        label="语义模型提供商"
        value={provider}
        options={[
          { id: 'typesafe', label: 'TypeSafe' },
          { id: 'command-code', label: 'CommandCode' },
        ]}
        disabled={saving}
        onChange={(next) => {
          if (next !== null) changeProvider(next as SemanticRoutingSettings['provider']);
        }}
      />
      <ProjectTextField
        ariaLabel="语义路由模型"
        label="模型"
        value={model}
        disabled={saving}
        description={`默认 jev-latest；${contextWindowLabel}`}
        onChange={setModel}
      />
      {provider === 'typesafe' ? (
        <div className="space-y-1">
          <ProjectTextField
            ariaLabel="TypeSafe API 密钥"
            label={`TypeSafe API 密钥（${providerHasKey ? '已配置' : '未配置'}；写入后不再回显）`}
            type="password"
            autoComplete="off"
            value={apiKey}
            disabled={saving}
            placeholder={providerHasKey ? '已配置；输入新密钥以替换' : '请输入 TypeSafe API 密钥'}
            onChange={(next) => {
              setApiKey(next);
              setClearApiKey(false);
            }}
          />
          {providerHasKey ? (
            <button
              type="button"
              className="w-fit text-meta text-ink-3 underline underline-offset-2 hover:text-ink"
              disabled={saving}
              onClick={() => {
                setApiKey('');
                setClearApiKey((current) => !current);
              }}
            >
              {clearApiKey ? '撤销清除密钥' : '清除已保存的 TypeSafe 密钥'}
            </button>
          ) : null}
        </div>
      ) : (
        <div className="space-y-1 rounded-control bg-page-v2 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-ui text-ink-2">CommandCode API 密钥</span>
            <span role="status" className="text-meta text-ink-3">
              {providerHasKey ? '已配置，将复用模型供应商中的密钥。' : '未配置；请先在模型供应商中保存密钥。'}
            </span>
            <Button size="sm" variant="quiet" onClick={onOpenConnection}>打开模型供应商</Button>
          </div>
          <p className="text-meta text-ink-3">不另存密钥；运行时读取现有凭据。</p>
        </div>
      )}
      <SettingsDetails title="决策模型高级参数">
      <ProjectTextField
        ariaLabel="语义路由超时"
        label="决策超时（秒）"
        inputMode="numeric"
        value={timeoutSeconds}
        invalid={!validTimeout}
        disabled={saving}
        description="1–30 秒；超时回退规则。"
        onChange={setTimeoutSeconds}
      />
      </SettingsDetails>
      {!validTimeout ? <p role="alert" className="text-meta text-orange">决策超时需在 1–30 秒之间。</p> : null}
      </> : null}
      <p className="text-meta text-ink-3">
        已保存：{value?.strategy === 'off' ? '关闭' : value?.strategy === 'rules_only' ? '纯规则' : value?.strategy === 'decision_first' ? '决策模型优先' : '规则优先'}
        {' · '}有效工具路由：{effectiveRoutingMode === 'off' ? '关闭' : effectiveRoutingMode === 'shadow' ? '影子' : '任务路由'}
        {' · '}覆盖原因：{routingOverrideReason === 'environment' ? '环境设置' : routingOverrideReason === 'semantic_strategy' ? '所选模式' : '部署默认'}
      </p>
      {routingStatus === 'missing_api_key' ? (
        <p className="text-meta text-orange">语义模型凭据未配置；按规则回退。</p>
      ) : routingStatus === 'configured_unverified' ? (
        <p className="text-meta text-ink-3">语义模型配置尚未验证；不可用时回退规则。</p>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!dirty || saving || (requiresSemanticModel && (!model.trim() || !validTimeout))} onClick={save}>
          {saving ? '正在保存…' : '保存语义路由设置'}
        </Button>
      </div>
    </GroupFrame>
  );
}

export function SettingsPage({
  projectId,
  onClose,
  visible = true,
  onDirtyChange,
  discardToken,
  ref,
}: {
  projectId: string;
  projectName: string;
  onClose: () => void;
  /** 外壳把设置藏起来时显式传 false：藏着的面板不吃焦点、不吃快捷键（B06 步骤 3）。 */
  visible?: boolean;
  /** 这一页里还有没有未保存的改动（切项目要拿它拦一下）。 */
  onDirtyChange?: (dirty: boolean) => void;
  /** 递增即「放弃本地改动」：各组把自己的输入还原到服务端那一版。 */
  discardToken?: number;
  ref?: Ref<HTMLElement>;
}) {
  const [group, setGroup] = useState<SettingsEntry>('connection');
  const [visitedGroups, setVisitedGroups] = useState<SettingsEntry[]>(['connection']);
  const selectGroup = (next: SettingsEntry) => {
    setVisitedGroups((groups) => groups.includes(next) ? groups : [...groups, next]);
    setGroup(next);
  };
  // Plugin pages with `nav: "settings"` are first-class entries in the settings
  // sidebar, next to the built-in groups and before 关于. The sidebar itself never
  // shows them; the settings group and the page both come from the enabled plugin.
  const [pluginPages, setPluginPages] = useState<PluginSettingsPage[]>([]);
  useEffect(() => {
    let live = true;
    const load = () => {
      void fetchPlugins().then((result) => {
        if (!live) return;
        if (result.kind !== 'ok') {
          setPluginPages([]);
          return;
        }
        setPluginPages(result.plugins.flatMap((plugin) => (plugin.enabled
          ? (plugin.pages ?? [])
            .filter((page: PluginPageSummary) => page.nav === 'settings')
            .map((page) => ({
              section: pluginSection(plugin.id, page.id),
              title: page.title,
              pluginId: plugin.id,
            }))
          : [])));
      }).catch(() => {
        if (live) setPluginPages([]);
      });
    };
    load();
    window.addEventListener('storyide:plugins-changed', load);
    return () => {
      live = false;
      window.removeEventListener('storyide:plugins-changed', load);
    };
  }, []);
  useEffect(() => {
    if (group.startsWith('plugin:') && !pluginPages.some((page) => page.section === group)) {
      selectGroup('connection');
    }
  }, [group, pluginPages]);
  const sidebarEntries: { id: SettingsEntry; label: string }[] = [
    ...GROUPS.filter((row) => row.id !== 'about'),
    ...pluginPages.map((page) => ({ id: page.section, label: page.title })),
    ...GROUPS.filter((row) => row.id === 'about'),
  ];
  const [advancedRetrievalOpen, setAdvancedRetrievalOpen] = useState(false);
  const [advancedRetrievalMounted, setAdvancedRetrievalMounted] = useState(false);
  const advancedRetrievalDescriptionId = useId();
  /**
   * 脏是分组的：每组各报各的，这里只管「有没有任何一组脏」。用 key 记账，
   * 否则一组报 false 会把另一组刚报的 true 抹掉。
   */
  const [dirtyGroups, setDirtyGroups] = useState<Record<string, boolean>>({});
  const reportDirty = useCallback((key: string, dirty: boolean) => {
    setDirtyGroups((prev) => (prev[key] === dirty ? prev : { ...prev, [key]: dirty }));
  }, []);
  const anyDirty = Object.values(dirtyGroups).some(Boolean);
  useEffect(() => {
    onDirtyChange?.(anyDirty);
  }, [anyDirty, onDirtyChange]);

  const renderPluginSettings = (autoSave: boolean, showHeader = true) => ({ plugin, slot }: PluginSlotContribution) => (
    plugin.settingsSchema ? (
      <section aria-label={`${plugin.name} · ${slot.title}`} className="rounded-card border border-line bg-surface px-4 py-3">
        {showHeader ? (
          <header className="mb-2">
            <h3 className="text-ui font-semibold text-ink">{slot.title}</h3>
            <p className="mt-1 text-meta text-ink-3">{plugin.name}</p>
          </header>
        ) : null}
        <PluginSettingsForm
          pluginId={plugin.id}
          pluginName={plugin.name}
          schema={plugin.settingsSchema}
          autoSave={autoSave}
        />
      </section>
    ) : null
  );

  const groupContent = (selectedGroup: SettingsEntry) => selectedGroup.startsWith('plugin:') ? (
    <div className="flex flex-col">
      <div data-settings-plugin-frame className="h-[min(78vh,820px)] min-h-[420px]">
        <PluginPageHost section={selectedGroup as WorkspaceSection} projectId={projectId} />
      </div>
      <PluginSlotHost
        slot="settings.section"
        pluginId={selectedGroup.split(':')[1] ?? ''}
        projectId={projectId}
        className="mt-4 shrink-0 border-t border-line-soft pt-4"
        renderSettings={renderPluginSettings(true, false)}
      />
    </div>
  ) : selectedGroup === 'connection' ? (
    <SettingsPanel projectId={projectId} onClose={onClose} embedded />
  ) : selectedGroup === 'knowledge' ? (
    <CapabilityGate feature="retrieval.local_rag">
    <div className="space-y-6" data-testid="knowledge-settings">
      <RetrievalGroup projectId={projectId} />
      <Disclosure
        className="border-t border-line pt-4"
        isExpanded={advancedRetrievalOpen}
        onExpandedChange={(open) => {
          setAdvancedRetrievalOpen(open);
          if (open) setAdvancedRetrievalMounted(true);
        }}
      >
        <Disclosure.Heading>
          <Disclosure.Trigger
            aria-describedby={advancedRetrievalDescriptionId}
            className="flex w-full cursor-pointer items-center justify-between rounded-control px-2 py-2 text-left text-ui font-medium text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            高级检索设置
            <Disclosure.Indicator />
          </Disclosure.Trigger>
        </Disclosure.Heading>
        <p id={advancedRetrievalDescriptionId} className="sr-only">
          向量模型、重排模型、Agentic 检索
        </p>
        <Disclosure.Content>
          {advancedRetrievalMounted ? (
            <Disclosure.Body className="mt-5">
              <div hidden={!advancedRetrievalOpen} className="space-y-8">
                <ProviderGroup
                  projectId={projectId}
                  kind="embedding"
                  active={visible && group === 'knowledge' && advancedRetrievalOpen}
                  onDirtyChange={(dirty) => reportDirty('embedding', dirty)}
                  discardToken={discardToken}
                />
                <ProviderGroup
                  projectId={projectId}
                  kind="reranker"
                  active={visible && group === 'knowledge' && advancedRetrievalOpen}
                  onDirtyChange={(dirty) => reportDirty('reranker', dirty)}
                  discardToken={discardToken}
                />
                <AgenticGroup
                  projectId={projectId}
                  active={visible && group === 'knowledge' && advancedRetrievalOpen}
                  onDirtyChange={(dirty) => reportDirty('agentic', dirty)}
                  discardToken={discardToken}
                />
              </div>
            </Disclosure.Body>
          ) : null}
        </Disclosure.Content>
      </Disclosure>
    </div>
    </CapabilityGate>
  ) : selectedGroup === 'agent' ? (
    <div className="space-y-8">
      <DefaultAgentQuickCard projectId={projectId} />
      <div className="border-t border-line pt-6">
        <SemanticRoutingGroup
          projectId={projectId}
          onDirtyChange={(dirty) => reportDirty('semantic', dirty)}
          discardToken={discardToken}
          onOpenConnection={() => selectGroup('connection')}
        />
      </div>
      <div className="border-t border-line pt-6">
        <SkillsSettingsPanel projectId={projectId} />
      </div>
    </div>
  ) : selectedGroup === 'project' ? (
    <div className="space-y-8">
      <ProjectGroup
        projectId={projectId}
        onDirtyChange={(dirty) => reportDirty('project', dirty)}
        discardToken={discardToken}
      />
      <div className="border-t border-line pt-6">
        <WorkspacePanel />
      </div>
    </div>
  ) : selectedGroup === 'plugins' ? (
    <>
      <PluginSlotHost
        slot="settings.section"
        projectId={projectId}
        excludePluginIds={pluginPages.map((page) => page.pluginId)}
        className="mb-6 space-y-3"
        renderSettings={renderPluginSettings(false)}
      />
      <PluginsSettingsPanel />
    </>
  ) : selectedGroup === 'about' ? (
    <AboutPanel />
  ) : (
    <AppearanceGroup />
  );

  return (
    <section
      aria-label="设置"
      data-testid="settings-page"
      aria-hidden={visible ? undefined : true}
      tabIndex={-1}
      ref={ref}
      data-layout="figma-settings"
      data-theme-frame="theme-v2-canvas"
      className="@container flex h-full min-h-0 w-full min-w-0 flex-col gap-4 overflow-hidden bg-surface p-4 text-ui md:p-6"
    >
      <header className="flex min-h-12 shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line-soft pb-3">
        <h1 className="text-display font-semibold tracking-tight">设置</h1>
        <Button className="ml-auto h-8 shrink-0 rounded-control! bg-field px-3.5 text-ui text-ink-2 shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={onClose}>
          返回工作区
        </Button>
      </header>
      <div className="flex min-h-0 flex-1 flex-col gap-4 @3xl:flex-row @3xl:gap-6">
        <ProjectSelect
          label="设置分组"
          value={group}
          options={sidebarEntries.map((row) => ({ id: row.id, label: row.label }))}
          className="@3xl:hidden shrink-0 rounded-control bg-surface p-2"
          triggerClassName="h-9"
          onChange={(next) => {
            if (next !== null) selectGroup(next as SettingsEntry);
          }}
        />
        <nav aria-label="设置分组" className="hidden shrink-0 space-y-1 overflow-y-auto rounded-card border border-line-soft bg-page p-2 @3xl:block @3xl:w-[216px]">
          {sidebarEntries.map((row) => (
            <button
              key={row.id}
              type="button"
              aria-label={row.label}
              aria-pressed={group === row.id}
              onClick={() => selectGroup(row.id)}
              className={
                'flex h-9 w-full items-center rounded-control px-3 text-left text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ' +
                (group === row.id
                  ? 'bg-accent-tint font-semibold text-accent-ink'
                  : 'text-ink-2 hover:bg-hover hover:text-ink')
              }
            >
              {row.label}
            </button>
          ))}
        </nav>
        <div className="min-h-0 min-w-0 flex-1 overflow-auto">
          {visitedGroups.filter((id) => !id.startsWith('plugin:')
            || pluginPages.some((page) => page.section === id)).map((id) => (
            <div
              key={`${projectId}:${id}`}
              hidden={id !== group}
              inert={!visible || id !== group}
            >
              <div
                data-settings-plugin-page={id.startsWith('plugin:') ? '' : undefined}
                className="w-full max-w-[892px] rounded-card border border-line bg-surface p-4 md:p-6"
              >
                {groupContent(id)}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
