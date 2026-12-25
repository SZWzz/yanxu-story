import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  fetchSemanticRoutingSettings,
  saveSemanticRoutingSettings,
  type SemanticRoutingSettings,
} from '../../services/retrieval';
import { SettingsDetails } from './SettingsDetails';
import { GroupFrame, settleSave, useSettingsResource } from './settingsShared';

const SEMANTIC_PROVIDER_DEFAULTS: Record<SemanticRoutingSettings['provider'], { label: string; model: string }> = {
  typesafe: { label: 'TypeSafe', model: 'jev-latest' },
  'command-code': { label: 'CommandCode', model: 'typesafe/jev' },
};

export function SemanticRoutingGroup({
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
