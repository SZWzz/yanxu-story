import { useCallback, useEffect, useState } from 'react';

import { reasoningOptionLabel } from '../../lib/reasoningLabels';
import { Button } from '../../components/ui/Button';
import { ProjectNumberField } from '../../components/forms/ProjectNumberField';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectSwitch } from '../../components/forms/ProjectSwitch';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  fetchAgenticRagModels,
  fetchAgenticRagSettings,
  saveAgenticRagSettings,
  type AgenticRagSettings,
  type ModelMetadata,
} from '../../services/retrieval';
import { SIMULATIONS_CHANGED_EVENT, fetchProvidersPool, type ProviderPoolItem } from '../../services/simulations';
import { GroupFrame, settleSave, useSettingsResource } from './settingsShared';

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

export function AgenticGroup({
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
  const [poolProviders, setPoolProviders] = useState<ProviderPoolItem[]>([]);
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
    if (!active) return;
    let live = true;
    const loadPool = () => {
      void fetchProvidersPool(projectId).then((res) => {
        if (live && res.kind === 'ok') setPoolProviders(res.value.providers);
      }).catch(() => undefined);
    };
    loadPool();
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, loadPool);
    return () => {
      live = false;
      window.removeEventListener(SIMULATIONS_CHANGED_EVENT, loadPool);
    };
  }, [active, projectId]);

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
      {poolProviders.some((item) => !item.disabled && (item.configured || item.has_api_key || item.id === 'local-openai')) ? (
        <ProjectSelect
          label="从共享供应商池选用"
          value={poolProviders.some((item) => item.id === value.provider) ? value.provider : ''}
          options={[
            { id: '', label: '手动配置' },
            ...poolProviders
              .filter((item) => !item.disabled && (item.configured || item.has_api_key || item.id === 'local-openai'))
              .map((item) => ({ id: item.id, label: `${item.label}（${item.id}）` })),
          ]}
          description="选中后自动填入供应商与地址。"
          onChange={(next) => {
            if (!next) return;
            const chosen = poolProviders.find((item) => item.id === next);
            if (!chosen) return;
            save({
              provider: chosen.id,
              ...(chosen.base_url ? { baseUrl: chosen.base_url } : {}),
              ...(chosen.default_model ? { model: chosen.default_model } : {}),
            });
          }}
        />
      ) : null}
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
