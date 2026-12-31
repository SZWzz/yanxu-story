import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ProgressBar } from '@heroui/react';

import { Button } from '../../components/ui/Button';
import { ProjectNumberField } from '../../components/forms/ProjectNumberField';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectSwitch } from '../../components/forms/ProjectSwitch';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import {
  cancelIndexJob,
  fetchIndexJob,
  fetchIndexStatus,
  fetchLocalRagModels,
  fetchRetrievalSettings,
  requestIndexRefresh,
  runIndexJob,
  runRetrievalTrial,
  saveRetrievalSettings,
  stopAllLocalRagModels,
  updateLocalRagRuntimeSettings,
  type IndexJob,
  type IndexPhase,
  type IndexStatus,
  type LocalRagModelKind,
  type LocalRagModelsStatus,
  type RetrievalSettings,
  type RetrievalTrial,
} from '../../services/retrieval';

export const LOCAL_RAG_MODELS_CHANGED_EVENT = 'yanxu:local-rag-models-changed';

export function isLocalRagPollingActive(status: LocalRagModelsStatus | null): boolean {
  if (!status) return false;
  return Object.values(status.models).some((model) => {
    const s = model.status as string;
    return s === 'downloading' || s === 'starting';
  });
}
import { SettingsDetails } from './SettingsDetails';
import { GroupFrame, settleSave, useSettingsResource } from './settingsShared';

const MATCH_LABELS = { lexical: '关键词', dense: '相近的意思', graph: '故事关系' };
const RERANK_LABELS: Record<string, string> = {
  applied: '已应用',
  succeeded: '已应用',
  skipped: '已跳过',
  unavailable: '暂不可用，保留原顺序',
  failed: '排序失败',
};

const INDEX_PHASE_TEXT: Record<IndexPhase, string> = {
  missing: '尚未建立索引',
  ready: '已就绪',
  dirty: '待刷新',
  refreshing: '刷新中',
  unavailable: '无法核实',
};

const INDEX_JOB_TEXT: Record<IndexJob['status'], string> = {
  queued: '已入队',
  running: '正在刷新',
  succeeded: '已完成',
  failed: '失败',
  canceled: '已取消',
  outcome_unknown: '结果未知',
};

