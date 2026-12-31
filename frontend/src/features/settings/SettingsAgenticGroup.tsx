import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';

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
  if (source === 'manual') return '手动设置';
  return source || '未知';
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

  const { provider, baseUrl, model } = readyValue ?? {};
  const savedOverride = readyValue?.contextWindowSource === 'manual' && readyValue.contextWindow !== null
    ? String(readyValue.contextWindow) : '';
  useEffect(() => {
    setContextWindowOverride(savedOverride);
  }, [savedOverride, projectId, provider, baseUrl, model]);

  // Compare a response with the latest saved limits without fetching again on metadata writes.
  const latestSettings = useRef(readyValue);
  useEffect(() => { latestSettings.current = readyValue; }, [readyValue]);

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
    if (!active || !provider || provider === 'offline' || provider === 'fake' || !baseUrl || !model) {
      setModelCatalog({ kind: 'idle', provider: '', baseUrl: '', model: '', message: '', modelMetadata: {} });
      return;
    }
    let live = true;
    const config = { provider, baseUrl, model };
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
        const saved = latestSettings.current;
        if (
          detail?.contextWindow
          && saved && saved.contextWindowSource !== 'manual'
          && (
            saved.contextWindow !== detail.contextWindow
            || saved.maxOutputTokens !== detail.maxOutputTokens
            || saved.contextWindowSource !== (detail.contextWindowSource || detail.metadataSource || 'provider')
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
  }, [catalogRefresh, projectId, save, baseUrl, model, provider, active]);

  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">正在读取 AI 检索设置…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">无法读取 AI 检索设置：{state.message}</p>;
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
      title="AI 检索"
      notice={notice}
    >
      <ProjectSwitch
        checked={value.enabled}
        onChange={(checked) => save({ enabled: checked })}
        label="启用 AI 检索"
        description="让模型根据你的问题规划要查找的内容。关闭后，检索时不会使用这里的模型。"
      />
      {poolProviders.some((item) => !item.disabled && (item.configured || item.has_api_key || item.id === 'local-openai')) ? (
        <ProjectSelect
          label="选择已设置的模型服务"
          value={poolProviders.some((item) => item.id === value.provider) ? value.provider : ''}
          options={[
            { id: '', label: '手动配置' },
            ...poolProviders
              .filter((item) => !item.disabled && (item.configured || item.has_api_key || item.id === 'local-openai'))
              .map((item) => ({ id: item.id, label: `${item.label}（${item.id}）` })),
          ]}
          description="选择后自动填入服务商和地址。"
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
        ariaLabel="AI 检索服务商"
        label="服务商"
        defaultValue={value.provider}
        onBlur={(event) => {
          if (event.target.value !== value.provider) save({ provider: event.target.value });
        }}
      />
      <ProjectTextField
        ariaLabel="AI 检索服务地址"
        label="服务地址（Base URL）"
        defaultValue={value.baseUrl}
        description="离线模式可留空。"
        onBlur={(event) => {
          if (event.target.value !== value.baseUrl) save({ baseUrl: event.target.value });
        }}
      />
      <ProjectTextField
        ariaLabel="AI 检索模型"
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
        ariaLabel="AI 检索 API 密钥"
        label={`API 密钥（${value.hasApiKey ? '已配置' : '未配置'}，保存后不再显示）`}
        type="password"
        autoComplete="off"
        value={apiKey}
        onChange={setApiKey}
        onBlur={() => {
          if (apiKey) save({ apiKey });
        }}
      />
      <ProjectNumberField
        ariaLabel="AI 检索最长等待时间"
        label="最长等待时间（秒）"
        minValue={1}
        maxValue={300}
        defaultValue={value.timeoutSeconds}
        onBlur={(event) => {
          const next = Number(event.target.value);
          if (next !== value.timeoutSeconds) save({ timeoutSeconds: next });
        }}
      />

      <fieldset className="rounded-control border border-line p-3" data-testid="context-budget">
        <legend className="px-1 text-ui text-ink-2">模型一次能处理的内容</legend>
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
              ? `模型清单：${authorErrorDetail(selectedCatalog.message)}`
              : modelMetadata?.contextWindow
                ? `模型信息来源：${modelMetadataSourceLabel(modelMetadata.contextWindowSource || modelMetadata.metadataSource)}`
                : selectedCatalog?.kind === 'ready'
                  ? '服务商未提供上下文长度，可按模型说明填写。'
                  : value.provider === 'offline' || value.provider === 'fake'
                    ? '离线模型没有服务商清单。'
                    : modelCatalog.kind === 'loading'
                      ? '正在读取模型的长度限制。'
                      : '暂时还不知道模型的长度限制。'}
          </span>
        </div>
        <dl className="grid gap-x-4 gap-y-1 text-ui sm:grid-cols-2">
          <div className="min-w-0 sm:col-span-2">
            <ProjectTextField
              ariaLabel="AI 检索上下文长度上限"
              label="上下文长度上限（单位为 token）"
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
                <span className="text-orange">请输入大于零的整数。</span>
              ) : (
                '默认采用服务商给出的长度。手动修改后，以你填写的数值为准。'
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
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">模型回复上限</dt><dd>{value.maxOutputTokens ?? '未知'}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">可用输入长度</dt><dd>{value.effectiveInputTokens === null ? '未知' : `${value.effectiveInputTokens} tokens`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">可用回复长度</dt><dd>{value.effectiveOutputTokens === null ? '未知' : `${value.effectiveOutputTokens} tokens`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">预计可输入字数</dt><dd>{value.effectiveInputChars === null ? '未知' : `${value.effectiveInputChars} 字`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">来源</dt><dd>{modelMetadataSourceLabel(value.contextWindowSource)}</dd></div>
        </dl>
      </fieldset>
      {saving ? <p role="status" className="text-ui text-ink-3">正在保存…</p> : null}
    </GroupFrame>
  );
}
