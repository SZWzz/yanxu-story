import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { ProjectNumberField } from '../../components/forms/ProjectNumberField';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  fetchEmbeddingSettings,
  fetchLocalRagModels,
  fetchRerankerSettings,
  importLocalRagModelFile,
  saveEmbeddingSettings,
  saveRerankerSettings,
  startLocalRagModelDownload,
  startLocalRagModelService,
  stopLocalRagModelService,
  type EmbeddingSettings,
  type LocalRagModelKind,
  type LocalRagModelsStatus,
  type RerankerSettings,
} from '../../services/retrieval';
import { SIMULATIONS_CHANGED_EVENT, fetchProvidersPool, type ProviderPoolItem } from '../../services/simulations';
import { SettingsDetails } from './SettingsDetails';
import {
  LOCAL_RAG_MODELS_CHANGED_EVENT,
  LocalRagModelManagerCard,
  isLocalRagPollingActive,
} from './SettingsRetrievalSection';
import { GroupFrame, Row, settleSave, useSettingsResource } from './settingsShared';

export function ProviderGroup({
  projectId,
  kind,
  active = true,
  onDirtyChange,
  discardToken,
}: {
  projectId: string;
  kind: 'embedding' | 'reranker';
  active?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
}) {
  const loader = kind === 'embedding' ? fetchEmbeddingSettings : fetchRerankerSettings;
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<EmbeddingSettings | RerankerSettings>(
    projectId,
    loader,
  );
  const [apiKey, setApiKey] = useState('');
  const [poolProviders, setPoolProviders] = useState<ProviderPoolItem[]>([]);
  const [localModels, setLocalModels] = useState<LocalRagModelsStatus | null>(null);
  const [localModelNotice, setLocalModelNotice] = useState<string | null>(null);
  const [startingDownload, setStartingDownload] = useState(false);
  const [startingModel, setStartingModel] = useState(false);
  const [stoppingModel, setStoppingModel] = useState(false);
  const [importingModel, setImportingModel] = useState(false);
  const [confirmAdvanced, setConfirmAdvanced] = useState(false);
  const shouldLoadLocalModels = active && state.kind === 'ready';
  const refreshLocalModels = useCallback(async () => {
    const result = await fetchLocalRagModels();
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `读取下载状态失败：${authorErrorDetail(result.detail)}`);
    }
  }, []);
  useEffect(() => {
    if (!shouldLoadLocalModels) return;
    void refreshLocalModels();
    const onChanged = () => void refreshLocalModels();
    window.addEventListener(LOCAL_RAG_MODELS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(LOCAL_RAG_MODELS_CHANGED_EVENT, onChanged);
  }, [refreshLocalModels, shouldLoadLocalModels]);
  const modelStatus = localModels?.models[kind].status as string | undefined;
  const shouldPollLocalModels =
    shouldLoadLocalModels &&
    (startingDownload || startingModel || modelStatus === 'downloading' || modelStatus === 'starting' || isLocalRagPollingActive(localModels));
  useEffect(() => {
    if (!shouldPollLocalModels) return;
    const timer = window.setInterval(() => void refreshLocalModels(), 1200);
    return () => window.clearInterval(timer);
  }, [refreshLocalModels, shouldPollLocalModels]);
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
  const downloadModel = async (modelKind: LocalRagModelKind) => {
    setStartingDownload(true);
    const result = await startLocalRagModelDownload(modelKind);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
      window.dispatchEvent(new CustomEvent(LOCAL_RAG_MODELS_CHANGED_EVENT));
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `无法开始下载：${authorErrorDetail(result.detail)}`);
    }
    setStartingDownload(false);
  };
  const startModel = async (modelKind: LocalRagModelKind) => {
    setStartingModel(true);
    const result = await startLocalRagModelService(modelKind);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
      window.dispatchEvent(new CustomEvent(LOCAL_RAG_MODELS_CHANGED_EVENT));
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `无法启动本机模型：${authorErrorDetail(result.detail)}`);
    }
    setStartingModel(false);
  };
  const stopModel = async (modelKind: LocalRagModelKind) => {
    setStoppingModel(true);
    const result = await stopLocalRagModelService(modelKind);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
      window.dispatchEvent(new CustomEvent(LOCAL_RAG_MODELS_CHANGED_EVENT));
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `无法停止本机模型：${authorErrorDetail(result.detail)}`);
    }
    setStoppingModel(false);
  };
  const importModel = async (modelKind: LocalRagModelKind, file: File) => {
    setImportingModel(true);
    setLocalModelNotice(null);
    const result = await importLocalRagModelFile(modelKind, file);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
      window.dispatchEvent(new CustomEvent(LOCAL_RAG_MODELS_CHANGED_EVENT));
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `导入失败：${authorErrorDetail(result.detail)}`);
    }
    setImportingModel(false);
  };
  // 输入框里打了字但还没保存出去，就是「有未保存的改动」——它决定切项目时会不会被拦。
  const typedKey = apiKey.trim() !== '';
  useEffect(() => {
    onDirtyChange?.(typedKey);
  }, [typedKey, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined) return;
    setApiKey('');
  }, [discardToken]);
  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">读取中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">无法读取模型设置：{state.message}</p>;
  const value = state.value;
  const isBuiltin = value.runtime === 'builtin';
  const isLocalAdvanced = value.provider === 'local-qwen3' || value.runtime === 'local-service';
  const save = (patch: Parameters<typeof saveEmbeddingSettings>[1]) => {
    setSaving(true);
    const writer = kind === 'embedding' ? saveEmbeddingSettings : saveRerankerSettings;
    void writer(projectId, patch).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存。');
      if (outcome.kind === 'ok') setApiKey('');
    });
  };
  return (
    <GroupFrame
      title={kind === 'embedding' ? '按意思查找（向量模型）' : '结果排序（重排模型）'}
      notice={notice}
    >
      <Row label="模型来源">
        <SegmentedControl
          ariaLabel={kind === 'embedding' ? '向量来源' : '重排来源'}
          options={['builtin-local', 'local-qwen3', 'remote'] as const}
          value={value.provider === 'builtin-local' ? 'builtin-local' : isLocalAdvanced ? 'local-qwen3' : 'remote'}
          labels={{ 'builtin-local': '默认', 'local-qwen3': '高级', remote: 'API' }}
          onChange={(nextProvider) => {
            if (
              nextProvider === 'local-qwen3' &&
              !isLocalAdvanced &&
              !localModels?.models[kind].downloaded
            ) {
              setConfirmAdvanced(true);
              return;
            }
            setConfirmAdvanced(false);
            save({ provider: nextProvider === 'remote' ? 'openai-compatible' : nextProvider });
          }}
        />
      </Row>
      {confirmAdvanced ? (
        <div
          role="region"
          aria-label="切换高级本地模型确认"
          data-testid={`confirm-local-qwen3-${kind}`}
          className="space-y-2 rounded-card border border-line-strong bg-inset p-3 text-meta text-ink-2"
        >
          <p>
            使用「高级」模式需要在本机下载并运行 Qwen3 模型
            {localModels?.models[kind].sizeBytes
              ? `（约 ${Math.round(localModels.models[kind].sizeBytes / (1024 * 1024))} MiB）`
              : '（约数百 MB–数 GB）'}
            ，运行时会占用约 1–2 GB 内存。确认切换吗？
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="primary"
              disabled={saving}
              onClick={() => {
                setConfirmAdvanced(false);
                save({ provider: 'local-qwen3' });
              }}
            >
              确认切换
            </Button>
            <Button
              size="sm"
              variant="quiet"
              onClick={() => setConfirmAdvanced(false)}
            >
              取消
            </Button>
          </div>
        </div>
      ) : null}
      <p className="text-meta text-ink-3">
        选择后自动保存并生效。
      </p>
      {isBuiltin ? (
        <>
          <dl className="space-y-1 text-ui">
            <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">模型</dt><dd>{value.model}</dd></div>
            <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">服务地址</dt><dd>无需地址</dd></div>
            {kind === 'embedding' && 'dimensions' in value ? (
              <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">向量维度</dt><dd>{value.dimensions ?? '—'}</dd></div>
            ) : null}
          </dl>
          <p className="text-meta text-ink-3">
            默认模型在本机运行，不需要密钥。
          </p>
        </>
      ) : isLocalAdvanced ? (
        <>
          <ProjectTextField
            ariaLabel={`${kind === 'embedding' ? '向量' : '重排'}模型`}
            label="模型"
            defaultValue={`${value.model} · GGUF Q4_K_M (INT4)`}
            readOnly
          />
          <ProjectNumberField
            ariaLabel={`${kind === 'embedding' ? '查找' : '排序'}最长等待时间`}
            label="最长等待时间（秒）"
            minValue={1}
            maxValue={120}
            defaultValue={value.timeoutSeconds}
            description="可设为 1–120 秒。首次加载可能更久。"
            onBlur={(event) => {
              const next = Number(event.target.value);
              if (next !== value.timeoutSeconds) save({ timeoutSeconds: next });
            }}
          />
          <p className="text-meta text-ink-3">
            {kind === 'embedding'
              ? '查找在本机完成，无需密钥。如果用远程服务排序，找到的片段仍会发给该服务。'
              : '排序在本机完成，无需密钥。如果用远程服务查找，文稿片段仍会发给该服务。'}
          </p>
        </>
      ) : (
        <>
          <ProjectSelect
            label="选择已设置的模型服务"
            value={value.poolProviderId ?? ''}
            options={[
              { id: '', label: '手动填写' },
              ...poolProviders
                .filter((item) => !item.disabled && (item.configured || item.has_api_key || item.id === 'local-openai'))
                .map((item) => ({ id: item.id, label: `${item.label}（${item.id}）` })),
            ]}
            description={
              value.credentialSource === 'pool'
                ? '正在使用「模型服务」中加密保存的密钥，重启后仍然有效。'
                : value.credentialSource === 'env'
                  ? '正在使用系统提供的密钥。'
                  : value.credentialSource === 'override'
                    ? '正在使用临时密钥，重启后需要重新填写。'
                    : '请在上方选择已有服务，或在「高级连接设置」中填写临时密钥。'
            }
            onChange={(next) => {
              if (next === null) return;
              const chosen = poolProviders.find((item) => item.id === next);
              save({
                poolProviderId: next,
                ...(chosen?.base_url ? { baseUrl: chosen.base_url } : {}),
              });
            }}
          />
          <ProjectTextField
            ariaLabel={`${kind === 'embedding' ? '向量' : '重排'}模型`}
            label="模型"
            defaultValue={value.model}
            onBlur={(event) => {
              if (event.target.value !== value.model) save({ model: event.target.value });
            }}
          />
          <SettingsDetails title="高级连接设置">
            <ProjectTextField
              ariaLabel={`${kind === 'embedding' ? '向量' : '重排'}服务地址`}
              label="服务地址（Base URL）"
              defaultValue={value.baseUrl}
              onBlur={(event) => {
                if (event.target.value !== value.baseUrl) save({ baseUrl: event.target.value });
              }}
            />
            <ProjectTextField
              ariaLabel={`${kind === 'embedding' ? '向量' : '重排'} API 密钥`}
              label={`临时 API 密钥（${value.hasApiKey ? '已配置' : '未配置'}，保存后不再显示）`}
              type="password"
              autoComplete="off"
              value={apiKey}
              onChange={setApiKey}
              onBlur={() => {
                if (apiKey) save({ apiKey });
              }}
            />
            <ProjectNumberField
              ariaLabel={`${kind === 'embedding' ? '查找' : '排序'}最长等待时间`}
              label="最长等待时间（秒）"
              minValue={1}
              maxValue={120}
              defaultValue={value.timeoutSeconds}
              description="1–120 秒。"
              onBlur={(event) => {
                const next = Number(event.target.value);
                if (next !== value.timeoutSeconds) save({ timeoutSeconds: next });
              }}
            />
            {value.credentialSource === 'override' ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-meta text-ink-3">重启后需重新填写临时密钥。</span>
                <Button size="sm" variant="secondary" disabled={saving} onClick={() => save({ clearApiKey: true })}>
                  清除临时密钥
                </Button>
              </div>
            ) : null}
          </SettingsDetails>
          <p className="text-meta text-ink-3">
            {kind === 'embedding'
              ? '远程服务会收到文稿片段和你的搜索内容。'
              : '远程服务会收到搜索结果中的标题和片段。'}
          </p>
        </>
      )}
      {isLocalAdvanced ? (
        <div className="space-y-3">
          <LocalRagModelManagerCard
            kind={kind}
            status={localModels}
            startingDownload={startingDownload}
            startingModel={startingModel}
            stoppingModel={stoppingModel}
            importingModel={importingModel}
            notice={localModelNotice}
            onDownload={(modelKind) => void downloadModel(modelKind)}
            onStart={(modelKind) => void startModel(modelKind)}
            onStop={(modelKind) => void stopModel(modelKind)}
            onImport={(modelKind, file) => void importModel(modelKind, file)}
          />
        </div>
      ) : localModels?.models[kind].running ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-card bg-inset p-3">
          <p role="status" className="text-meta text-ink-3">
            {kind === 'embedding' ? 'Qwen3 向量模型' : 'Qwen3 重排模型'}仍在后台运行，当前来源不会使用它。
          </p>
          <Button
            size="sm"
            variant="secondary"
            disabled={stoppingModel || startingModel}
            onClick={() => void stopModel(kind)}
          >
            {stoppingModel ? '正在停止…' : '停止本地模型'}
          </Button>
        </div>
      ) : null}
      {saving ? <p role="status" className="text-ui text-ink-3">正在保存…</p> : null}
    </GroupFrame>
  );
}