function IndexPanel({ projectId }: { projectId: string }) {
  const [status, setStatus] = useState<IndexStatus | null>(null);
  const [job, setJob] = useState<IndexJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const activeProject = useRef(projectId);

  const load = useCallback(async () => {
    const requested = projectId;
    const result = await fetchIndexStatus(requested);
    if (activeProject.current !== requested) return;
    if (result.kind !== 'ok') {
      setStatus(null);
      setProblem(result.kind === 'unauthorized' ? '需要登录。' : result.detail);
      return;
    }
    setStatus(result.status);
    setProblem(null);
  }, [projectId]);

  useEffect(() => {
    activeProject.current = projectId;
    setStatus(null);
    setJob(null);
    setProblem(null);
    void load();
  }, [projectId, load]);

  const runJob = async (jobId: string) => {
    const requested = projectId;
    setBusy(true);
    const ran = await runIndexJob(requested, jobId);
    if (activeProject.current !== requested) return;
    if (ran.kind === 'ok') setJob(ran.job);
    await load();
    if (activeProject.current !== requested) return;
    setBusy(false);
    if (ran.kind !== 'ok') {
      setProblem(ran.kind === 'unauthorized' ? '需要登录。' : ('message' in ran ? ran.message : ran.detail));
    }
  };

  const refresh = async (mode: 'changed' | 'full') => {
    const requested = projectId;
    setBusy(true);
    setProblem(null);
    const requestId = `${requested}:${mode}:${Date.now()}`;
    const queued = await requestIndexRefresh(requested, requestId, mode);
    if (activeProject.current !== requested) return;
    if (queued.kind !== 'ok') {
      setBusy(false);
      await load();
      if (activeProject.current !== requested) return;
      setProblem(queued.kind === 'unauthorized' ? '需要登录。' : ('message' in queued ? queued.message : queued.detail));
      return;
    }
    setJob(queued.job);
    await runJob(queued.job.jobId);
  };

  const checkJob = async (jobId: string) => {
    const requested = projectId;
    const found = await fetchIndexJob(requested, jobId);
    if (activeProject.current !== requested) return;
    if (found.kind === 'ok') {
      setJob(found.job);
      setProblem(null);
      return;
    }
    setProblem(found.kind === 'unauthorized' ? '需要登录。' : ('message' in found ? found.message : found.detail));
  };

  const cancelJob = async (jobId: string) => {
    const requested = projectId;
    const canceled = await cancelIndexJob(requested, jobId);
    if (activeProject.current !== requested) return;
    if (canceled.kind === 'ok') {
      setJob(canceled.job);
      setProblem(null);
    } else {
      setProblem(canceled.kind === 'unauthorized' ? '需要登录。' : ('message' in canceled ? canceled.message : canceled.detail));
    }
    await load();
  };

  const activeJobId = job?.jobId ?? status?.refreshJobId ?? null;
  const jobActive = job !== null && (job.status === 'queued' || job.status === 'running');
  const hasAnyIndexed = status !== null && (status.readyDocuments > 0 || status.dirtyDocuments > 0 || status.chunkCount > 0);
  const backendReasonLabel = status?.backendReason === 'extension-loading-disabled'
    ? '未开启本地加速'
    : status?.backendReason ? '此设备暂时无法加速检索' : null;
  return (
    <section aria-label="索引" className="rounded-card border border-line bg-inset/40 p-4" data-testid="retrieval-index">
      <h3 className="mb-3 text-ui font-semibold text-ink">索引状态</h3>
      {status === null ? (
        <p role="status" className="text-ui text-ink-3">读取索引状态中…</p>
      ) : (
        <dl className="space-y-2 text-ui" data-testid="retrieval-index-status">
          <div className="flex gap-3">
            <dt className="w-16 shrink-0 text-ink-3">加速</dt>
            <dd>{status.backend === 'sqlite-vec'
              ? '已启用本地加速'
              : `基础模式${backendReasonLabel ? `（${backendReasonLabel}）` : ''}`}</dd>
          </div>
          <div className="flex gap-3"><dt className="w-16 shrink-0 text-ink-3">状态</dt><dd>{INDEX_PHASE_TEXT[status.phase]}</dd></div>
          <div className="flex gap-3">
            <dt className="w-16 shrink-0 text-ink-3">已整理</dt>
            <dd className="numeric">
              {hasAnyIndexed
                ? `${status.readyDocuments} 篇就绪 · ${status.dirtyDocuments} 篇待刷新 · ${status.chunkCount} 段 · ${Math.round(status.coverage * 100)}%`
                : '尚未建立索引'}
            </dd>
          </div>
        </dl>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => void refresh('changed')}>{busy ? '正在刷新…' : '刷新索引'}</Button>
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => void refresh('full')}>重建全部索引</Button>
        {jobActive && job ? <Button size="sm" variant="secondary" disabled={busy} onClick={() => void cancelJob(job.jobId)}>取消刷新</Button> : null}
        {activeJobId ? <Button size="sm" variant="quiet" disabled={busy} onClick={() => void checkJob(activeJobId)}>核对</Button> : null}
      </div>
      <p className="mt-2 text-meta text-ink-3">刷新索引后，就能搜到最近修改的内容。刷新失败时，请查看提示并手动重试。</p>
      {job ? <p className="mt-1 text-ui text-ink-2">刷新任务：{INDEX_JOB_TEXT[job.status]}{job.errorCode ? `（${job.errorCode}）` : ''}</p> : null}
      {problem ? <p role="alert" className="mt-1 text-ui text-red">{authorErrorDetail(problem)}</p> : null}
    </section>
  );
}

