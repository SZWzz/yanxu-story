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
    ? '暂时不知道这个模型一次能处理多少内容。'
    : `Jev 一次最多处理 ${contextWindowTokens === 32_768 ? '32K（32,768 tokens）' : `${contextWindowTokens.toLocaleString()} tokens`}。`;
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

  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">正在读取工具选择设置…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">无法读取工具选择设置：{state.message}</p>;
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
      settleSave(outcome, setState, setNotice, '已保存，下次发送消息时生效。');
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
      title="工具选择"
      notice={notice}
    >
      <div className="flex flex-col gap-1">
        <span className="text-meta text-ink-3">按任务选择工具</span>
        <SegmentedControl
          ariaLabel="按任务选择工具"
          className="h-auto! min-h-8 w-full [&>button]:min-w-0 [&>button]:whitespace-normal [&>button]:px-2 [&>button]:py-2 [&>button]:leading-snug"
          options={['关闭', '仅用规则', '规则优先', '模型优先']}
          value={strategy === 'off' ? '关闭' : strategy === 'rules_only' ? '仅用规则' : strategy === 'decision_first' ? '模型优先' : '规则优先'}
          onChange={(choice) => setStrategy(
            choice === '关闭' ? 'off' : choice === '仅用规则' ? 'rules_only' : choice === '模型优先' ? 'decision_first' : 'rules_first',
          )}
        />
        <span className="text-meta text-ink-3">
          {strategy === 'off'
            ? '助手可以看到所有允许使用的工具。'
            : strategy === 'rules_only'
              ? '仅按本地规则选择工具，无需额外调用模型。'
              : strategy === 'rules_first'
                ? '先用本地规则选择工具。遇到无法判断的任务，最多请模型判断一次。'
                : '先让模型选择工具。模型不可用时，改用本地规则。'}
        </span>
      </div>
      {requiresSemanticModel ? <>
        <ProjectSelect
          label="选工具用的模型服务"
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
          ariaLabel="选工具用的模型"
          label="模型"
          value={model}
          disabled={saving}
          description={`默认 jev-latest。${contextWindowLabel}`}
          onChange={setModel}
        />
        {provider === 'typesafe' ? (
          <div className="space-y-1">
            <ProjectTextField
              ariaLabel="TypeSafe API 密钥"
              label={`TypeSafe API 密钥（${providerHasKey ? '已配置' : '未配置'}，保存后不再显示）`}
              type="password"
              autoComplete="off"
              value={apiKey}
              disabled={saving}
              placeholder={providerHasKey ? '已配置，输入新密钥以替换' : '请输入 TypeSafe API 密钥'}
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
                {providerHasKey ? '将使用「模型服务」中保存的密钥。' : '请先在「模型服务」中保存密钥。'}
              </span>
              <Button size="sm" variant="quiet" onClick={onOpenConnection}>打开模型服务</Button>
            </div>
            <p className="text-meta text-ink-3">这里不会另存一份密钥。</p>
          </div>
        )}
        <SettingsDetails title="模型等待时间">
          <ProjectTextField
            ariaLabel="选工具的等待时间"
            label="最长等待时间（秒）"
            inputMode="numeric"
            value={timeoutSeconds}
            invalid={!validTimeout}
            disabled={saving}
            description="可设为 1–30 秒。超过这个时间会改用本地规则。"
            onChange={setTimeoutSeconds}
          />
        </SettingsDetails>
        {!validTimeout ? <p role="alert" className="text-meta text-orange">请输入 1–30 秒之间的等待时间。</p> : null}
      </> : null}
      <p className="text-meta text-ink-3">
        已保存：{value?.strategy === 'off' ? '关闭' : value?.strategy === 'rules_only' ? '仅用规则' : value?.strategy === 'decision_first' ? '模型优先' : '规则优先'}
        {' · '}实际选择方式：{effectiveRoutingMode === 'off' ? '关闭' : effectiveRoutingMode === 'shadow' ? '只记录选择，不限制工具' : '按任务选择'}
        {' · '}设置来源：{routingOverrideReason === 'environment' ? '系统设置' : routingOverrideReason === 'semantic_strategy' ? '你的选择' : '系统默认'}
      </p>
      {routingStatus === 'missing_api_key' ? (
        <p className="text-meta text-orange">还没有为选工具的模型设置密钥，将按本地规则选择工具。</p>
      ) : routingStatus === 'configured_unverified' ? (
        <p className="text-meta text-ink-3">还没测试选工具的模型能否连接。连接失败时将按本地规则选择工具。</p>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!dirty || saving || (requiresSemanticModel && (!model.trim() || !validTimeout))} onClick={save}>
          {saving ? '正在保存…' : '保存工具选择设置'}
        </Button>
      </div>
    </GroupFrame>
  );
}