export function RetrievalGroup({ projectId }: { projectId: string }) {
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<RetrievalSettings>(
    projectId,
    fetchRetrievalSettings,
  );
  const [trialQuery, setTrialQuery] = useState('她后来又回了一次城北驿站');
  const [trial, setTrial] = useState<RetrievalTrial | null>(null);
  const [localModels, setLocalModels] = useState<LocalRagModelsStatus | null>(null);
  const [savingRuntime, setSavingRuntime] = useState(false);
  const [stoppingAllModels, setStoppingAllModels] = useState(false);
  const [runtimeNotice, setRuntimeNotice] = useState<string | null>(null);
  const refreshLocalModels = useCallback(async () => {
    const result = await fetchLocalRagModels();
    if (result?.kind === 'ok') {
      setLocalModels(result.status);
    }
  }, []);
  useEffect(() => {
    void refreshLocalModels();
    const onModelsChanged = () => void refreshLocalModels();
    window.addEventListener(LOCAL_RAG_MODELS_CHANGED_EVENT, onModelsChanged);
    return () => window.removeEventListener(LOCAL_RAG_MODELS_CHANGED_EVENT, onModelsChanged);
  }, [refreshLocalModels]);
  const pollingActive = isLocalRagPollingActive(localModels);
  useEffect(() => {
    if (!pollingActive) return;
    const timer = window.setInterval(() => void refreshLocalModels(), 1200);
    return () => window.clearInterval(timer);
  }, [pollingActive, refreshLocalModels]);
  const saveRuntime = async (patch: { hfEndpoint?: string; idleTimeoutSeconds?: number }) => {
    setSavingRuntime(true);
    setRuntimeNotice(null);
    const result = await updateLocalRagRuntimeSettings(patch);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setRuntimeNotice('已保存运行设置。');
      window.dispatchEvent(new CustomEvent(LOCAL_RAG_MODELS_CHANGED_EVENT));
    } else {
      setRuntimeNotice(result.kind === 'unauthorized' ? '需要登录。' : `保存失败：${authorErrorDetail(result.detail)}`);
    }
    setSavingRuntime(false);
  };
  const stopAllModels = async () => {
    setStoppingAllModels(true);
    setRuntimeNotice(null);
    const result = await stopAllLocalRagModels();
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setRuntimeNotice('已释放全部本地模型内存。');
      window.dispatchEvent(new CustomEvent(LOCAL_RAG_MODELS_CHANGED_EVENT));
    } else {
      setRuntimeNotice(result.kind === 'unauthorized' ? '需要登录。' : `释放失败：${authorErrorDetail(result.detail)}`);
    }
    setStoppingAllModels(false);
  };
  const [trialBusy, setTrialBusy] = useState(false);
  const [trialError, setTrialError] = useState<string | null>(null);

  const runTrial = async () => {
    setTrialBusy(true);
    setTrialError(null);
    const result = await runRetrievalTrial(projectId, trialQuery.trim());
    setTrialBusy(false);
    if (result.kind === 'ok') {
      setTrial(result.trial);
      return;
    }
    setTrial(null);
    setTrialError(result.kind === 'unauthorized' ? '需要登录。' : authorErrorDetail(result.detail));
  };
  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">正在读取检索设置…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">无法读取检索设置：{state.message}</p>;
  const value = state.value;
  const patch = (next: Parameters<typeof saveRetrievalSettings>[1]) => {
    setSaving(true);
    void saveRetrievalSettings(projectId, next).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存，下次发送消息时生效。');
    });
  };
  return (
    <GroupFrame
      title="检索策略"
      notice={notice}
    >
      <ProjectSwitch
        checked={value.enabled}
        onChange={(checked) => patch({ enabled: checked })}
        label="启用检索"
      />
      <ProjectSelect
        label="检索方式"
        description="混合检索会按关键词、意思和故事关系查找内容。"
        value={value.retrievalMode}
        options={[{ id: 'lexical', label: '关键词' }, { id: 'hybrid', label: '混合' }]}
        onChange={(retrievalMode) => {
          if (retrievalMode !== null) patch({ retrievalMode });
        }}
      />
      <ProjectNumberField
        className="sm:max-w-[200px]"
        label="每次最多显示几条"
        minValue={1}
        maxValue={100}
        value={value.maxResults}
        description="1–100，默认 20。"
        onChange={(next) => patch({ maxResults: next ?? 0 })}
      />
      <ProjectSwitch
          checked={value.includeStoryData}
          onChange={(checked) => patch({ includeStoryData: checked })}
          label="同时查找故事资料"
        />
      <SettingsDetails title="调整检索偏好与试搜">
      <fieldset className="rounded-control border border-line p-3">
        <legend className="px-1 text-ui text-ink-2">优先匹配哪些内容</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {(['lexical', 'dense', 'graph'] as const).map((key) => (
            <ProjectNumberField
              key={key}
              ariaLabel={`${MATCH_LABELS[key]}权重`}
              label={MATCH_LABELS[key]}
              step={0.05}
              minValue={0}
              value={value.weights[key]}
              onChange={(next) => {
                const weights = { ...value.weights, [key]: next ?? 0 };
                patch({
                  lexicalWeight: weights.lexical,
                  denseWeight: weights.dense,
                  graphWeight: weights.graph,
                });
              }}
            />
          ))}
        </div>
        <p className="mt-2 text-meta text-ink-3">
          数值越大，越优先考虑这类结果。至少一项要大于 0。
        </p>
      </fieldset>
      <p className="text-meta text-ink-3">
        索引范围为{value.indexScope === 'project_notes' ? '当前项目的文稿' : value.indexScope || '未知'} · 中文分词{value.cjkSupport ? '已启用' : '未启用'}
      </p>

      <fieldset className="rounded-control border border-line p-3" data-testid="retrieval-trial">
        <legend className="px-1 text-ui text-ink-2">试搜当前项目</legend>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <ProjectTextField
            className="min-w-0 flex-1"
            label="试搜内容"
            value={trialQuery}
            onChange={setTrialQuery}
            placeholder="她后来又回了一次城北驿站"
          />
          <Button
            size="sm"
            disabled={trialBusy || trialQuery.trim() === ''}
            onClick={() => void runTrial()}
          >
            {trialBusy ? '正在试搜…' : '试搜'}
          </Button>
        </div>
        {trial ? (
          <dl className="mt-2 space-y-1 text-ui" data-testid="retrieval-trial-result">
            <div className="flex gap-2"><dt className="w-24 shrink-0 text-ink-3">方式</dt><dd>{trial.retrievalMode === 'hybrid' ? '混合' : trial.retrievalMode === 'lexical' ? '关键词' : '未知'}</dd></div>
            <div className="flex gap-2"><dt className="w-24 shrink-0 text-ink-3">索引</dt><dd>{trial.index.chunkCount} 段</dd></div>
            <div className="flex gap-2"><dt className="w-24 shrink-0 text-ink-3">结果排序</dt><dd>{RERANK_LABELS[trial.reranker.status] ?? '结果未知'}</dd></div>
            <div className="flex gap-2">
              <dt className="w-24 shrink-0 text-ink-3">文稿</dt>
              <dd>{trial.manuscripts.count} 条{trial.manuscripts.sample ? ` · 「${trial.manuscripts.sample.slice(0, 24)}」` : ''}</dd>
            </div>
            <div className="flex gap-2">
              <dt className="w-24 shrink-0 text-ink-3">故事资料</dt>
              <dd>{trial.storyRecords.count} 条{trial.storyRecords.samples.length ? ` · ${trial.storyRecords.samples.join(' · ')}` : ''}</dd>
            </div>
            <div className="flex gap-2">
              <dt className="w-24 shrink-0 text-ink-3">故事关系</dt>
              <dd>{trial.graphRecords.count} 条{trial.graphRecords.samples.length ? ` · ${trial.graphRecords.samples.join(' · ')}` : ''}</dd>
            </div>
          </dl>
        ) : null}
      </fieldset>
      </SettingsDetails>
      {trialBusy ? <p role="status" className="text-meta text-ink-2">正在查找相关内容…</p> : null}
      {trialError ? <p role="alert" className="text-ui text-red">试搜失败：{trialError}</p> : null}
      <IndexPanel projectId={projectId} />
      <LocalRagRuntimeControls
        status={localModels}
        saving={savingRuntime}
        stoppingAll={stoppingAllModels}
        notice={runtimeNotice}
        onSave={(patch) => void saveRuntime(patch)}
        onStopAll={() => void stopAllModels()}
      />
      {saving ? <p role="status" className="text-ui text-ink-3">正在保存…</p> : null}
    </GroupFrame>
  );
}

export function LocalRagModelManagerCard({
  kind,
  status,
  startingDownload,
  startingModel,
  stoppingModel,
  importingModel = false,
  notice,
  onDownload,
  onStart,
  onStop,
  onImport,
}: {
  kind: LocalRagModelKind;
  status: LocalRagModelsStatus | null;
  startingDownload: boolean;
  startingModel: boolean;
  stoppingModel: boolean;
  importingModel?: boolean;
  notice: string | null;
  onDownload: (kind: LocalRagModelKind) => void;
  onStart: (kind: LocalRagModelKind) => void;
  onStop: (kind: LocalRagModelKind) => void;
  onImport?: (kind: LocalRagModelKind, file: File) => void;
}) {
  const model = status?.models[kind];
  const downloading = model?.status === 'downloading';
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const idleMinutes =
    status?.engine.idleTimeoutSeconds && status.engine.idleTimeoutSeconds > 0
      ? Math.max(1, Math.round(status.engine.idleTimeoutSeconds / 60))
      : null;
  const sourceLabel =
    status?.engine.binarySource === 'bundled'
      ? '使用随附程序'
      : status?.engine.binarySource === 'env'
        ? '自定义路径'
        : status?.engine.binarySource === 'path'
          ? '使用系统程序'
          : null;
  return (
    <section
      aria-label={kind === 'embedding' ? '本地向量模型控制' : '本地重排模型控制'}
      className="rounded-card bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-ui font-medium">{kind === 'embedding' ? 'Qwen3 向量模型' : 'Qwen3 重排模型'}</p>
          <p className="mt-1 text-meta text-ink-3">
            仅在「高级」模式下使用。需要时请手动下载。
            {sourceLabel ? ` · ${sourceLabel}` : ''}
            {idleMinutes ? ` · 空闲 ${idleMinutes} 分钟后自动释放内存` : ''}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          {onImport ? (
            <>
              <input
                ref={fileInputRef}
                type="file"
                accept=".gguf"
                className="sr-only"
                aria-label={kind === 'embedding' ? '选择本地向量 GGUF 文件' : '选择本地重排 GGUF 文件'}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = '';
                  if (file) onImport(kind, file);
                }}
              />
              <Button
                size="sm"
                variant="secondary"
                disabled={importingModel || downloading || startingDownload}
                onClick={() => fileInputRef.current?.click()}
              >
                {importingModel ? '正在校验导入…' : '导入本地 GGUF…'}
              </Button>
            </>
          ) : null}
          {model?.running ? (
            <Button
              size="sm"
              variant="secondary"
              disabled={stoppingModel || startingModel}
              onClick={() => onStop(kind)}
            >
              {stoppingModel ? '正在停止…' : '停止模型'}
            </Button>
          ) : model?.downloaded ? (
            <Button
              size="sm"
              variant="primary"
              disabled={startingModel || startingDownload || importingModel || !status?.engine.available}
              onClick={() => onStart(kind)}
            >
              {startingModel ? '正在启动…' : model.runtimeError ? '重试启动' : '启动模型'}
            </Button>
          ) : model ? (
            <Button
              size="sm"
              variant="primary"
              disabled={startingDownload || downloading || importingModel}
              onClick={() => onDownload(kind)}
            >
              {startingDownload || downloading
                ? '正在下载…'
                : model.status === 'partial' || model.status === 'failed' || model.status === 'invalid'
                  ? '继续 / 重试下载'
                  : '下载模型'}
            </Button>
          ) : null}
        </div>
      </div>
      {!model ? (
        <p role="status" className="mt-2 text-meta text-ink-3">正在读取模型状态…</p>
      ) : (
        <div className="mt-2 space-y-1">
          {downloading ? (
            <>
              <ProgressBar
                aria-label="模型下载进度"
                className="w-full"
                minValue={0}
                maxValue={1}
                value={model.progress}
                size="sm"
                color="accent"
              >
                <ProgressBar.Track className="h-1.5 rounded-full bg-line">
                  <ProgressBar.Fill className="rounded-full bg-accent motion-reduce:transition-none" />
                </ProgressBar.Track>
              </ProgressBar>
              <p role="status" className="text-meta text-ink-3">
                下载中：{(model.downloadedBytes / (1024 * 1024)).toFixed(0)} / {(model.sizeBytes / (1024 * 1024)).toFixed(0)} MiB
              </p>
            </>
          ) : model.downloaded ? (
            <p role="status" className="text-meta text-ink-3">
              {model.running
                ? `已下载并校验，模型正在运行${model.port ? `（127.0.0.1:${model.port}）` : ''}。`
                : model.idleStopped
                  ? '已下载。长时间未使用，已自动释放内存，下次使用时会重新启动。'
                  : '已下载，首次使用时自动启动。'}
            </p>
          ) : model.status === 'partial' ? (
            <p role="status" className="text-meta text-ink-3">
              上次下载中断，可继续：{(model.downloadedBytes / (1024 * 1024)).toFixed(0)} / {(model.sizeBytes / (1024 * 1024)).toFixed(0)} MiB
            </p>
          ) : model.status === 'not_downloaded' ? (
            <p role="status" className="text-meta text-ink-3">
              尚未下载（约 {(model.sizeBytes / (1024 * 1024)).toFixed(0)} MiB）。
            </p>
          ) : model.status === 'invalid' ? (
            <p role="alert" className="text-meta text-red">模型文件校验失败。请重新下载或导入正确的 GGUF 文件，替换当前文件。</p>
          ) : model.error ? (
            <p role="alert" className="text-meta text-red">{authorErrorDetail(model.error)}</p>
          ) : null}
          {model.runtimeError ? (
            <p role="alert" className="text-meta text-red">本地模型启动失败：{authorErrorDetail(model.runtimeError)}</p>
          ) : null}
        </div>
      )}
      {status && !status.engine.available ? (
        <p className="mt-2 text-meta text-ink-3">{status.engine.message}</p>
      ) : null}
      {notice ? <p role="alert" className="mt-2 text-meta text-red">{notice}</p> : null}
    </section>
  );
}

const HF_MIRROR_PRESETS = [
  { label: '官方源 (huggingface.co)', value: 'https://huggingface.co' },
  { label: '国内镜像 (hf-mirror.com)', value: 'https://hf-mirror.com' },
];

const IDLE_TIMEOUT_OPTIONS = [
  { label: '不自动释放', value: 0 },
  { label: '5 分钟', value: 300 },
  { label: '15 分钟（默认）', value: 900 },
  { label: '30 分钟', value: 1800 },
  { label: '60 分钟', value: 3600 },
];

export function LocalRagRuntimeControls({
  status,
  saving = false,
  stoppingAll = false,
  notice = null,
  onSave,
  onStopAll,
}: {
  status: LocalRagModelsStatus | null;
  saving?: boolean;
  stoppingAll?: boolean;
  notice?: string | null;
  onSave: (patch: { hfEndpoint?: string; idleTimeoutSeconds?: number }) => void;
  onStopAll: () => void;
}) {
  const [mirrorUrl, setMirrorUrl] = useState(status?.engine.hfEndpoint || 'https://huggingface.co');
  const [idleSeconds, setIdleSeconds] = useState(status?.engine.idleTimeoutSeconds ?? 900);

  useEffect(() => {
    if (status?.engine.hfEndpoint) setMirrorUrl(status.engine.hfEndpoint);
    if (typeof status?.engine.idleTimeoutSeconds === 'number') setIdleSeconds(status.engine.idleTimeoutSeconds);
  }, [status?.engine.hfEndpoint, status?.engine.idleTimeoutSeconds]);

  if (!status) return null;
  const runningCount = status.engine.runningCount ?? (
    Number(status.models.embedding.running) + Number(status.models.reranker.running)
  );

  return (
    <section
      aria-label="本地模型运行设置"
      data-testid="local-rag-runtime-controls"
      className="space-y-3 rounded-card border border-line bg-inset p-3 text-meta"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-ui font-medium text-ink">模型下载与内存管理</span>
        <Button
          size="sm"
          variant="secondary"
          disabled={stoppingAll || runningCount === 0}
          onClick={onStopAll}
        >
          {stoppingAll ? '正在释放…' : `释放模型内存${runningCount > 0 ? `（运行中 ${runningCount}）` : ''}`}
        </Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 text-meta text-ink-2">
          <span>模型下载源（HTTPS）</span>
          <input
            aria-label="本地模型下载镜像源"
            className="min-h-8 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
            value={mirrorUrl}
            onChange={(event) => setMirrorUrl(event.target.value)}
            placeholder="https://huggingface.co"
          />
          <span className="flex flex-wrap gap-2">
            {HF_MIRROR_PRESETS.map((preset) => (
              <button
                key={preset.value}
                type="button"
                className="text-meta text-accent-ink underline underline-offset-4 hover:text-ink"
                onClick={() => setMirrorUrl(preset.value)}
              >
                {preset.label}
              </button>
            ))}
          </span>
        </label>
        <label className="grid gap-1 self-start text-meta text-ink-2">
          <span>空闲多久后释放内存</span>
          <select
            aria-label="本地模型空闲多久后释放内存"
            className="min-h-8 rounded-control border border-line-strong bg-surface px-2 text-ui text-ink"
            value={idleSeconds}
            onChange={(event) => setIdleSeconds(Number(event.target.value))}
          >
            {IDLE_TIMEOUT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          size="sm"
          variant="primary"
          disabled={saving}
          onClick={() => onSave({ hfEndpoint: mirrorUrl.trim(), idleTimeoutSeconds: idleSeconds })}
        >
          {saving ? '保存中…' : '保存运行设置'}
        </Button>
        {notice ? <p role="status" className="text-meta text-ink-2">{notice}</p> : null}
      </div>
    </section>
  );
}
