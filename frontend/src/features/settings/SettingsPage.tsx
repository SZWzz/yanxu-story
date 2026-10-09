import { type Ref, useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { Switch } from '../../components/ui/Switch';
import { SettingsPanel } from './SettingsPanel';
import { useLayoutStore } from '../../state/layout';
import { useThemeStore } from '../../state/theme';
import {
  runRetrievalTrial,
  type RetrievalTrial,
  cancelIndexJob,
  fetchAgenticRagModels,
  fetchAgenticRagSettings,
  fetchEmbeddingSettings,
  fetchIndexJob,
  fetchIndexStatus,
  fetchLocalRagModels,
  fetchRerankerSettings,
  fetchRetrievalSettings,
  fetchSemanticRoutingSettings,
  fetchStoryProject,
  requestIndexRefresh,
  runIndexJob,
  saveAgenticRagSettings,
  saveEmbeddingSettings,
  saveRerankerSettings,
  saveRetrievalSettings,
  saveSemanticRoutingSettings,
  saveStoryProject,
  startLocalRagModelDownload,
  startLocalRagModelService,
  stopLocalRagModelService,
  type AgenticRagSettings,
  type EmbeddingSettings,
  type IndexJob,
  type IndexPhase,
  type IndexStatus,
  type LocalRagModelKind,
  type LocalRagModelsStatus,
  type ModelMetadata,
  type RerankerSettings,
  type RetrievalSettings,
  type SemanticRoutingSettings,
  type StoryProject,
} from '../../services/retrieval';

/**
 * 设置页：从弹层改成一整块工作面，七组各修一件事。
 *
 * 三条不能糊的界线：
 * 1. 不发明后端没有的入口——`dockSide`（文稿栏左右互换）在当前 `state/layout.ts` 里
 *    根本不存在这个状态，所以这一格**灰着并说明原因**，而不是画一个点了没反应的开关；
 * 2. 密钥只写入、不回显：写入后输入框清空，看得到的只有「已配置」；
 * 3. 服务端的拒收原话要带出来（400/409），不能塌成一句「保存失败」。
 */

export type SettingsGroup =
  | 'connection'
  | 'retrieval'
  | 'embedding'
  | 'reranker'
  | 'agentic'
  | 'semantic'
  | 'project'
  | 'appearance';

const GROUPS: { id: SettingsGroup; label: string; hint: string }[] = [
  { id: 'connection', label: '连接', hint: '模型与连接' },
  { id: 'retrieval', label: '检索', hint: '检索策略' },
  { id: 'embedding', label: '向量', hint: '默认 / 高级 / API' },
  { id: 'reranker', label: '重排', hint: '默认 / 高级 / API' },
  { id: 'agentic', label: 'Agentic 检索', hint: '独立模型配置' },
  { id: 'semantic', label: '语义路由', hint: '规则优先 / Jev' },
  { id: 'project', label: '项目', hint: '名字与简介' },
  { id: 'appearance', label: '外观', hint: '主题与布局' },
];

type Load<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; value: T }
  | { kind: 'failed'; message: string };

/** 读一次、改一次、拒收原话带出来——五组共用的一小块状态机。 */
function useSettingsResource<T>(
  projectId: string,
  load: (projectId: string) => Promise<{ kind: 'ok'; settings: T } | { kind: 'unauthorized' } | { kind: 'failed'; detail: string }>,
) {
  const [state, setState] = useState<Load<T>>({ kind: 'loading' });
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const reload = useCallback(async () => {
    setState({ kind: 'loading' });
    const result = await load(projectId);
    if (result.kind === 'ok') setState({ kind: 'ready', value: result.settings });
    else if (result.kind === 'unauthorized') setState({ kind: 'failed', message: '需要登录。' });
    else setState({ kind: 'failed', message: result.detail });
  }, [projectId, load]);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { state, setState, notice, setNotice, saving, setSaving, reload };
}

type SaveOutcome<T> =
  | { kind: 'ok'; settings: T }
  | { kind: 'refused'; message: string; code: string }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

/** 一个写法的共同收尾：成功换上新值；拒收把服务端原话说到屏幕上。 */
function settleSave<T>(
  outcome: SaveOutcome<T>,
  setState: (state: Load<T>) => void,
  setNotice: (notice: string | null) => void,
  savedNote: string,
) {
  if (outcome.kind === 'ok') {
    setState({ kind: 'ready', value: outcome.settings });
    setNotice(savedNote);
    return;
  }
  if (outcome.kind === 'refused') {
    setNotice(`没有被收下（${outcome.code}）：${outcome.message}`);
    return;
  }
  setNotice(outcome.kind === 'unauthorized' ? '需要登录。' : '没有送达。');
}

function GroupFrame({
  title,
  description,
  notice,
  footer,
  children,
}: {
  title: string;
  description: string;
  notice: string | null;
  footer?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section aria-label={title} className="w-full text-ui">
      <h2 className="text-title font-semibold">{title}</h2>
      <p className="mt-1 text-ui text-ink-2">{description}</p>
      {notice ? <p role="status" data-testid="settings-group-notice" className="mt-2 text-ui text-ink-2">{notice}</p> : null}
      <div className="mt-3 space-y-3">{children}</div>
      {footer ? <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">{footer}</div> : null}
    </section>
  );
}

/**
 * 设置项的字段语法（设计规范 §11.08）：**标签在上（11 / ink-3）→ 控件 → 提示句在下（11 / ink-3）**。
 * 提示句原来夹在标签与控件之间，读起来像"这句属于标签"；放到控件下面它才是"这条设置的说明"。
 */
function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-meta text-ink-3">{label}</span>
      {children}
      {hint ? <span className="text-meta text-ink-3">{hint}</span> : null}
    </label>
  );
}

// 与全应用的输入语法一致：`field` 底 ＋ 36px 固定高 ＋ control 圆角，不画 1px 全描边
// （规范 §1.3 / §3.3）。原来这里是 `inset` 底 ＋ 描边 ＋ chip 圆角 ＋ 内容撑高。
const inputClass = 'h-9 w-full rounded-control bg-field px-2 text-ui text-ink';

const INDEX_PHASE_TEXT: Record<IndexPhase, string> = {
  missing: '还没建索引',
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

/**
 * 索引状态与刷新（SV07）。
 *
 * 打开这一组只读一次状态；刷新是作者点击后的显式动作（默认 changed，作者可选完整重建）。
 * 回执丢失时不宣告成功、也不自动重发：先按原 job_id 核对。异步结果一律绑定当前项目，
 * 切项目后旧响应直接丢弃。
 */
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
  return (
    <fieldset className="rounded-control border border-line p-3" data-testid="retrieval-index">
      <legend className="px-1 text-ui text-ink-2">索引</legend>
      {status === null ? (
        <p role="status" className="text-ui text-ink-3">读取索引状态中…</p>
      ) : (
        <dl className="space-y-1 text-ui" data-testid="retrieval-index-status">
          <div className="flex gap-2">
            <dt className="w-24 shrink-0 text-ink-3">加速</dt>
            <dd>{status.backend === 'sqlite-vec'
              ? '已启用本地加速'
              : `基础模式${status.backendReason ? `（${status.backendReason}）` : ''}`}</dd>
          </div>
          <div className="flex gap-2"><dt className="w-24 shrink-0 text-ink-3">状态</dt><dd>{INDEX_PHASE_TEXT[status.phase]}</dd></div>
          <div className="flex gap-2">
            <dt className="w-24 shrink-0 text-ink-3">覆盖</dt>
            <dd>{status.readyDocuments} 篇就绪 · {status.dirtyDocuments} 篇待刷新 · {status.chunkCount} 段 · {Math.round(status.coverage * 100)}%</dd>
          </div>
        </dl>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={busy} onClick={() => void refresh('changed')}>{busy ? '正在刷新…' : '刷新索引'}</Button>
        <Button size="sm" disabled={busy} onClick={() => void refresh('full')}>完整重建</Button>
        {jobActive && job ? <Button size="sm" disabled={busy} onClick={() => void cancelJob(job.jobId)}>取消刷新</Button> : null}
        {activeJobId ? <Button size="sm" disabled={busy} onClick={() => void checkJob(activeJobId)}>核对</Button> : null}
      </div>
      <p className="mt-2 text-meta text-ink-3">刷新走的是一次性任务队列；失败或结果未知不会自动重试，先核对原任务再决定下一步。</p>
      {job ? <p className="mt-1 text-ui text-ink-2">刷新任务：{INDEX_JOB_TEXT[job.status]}{job.errorCode ? `（${job.errorCode}）` : ''}</p> : null}
      {problem ? <p role="alert" className="mt-1 text-ui text-red">{problem}</p> : null}
    </fieldset>
  );
}

function RetrievalGroup({ projectId }: { projectId: string }) {
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<RetrievalSettings>(
    projectId,
    fetchRetrievalSettings,
  );
  const [trialQuery, setTrialQuery] = useState('她后来又回了一次城北驿站');
  const [trial, setTrial] = useState<RetrievalTrial | null>(null);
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
    setTrialError(result.kind === 'unauthorized' ? '需要登录。' : result.detail);
  };
  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">读取检索策略中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">检索策略读不到：{state.message}</p>;
  const value = state.value;
  const patch = (next: Parameters<typeof saveRetrievalSettings>[1]) => {
    setSaving(true);
    void saveRetrievalSettings(projectId, next).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存；下一回合就按新的走。');
    });
  };
  return (
    <GroupFrame
      title="检索策略"
      description="决定 agent 取稿前从手稿与故事资料里读回什么。改动即刻生效，下一回合就按新的走。"
      notice={notice}
    >
      <div className="flex items-center gap-2">
        <Switch checked={value.enabled} onChange={(checked) => patch({ enabled: checked })} label="启用检索" />
        <span className="text-meta text-ink-3">关掉后取稿不再读手稿与故事资料，重排与索引一并停用。</span>
      </div>
      <Row label="检索方式" hint="混合 = 词面 + 向量 + 图三条路，按下面三个权重合成一份排序。">
        <select
          aria-label="检索方式"
          className={inputClass}
          value={value.retrievalMode}
          onChange={(event) => patch({ retrievalMode: event.target.value })}
        >
          <option value="lexical">词面</option>
          <option value="hybrid">混合</option>
        </select>
      </Row>
      <Row label="单次返回条数" hint="范围 1–100，默认 20。">
        <input
          aria-label="单次返回条数"
          type="number"
          min={1}
          max={100}
          className={inputClass}
          value={value.maxResults}
          onChange={(event) => patch({ maxResults: Number(event.target.value) })}
        />
      </Row>
      <div className="flex items-center gap-2">
        <Switch
          checked={value.includeStoryData}
          onChange={(checked) => patch({ includeStoryData: checked })}
          label="把故事资料一起检索"
        />
        <span className="text-meta text-ink-3">除手稿外，把人物、地点、事实、故事线一并纳入取回。</span>
      </div>
      <fieldset className="rounded-control border border-line p-3">
        <legend className="px-1 text-ui text-ink-2">三路权重</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {(['lexical', 'dense', 'graph'] as const).map((key) => (
            <Row key={key} label={key === 'lexical' ? '词面 lexical' : key === 'dense' ? '向量 dense' : '图 graph'}>
              <input
                aria-label={`权重 ${key}`}
                type="number"
                step="0.05"
                min={0}
                className={inputClass}
                value={value.weights[key]}
                onChange={(event) => {
                  const weights = { ...value.weights, [key]: Number(event.target.value) };
                  patch({
                    lexicalWeight: weights.lexical,
                    denseWeight: weights.dense,
                    graphWeight: weights.graph,
                  });
                }}
              />
            </Row>
          ))}
        </div>
        <p className="mt-2 text-meta text-ink-3">
          这三个数是相对权重：不要求和为 1，但必须非负、不能全为 0（全 0 服务端拒收）。
        </p>
      </fieldset>
      <p className="text-meta text-ink-3">
        索引范围 {value.indexScope || '未报'} · 中文分词{value.cjkSupport ? '已启用' : '未启用'}
      </p>

      {/* 检索试跑（Figma 210）：权重和方式靠这个调，不靠猜。 */}
      <fieldset className="rounded-control border border-line p-3" data-testid="retrieval-trial">
        <legend className="px-1 text-ui text-ink-2">检索试跑</legend>
        <p className="text-meta text-ink-3">拿一句话试一次，看现在的设置到底取回了什么。</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            aria-label="试跑用的一句话"
            value={trialQuery}
            onChange={(event) => setTrialQuery(event.target.value)}
            placeholder="她后来又回了一次城北驿站"
            className={inputClass + ' min-w-0 flex-1'}
          />
          <Button
            size="sm"
            disabled={trialBusy || trialQuery.trim() === ''}
            onClick={() => void runTrial()}
          >
            {trialBusy ? '正在试跑…' : '试跑'}
          </Button>
        </div>
        {trialError ? <p role="alert" className="mt-2 text-ui text-red">试跑读不到：{trialError}</p> : null}
        {trial ? (
          <dl className="mt-2 space-y-1 text-ui" data-testid="retrieval-trial-result">
            <div className="flex gap-2"><dt className="w-24 shrink-0 text-ink-3">方式</dt><dd>{trial.retrievalMode}</dd></div>
            <div className="flex gap-2"><dt className="w-24 shrink-0 text-ink-3">索引</dt><dd>{trial.index.chunkCount} 段</dd></div>
            <div className="flex gap-2"><dt className="w-24 shrink-0 text-ink-3">重排</dt><dd>{trial.reranker.status === 'applied' ? '已应用' : trial.reranker.status}</dd></div>
            <div className="flex gap-2">
              <dt className="w-24 shrink-0 text-ink-3">手稿</dt>
              <dd>{trial.manuscripts.count} 条{trial.manuscripts.sample ? ` · 「${trial.manuscripts.sample.slice(0, 24)}」` : ''}</dd>
            </div>
            <div className="flex gap-2">
              <dt className="w-24 shrink-0 text-ink-3">故事资料</dt>
              <dd>{trial.storyRecords.count} 条{trial.storyRecords.samples.length ? ` · ${trial.storyRecords.samples.join(' · ')}` : ''}</dd>
            </div>
            <div className="flex gap-2">
              <dt className="w-24 shrink-0 text-ink-3">图</dt>
              <dd>{trial.graphRecords.count} 条{trial.graphRecords.samples.length ? ` · ${trial.graphRecords.samples.join(' · ')}` : ''}</dd>
            </div>
          </dl>
        ) : null}
      </fieldset>
      <IndexPanel projectId={projectId} />
      {saving ? <p role="status" className="text-ui text-ink-3">正在保存…</p> : null}
    </GroupFrame>
  );
}

function LocalRagModelManagerCard({
  kind,
  status,
  startingDownload,
  startingModel,
  stoppingModel,
  notice,
  onDownload,
  onStart,
  onStop,
}: {
  kind: LocalRagModelKind;
  status: LocalRagModelsStatus | null;
  startingDownload: boolean;
  startingModel: boolean;
  stoppingModel: boolean;
  notice: string | null;
  onDownload: (kind: LocalRagModelKind) => void;
  onStart: (kind: LocalRagModelKind) => void;
  onStop: (kind: LocalRagModelKind) => void;
}) {
  const model = status?.models[kind];
  const downloading = model?.status === 'downloading';
  return (
    <section
      aria-label={kind === 'embedding' ? '本地向量模型控制' : '本地重排模型控制'}
      className="rounded-card bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-ui font-medium">{kind === 'embedding' ? 'Qwen3 向量模型' : 'Qwen3 重排模型'}</p>
          <p className="mt-1 text-meta text-ink-3">仅当前选择“本地”来源时使用；模型不会自动下载。</p>
        </div>
        <div className="flex shrink-0 gap-2">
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
              disabled={startingModel || startingDownload || !status?.engine.available}
              onClick={() => onStart(kind)}
            >
              {startingModel ? '正在启动…' : model.runtimeError ? '重试启动' : '启动模型'}
            </Button>
          ) : model ? (
            <Button
              size="sm"
              variant="primary"
              disabled={startingDownload || downloading}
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
              <progress
                aria-label="模型下载进度"
                className="h-1.5 w-full accent-accent"
                max={1}
                value={model.progress}
              />
              <p role="status" className="text-meta text-ink-3">
                下载中：{(model.downloadedBytes / (1024 * 1024)).toFixed(0)} / {(model.sizeBytes / (1024 * 1024)).toFixed(0)} MiB
              </p>
            </>
          ) : model.downloaded ? (
            <p role="status" className="text-meta text-ink-3">
              {model.running
                ? '已下载并校验；本机推理服务正在运行。点击“停止”后，下次实际使用时会自动重新启动。'
                : '文件已下载；可手动启动，也会在首次使用时按需启动本机推理服务。'}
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
            <p role="alert" className="text-meta text-red">已有模型文件与清单不符；重新下载会替换这个不完整文件。</p>
          ) : model.error ? (
            <p role="alert" className="text-meta text-red">{model.error}</p>
          ) : null}
          {model.runtimeError ? (
            <p role="alert" className="text-meta text-red">推理服务启动失败：{model.runtimeError}</p>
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

function ProviderGroup({
  projectId,
  kind,
  onDirtyChange,
  discardToken,
}: {
  projectId: string;
  kind: 'embedding' | 'reranker';
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
}) {
  const loader = kind === 'embedding' ? fetchEmbeddingSettings : fetchRerankerSettings;
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<EmbeddingSettings | RerankerSettings>(
    projectId,
    loader,
  );
  const [apiKey, setApiKey] = useState('');
  const [localModels, setLocalModels] = useState<LocalRagModelsStatus | null>(null);
  const [localModelNotice, setLocalModelNotice] = useState<string | null>(null);
  const [startingDownload, setStartingDownload] = useState(false);
  const [startingModel, setStartingModel] = useState(false);
  const [stoppingModel, setStoppingModel] = useState(false);
  const shouldPollLocalModels = state.kind === 'ready';
  const refreshLocalModels = useCallback(async () => {
    const result = await fetchLocalRagModels();
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `读取下载状态失败：${result.detail}`);
    }
  }, []);
  useEffect(() => {
    if (!shouldPollLocalModels) return;
    void refreshLocalModels();
    const timer = window.setInterval(() => void refreshLocalModels(), 1200);
    return () => window.clearInterval(timer);
  }, [refreshLocalModels, shouldPollLocalModels]);
  const downloadModel = async (modelKind: LocalRagModelKind) => {
    setStartingDownload(true);
    const result = await startLocalRagModelDownload(modelKind);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `无法开始下载：${result.detail}`);
    }
    setStartingDownload(false);
  };
  const startModel = async (modelKind: LocalRagModelKind) => {
    setStartingModel(true);
    const result = await startLocalRagModelService(modelKind);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `无法启动本机模型：${result.detail}`);
    }
    setStartingModel(false);
  };
  const stopModel = async (modelKind: LocalRagModelKind) => {
    setStoppingModel(true);
    const result = await stopLocalRagModelService(modelKind);
    if (result.kind === 'ok') {
      setLocalModels(result.status);
      setLocalModelNotice(null);
    } else {
      setLocalModelNotice(result.kind === 'unauthorized' ? '需要登录。' : `无法停止本机模型：${result.detail}`);
    }
    setStoppingModel(false);
  };
  // 输入框里打了字但还没保存出去，就是「有未保存的改动」——它决定切项目时会不会被拦。
  const typedKey = apiKey.trim() !== '';
  useEffect(() => {
    onDirtyChange?.(typedKey);
  }, [typedKey, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined) return;
    setApiKey('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);
  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">读取中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">读不到：{state.message}</p>;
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
      title={kind === 'embedding' ? '向量' : '重排'}
      description={
        kind === 'embedding'
          ? '向量和重排分别选择“默认、高级或 API”，组合互不限制。此处设置向量来源。'
          : '向量和重排分别选择“默认、高级或 API”，组合互不限制。此处设置重排来源。'
      }
      notice={notice}
    >
      <Row label="模型来源">
        <SegmentedControl
          ariaLabel={kind === 'embedding' ? '向量来源' : '重排来源'}
          options={['builtin-local', 'local-qwen3', 'remote'] as const}
          value={value.provider === 'builtin-local' ? 'builtin-local' : isLocalAdvanced ? 'local-qwen3' : 'remote'}
          labels={{ 'builtin-local': '默认', 'local-qwen3': '高级', remote: 'API' }}
          onChange={(nextProvider) => save({ provider: nextProvider === 'remote' ? 'openai-compatible' : nextProvider })}
        />
      </Row>
      <p className="text-meta text-ink-3">
        选择来源后会自动保存并立即生效；向量与重排独立设置，每项一次只使用一种来源。高级使用本机 Qwen3 INT4 模型，例如高级向量可以搭配 API 重排。
      </p>
      {isBuiltin ? (
        <>
          <dl className="space-y-1 text-ui">
            <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">模型</dt><dd>{value.model}</dd></div>
            <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">Base URL</dt><dd>（空）</dd></div>
            {kind === 'embedding' && 'dimensions' in value ? (
              <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">维度</dt><dd>{value.dimensions ?? '—'}</dd></div>
            ) : null}
          </dl>
          <p className="text-meta text-ink-3">
            此处的默认模型只在本机处理，不联网也不需要密钥；另一项若选择 API，仍会按该项设置发送输入。
          </p>
          <p className="text-meta text-ink-3">密钥：不需要密钥。</p>
        </>
      ) : isLocalAdvanced ? (
        <>
          <Row label="模型">
            <input
              aria-label={`${kind} model`}
              className={inputClass}
              value={`${value.model} · GGUF Q4_K_M (INT4)`}
              readOnly
            />
          </Row>
          <Row label="超时（秒）" hint="范围 1–120。首次加载模型可能需要更长时间。">
            <input
              aria-label={`${kind} timeout`}
              type="number"
              min={1}
              max={120}
              className={inputClass}
              defaultValue={value.timeoutSeconds}
              onBlur={(event) => {
                const next = Number(event.target.value);
                if (next !== value.timeoutSeconds) save({ timeoutSeconds: next });
              }}
            />
          </Row>
          <p className="text-meta text-ink-3">
            {kind === 'embedding'
              ? '此处的向量在本机生成；若重排选择 API，候选片段仍会发送给重排 API。'
              : '此处的重排在本机完成；若向量选择 API，文稿分段和查询仍会发送给向量 API。'}
            {' '}本机推理不需要 API Key；本机高级模型可以在下方单独下载、启动或停止。
          </p>
        </>
      ) : (
        <>
          <Row label="Base URL">
            <input
              aria-label={`${kind} base url`}
              className={inputClass}
              defaultValue={value.baseUrl}
              onBlur={(event) => {
                if (event.target.value !== value.baseUrl) save({ baseUrl: event.target.value });
              }}
            />
          </Row>
          <Row label="模型">
            <input
              aria-label={`${kind} model`}
              className={inputClass}
              defaultValue={value.model}
              onBlur={(event) => {
                if (event.target.value !== value.model) save({ model: event.target.value });
              }}
            />
          </Row>
          <Row label={`API Key（${value.hasApiKey ? '已配置' : '未配置'}；写入后不再回显）`}>
            <input
              type="password"
              autoComplete="off"
              aria-label={`${kind} api key`}
              className={inputClass}
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              onBlur={() => {
                if (apiKey) {
                  save({ apiKey });
                }
              }}
            />
          </Row>
          <Row label="超时（秒）" hint="范围 1–120。">
            <input
              aria-label={`${kind} timeout`}
              type="number"
              min={1}
              max={120}
              className={inputClass}
              defaultValue={value.timeoutSeconds}
              onBlur={(event) => {
                const next = Number(event.target.value);
                if (next !== value.timeoutSeconds) save({ timeoutSeconds: next });
              }}
            />
          </Row>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-ui text-ink-3">
              密钥只活在服务端进程内存里（secret_storage = {value.secretStorage}），重启后要重填。
            </span>
            {value.hasApiKey ? (
              <Button size="sm" variant="secondary" disabled={saving} onClick={() => save({ clearApiKey: true })}>
                清除密钥
              </Button>
            ) : null}
          </div>
          <p className="text-meta text-ink-3">
            {kind === 'embedding'
              ? 'API 向量会把文稿分段发送给远程服务建索引，并在查询时发送问题文本。'
              : 'API 重排会把候选标题和片段发送给远程服务。'}
            {' '}使用 OpenAI-compatible {kind === 'embedding' ? '/embeddings' : '/rerank'} 请求；推理时需要此项自己的 API Key。
          </p>
        </>
      )}
      {isLocalAdvanced ? (
        <LocalRagModelManagerCard
          kind={kind}
          status={localModels}
          startingDownload={startingDownload}
          startingModel={startingModel}
          stoppingModel={stoppingModel}
          notice={localModelNotice}
          onDownload={(modelKind) => void downloadModel(modelKind)}
          onStart={(modelKind) => void startModel(modelKind)}
          onStop={(modelKind) => void stopModel(modelKind)}
        />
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
  onDirtyChange,
  discardToken,
}: {
  projectId: string;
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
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
    if (!readyValue || readyValue.provider === 'offline' || readyValue.provider === 'fake' || !readyValue.baseUrl || !readyValue.model) {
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
    readyValue?.contextWindowSource, readyValue?.maxOutputTokens, readyValue?.model, readyValue?.provider]);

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
      description="另一套独立的模型配置：agent 自己多轮检索时用它，和「模型与连接」不是同一个东西。"
      notice={notice}
    >
      <div className="flex items-center gap-2">
        <Switch checked={value.enabled} onChange={(checked) => save({ enabled: checked })} label="启用 Agentic 检索" />
        <span className="text-meta text-ink-3">关着时这一组完全不参与取稿。</span>
      </div>
      <Row label="Provider">
        <input
          aria-label="agentic provider"
          className={inputClass}
          defaultValue={value.provider}
          onBlur={(event) => {
            if (event.target.value !== value.provider) save({ provider: event.target.value });
          }}
        />
      </Row>
      <Row label="Base URL" hint="provider = offline 时为空">
        <input
          aria-label="agentic base url"
          className={inputClass}
          defaultValue={value.baseUrl}
          onBlur={(event) => {
            if (event.target.value !== value.baseUrl) save({ baseUrl: event.target.value });
          }}
        />
      </Row>
      <Row label="模型" hint="远程 provider 必填">
        <input
          aria-label="agentic model"
          className={inputClass}
          defaultValue={value.model}
          onBlur={(event) => {
            if (event.target.value !== value.model) save({ model: event.target.value });
          }}
        />
      </Row>
      {reasoningEffortOptions.length > 1 ? (
        <Row label={reasoningControlLabel}>
          <select
            aria-label={isBinaryThinkingMode ? 'agentic thinking mode' : 'agentic reasoning effort'}
            className={inputClass}
            value={value.reasoningEffort}
            disabled={saving}
            onChange={(event) => {
              if (event.target.value !== value.reasoningEffort) {
                save({ reasoningEffort: event.target.value });
              }
            }}
          >
            {reasoningEffortOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </Row>
      ) : null}
      <Row label={`API Key（${value.hasApiKey ? '已配置' : '未配置'}；写入后不再回显）`}>
        <input
          type="password"
          autoComplete="off"
          aria-label="agentic api key"
          className={inputClass}
          value={apiKey}
          onChange={(event) => setApiKey(event.target.value)}
          onBlur={() => {
            if (apiKey) save({ apiKey });
          }}
        />
      </Row>
      <Row label="超时（秒）">
        <input
          aria-label="agentic timeout"
          type="number"
          min={1}
          max={120}
          className={inputClass}
          defaultValue={value.timeoutSeconds}
          onBlur={(event) => {
            const next = Number(event.target.value);
            if (next !== value.timeoutSeconds) save({ timeoutSeconds: next });
          }}
        />
      </Row>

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
          <div className="flex min-w-0 flex-col gap-2 sm:col-span-2">
            <label htmlFor="agentic-context-window" className="text-ink-3">上下文窗口</label>
            <span className="text-ink" data-testid="agentic-context-window-source">
              {contextWindowOverride !== '' && hasValidContextWindowOverride
                ? modelMetadataSourceLabel('manual')
                : automaticContextWindow !== null
                  ? modelMetadataSourceLabel(automaticContextSource)
                  : '服务商尚未提供此模型的上下文长度'}
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <input
                id="agentic-context-window"
                aria-label="agentic context window override"
                type="number"
                min="1"
                step="1"
                inputMode="numeric"
                className={`${inputClass} sm:max-w-sm`}
                value={contextWindowInputValue}
                placeholder={automaticContextWindow !== null ? undefined : '服务商未提供默认值'}
                aria-invalid={invalidContextWindowOverride}
                onChange={(event) => setContextWindowOverride(event.target.value)}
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
              {contextWindowOverride !== '' || value.contextWindowSource === 'manual' ? (
                <Button
                  className="h-8 rounded-control! bg-field px-3 shadow-none hover:bg-hover"
                  size="sm"
                  variant="quiet"
                  disabled={saving}
                  data-action="restore-agentic-context"
                  onClick={restoreAutomaticContextWindow}
                >
                  {automaticContextWindow !== null ? '恢复模型默认' : '清除手动值'}
                </Button>
              ) : null}
            </div>
            <span className={invalidContextWindowOverride ? 'text-meta text-orange' : 'text-meta text-ink-3'}>
              {invalidContextWindowOverride
                ? '请输入正整数令牌数。'
              : '优先读取服务商模型清单；智谱已公布的规格使用官网数据，其它缺项再由 models.dev 补充。修改后保存为手动覆盖。'}
            </span>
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
  const contextWindowTokens = value?.model === model
    ? value.contextWindowTokens
    : model.toLowerCase().includes('jev') ? 32_768 : null;
  const contextWindowLabel = contextWindowTokens === null
    ? '当前模型上下文规格未知。'
    : `Jev 上下文窗口 ${contextWindowTokens === 32_768 ? '32K（32,768 tokens）' : `${contextWindowTokens.toLocaleString()} tokens`}。`;
  const storedCredential = value?.providerCredentials[provider];
  const providerHasKey = storedCredential?.hasApiKey === true
    || (value?.provider === provider && value?.hasApiKey === true);
  const effectiveRoutingMode = value?.configuredToolRoutingMode === 'off'
    || (value?.toolRoutingModeExplicit && value.configuredToolRoutingMode === 'shadow')
    ? value.configuredToolRoutingMode
    : providerHasKey || apiKey.trim() !== ''
      ? 'routed'
      : value?.configuredToolRoutingMode ?? 'shadow';
  const parsedTimeout = Number(timeoutSeconds);
  const validTimeout = Number.isFinite(parsedTimeout) && parsedTimeout >= 1 && parsedTimeout <= 30;
  const dirty = value !== null && (
    strategy !== value.strategy
    || provider !== value.provider
    || model.trim() !== value.model
    || parsedTimeout !== value.timeoutSeconds
    || apiKey.trim() !== ''
    || clearApiKey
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
    if (!validTimeout || !model.trim()) return;
    setSaving(true);
    void saveSemanticRoutingSettings(projectId, {
      strategy,
      provider,
      model: model.trim(),
      timeoutSeconds: parsedTimeout,
      ...(provider === 'typesafe' && apiKey.trim() ? { apiKey: apiKey.trim() } : {}),
      ...(provider === 'typesafe' && clearApiKey ? { clearApiKey: true } : {}),
    }).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存；下一回合生效。');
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
      description="可完全使用规则，也可让 Jev 协助选择安全的读取路由。模型只选路，不获得资料写入、提案采纳、审批或命令执行权限。"
      notice={notice}
    >
      <Row label="路由模式" hint="纯规则：只按确定性规则路由，不调用语义模型；规则优先：规则未识别时才询问 Jev；决策模型优先：先询问 Jev，低置信度时回退到规则。">
        <SegmentedControl
          ariaLabel="语义路由模式"
          options={['纯规则', '规则优先', '决策模型优先']}
          value={strategy === 'rules_only' ? '纯规则' : strategy === 'decision_first' ? '决策模型优先' : '规则优先'}
          onChange={(choice) => setStrategy(
            choice === '纯规则' ? 'rules_only' : choice === '决策模型优先' ? 'decision_first' : 'rules_first',
          )}
        />
      </Row>
      <Row label="语义模型提供商">
        <select
          aria-label="语义模型提供商"
          className={inputClass}
          value={provider}
          disabled={saving}
          onChange={(event) => changeProvider(event.target.value as SemanticRoutingSettings['provider'])}
        >
          <option value="typesafe">TypeSafe</option>
          <option value="command-code">CommandCode</option>
        </select>
      </Row>
      <Row label="模型" hint={`TypeSafe 默认 jev-latest；CommandCode 默认 typesafe/jev。${contextWindowLabel}`}>
        <input
          aria-label="语义路由模型"
          className={inputClass}
          value={model}
          disabled={saving}
          onChange={(event) => setModel(event.target.value)}
        />
      </Row>
      {provider === 'typesafe' ? (
        <div className="flex flex-col gap-1">
          <label htmlFor="semantic-typesafe-api-key" className="text-meta text-ink-3">
            TypeSafe API Key（{providerHasKey ? '已配置' : '未配置'}；写入后不再回显）
          </label>
          <input
            id="semantic-typesafe-api-key"
            type="password"
            autoComplete="off"
            aria-label="TypeSafe API Key"
            className={inputClass}
            value={apiKey}
            disabled={saving}
            placeholder={providerHasKey ? '已配置；输入新密钥以替换' : '请输入 TypeSafe API Key'}
            onChange={(event) => {
              setApiKey(event.target.value);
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
            <span className="text-ui text-ink-2">CommandCode API Key</span>
            <span role="status" className="text-meta text-ink-3">
              {providerHasKey ? '已配置，将复用模型与连接中的密钥。' : '未配置；请先在模型与连接中保存密钥。'}
            </span>
            <Button size="sm" variant="quiet" onClick={onOpenConnection}>打开模型与连接</Button>
          </div>
          <p className="text-meta text-ink-3">这里不收集或另存 CommandCode 密钥；Agent 运行时直接读取现有凭据。</p>
        </div>
      )}
      <Row label="决策超时（秒）" hint="1–30 秒；超时或回答不确定时继续使用规则结果。">
        <input
          aria-label="语义路由超时"
          type="number"
          min={1}
          max={30}
          step={1}
          className={inputClass}
          value={timeoutSeconds}
          aria-invalid={!validTimeout}
          disabled={saving}
          onChange={(event) => setTimeoutSeconds(event.target.value)}
        />
      </Row>
      <div className="rounded-control border border-line p-3 text-meta text-ink-3">
        <p>
          {strategy === 'rules_only'
            ? '纯规则模式已启用：只按确定性规则筛选工具能力，不调用语义模型。'
            : effectiveRoutingMode === 'routed'
            ? '当前 Agent 已使用工具路由。'
            : effectiveRoutingMode === 'off'
              ? '当前 Agent 工具路由已关闭，语义模型不会被调用。'
              : value?.toolRoutingModeExplicit
                ? '当前 Agent 明确设置为影子路由；语义模型不会改变工具暴露，也不会发起远程请求。'
                : '保存可用的语义模型密钥后，会启用安全工具路由；没有密钥时不会发起远程请求。'}
        </p>
        <p className="mt-1">启用语义模型时，请求只发送当前消息（去掉引用和代码后的有界文本），不发送小说上下文或对话历史；规则优先命中规则时不消耗模型请求。</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!dirty || saving || !model.trim() || !validTimeout} onClick={save}>
          {saving ? '正在保存…' : '保存语义路由设置'}
        </Button>
        {!validTimeout ? <span role="alert" className="text-meta text-orange">超时需在 1–30 秒之间。</span> : null}
      </div>
    </GroupFrame>
  );
}

/** `project` 与其它几组的 `settings` 只差一个字段名；在这里拉平，不让调用处各写一遍。 */
const loadProject = (projectId: string) =>
  fetchStoryProject(projectId).then((result) =>
    result.kind === 'ok' ? { kind: 'ok' as const, settings: result.project } : result,
  );

function ProjectGroup({
  projectId,
  onDirtyChange,
  discardToken,
}: {
  projectId: string;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
}) {
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<StoryProject>(
    projectId,
    loadProject,
  );
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  useEffect(() => {
    if (state.kind === 'ready') {
      setName(state.value.name);
      setDescription(state.value.description);
    }
  }, [state]);
  // 脏判定要在 early return 之前算完（hooks 不能被条件语句夹住）。
  const dirty = state.kind === 'ready' && (name !== state.value.name || description !== state.value.description);
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined || state.kind !== 'ready') return;
    setName(state.value.name);
    setDescription(state.value.description);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);
  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">读取项目中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">项目读不到：{state.message}</p>;
  const value = state.value;
  const save = () => {
    setSaving(true);
    void saveStoryProject(projectId, { name, description }).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存。');
    });
  };
  return (
    <GroupFrame
      title="项目"
      description="名字与简介存在项目库里；项目 id 只读，用来对应磁盘上的目录。"
      notice={notice}
    >
      <Row label="名字" hint="作者在轨道顶部看到的就是它。">
        <input aria-label="项目名字" className={inputClass} value={name} onChange={(event) => setName(event.target.value)} />
      </Row>
      <Row label="简介">
        <input
          aria-label="项目简介"
          className={inputClass}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </Row>
      <div className="flex gap-2 text-ui">
        <span className="w-28 shrink-0 text-ink-3">项目 id</span>
        <span>{value.id}{value.isImplicit ? '（还没命名）' : ''}</span>
      </div>
      <div className="flex items-center gap-2">
        <Button size="sm" disabled={!dirty || saving || name.trim() === ''} onClick={save}>
          {saving ? '正在保存…' : '保存'}
        </Button>
      </div>
    </GroupFrame>
  );
}

function AppearanceGroup() {
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const sidebarCollapsed = useLayoutStore((state) => state.sidebarCollapsed);
  const setSidebarCollapsed = useLayoutStore((state) => state.setSidebarCollapsed);
  const dockWidthPx = useLayoutStore((state) => state.dockWidthPx);
  const setDockWidth = useLayoutStore((state) => state.setDockWidth);
  const dockSide = useLayoutStore((state) => state.dockSide);
  const setDockSide = useLayoutStore((state) => state.setDockSide);
  return (
    <GroupFrame
      title="外观"
      description="这四项都跟着项目存在本地，不经过服务端。"
      notice={null}
    >
      <div className="flex items-center gap-2" data-testid="theme-row">
        <span className="w-28 shrink-0 text-ui text-ink-2">主题</span>
        <SegmentedControl
          ariaLabel="主题"
          options={['浅色', '深色', '跟随系统']}
          value={theme === 'dark' ? '深色' : theme === 'system' ? '跟随系统' : '浅色'}
          onChange={(label) => setTheme(label === '深色' ? 'dark' : label === '跟随系统' ? 'system' : 'light')}
        />
      </div>
      <div className="flex items-center gap-2">
        <Switch checked={sidebarCollapsed} onChange={setSidebarCollapsed} label="侧栏默认折叠" />
        <span>侧栏默认折叠</span>
      </div>
      <Row label="文稿栏宽度" hint="现在也能靠拖分隔条改。">
        <input
          aria-label="文稿栏宽度"
          type="number"
          min={260}
          max={900}
          className={inputClass}
          value={dockWidthPx}
          onChange={(event) => setDockWidth(Number(event.target.value))}
        />
      </Row>
      <div className="flex items-center gap-2" data-testid="dock-side-row">
        <span className="w-28 shrink-0 text-ui text-ink-2">左右互换</span>
        <SegmentedControl
          ariaLabel="文稿栏停靠方向"
          options={['left', 'right'] as const}
          value={dockSide}
          labels={{ left: '写作区在左', right: '写作区在右' }}
          onChange={(side) => setDockSide(side)}
        />
        <span className="text-meta text-ink-3">对应 `state/layout.ts` 的 dockSide：写作区在左还是在右，跟项目存本地。</span>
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
  const [group, setGroup] = useState<SettingsGroup>('connection');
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

  const groupContent = group === 'connection' ? (
    <SettingsPanel projectId={projectId} onClose={onClose} />
  ) : group === 'retrieval' ? (
    <RetrievalGroup projectId={projectId} />
  ) : group === 'embedding' ? (
    <ProviderGroup
      projectId={projectId}
      kind="embedding"
      onDirtyChange={(dirty) => reportDirty('embedding', dirty)}
      discardToken={discardToken}
    />
  ) : group === 'reranker' ? (
    <ProviderGroup
      projectId={projectId}
      kind="reranker"
      onDirtyChange={(dirty) => reportDirty('reranker', dirty)}
      discardToken={discardToken}
    />
  ) : group === 'agentic' ? (
    <AgenticGroup
      projectId={projectId}
      onDirtyChange={(dirty) => reportDirty('agentic', dirty)}
      discardToken={discardToken}
    />
  ) : group === 'semantic' ? (
    <SemanticRoutingGroup
      projectId={projectId}
      onDirtyChange={(dirty) => reportDirty('semantic', dirty)}
      discardToken={discardToken}
      onOpenConnection={() => setGroup('connection')}
    />
  ) : group === 'project' ? (
    <ProjectGroup
      projectId={projectId}
      onDirtyChange={(dirty) => reportDirty('project', dirty)}
      discardToken={discardToken}
    />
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
      className="@container flex h-full min-h-0 w-full min-w-0 flex-col gap-4 overflow-hidden rounded-window bg-page-v2 p-3 text-ui shadow-figma-workspace md:p-5"
    >
      <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-2">
        <h1 className="text-display font-semibold">设置</h1>
        <Button className="ml-auto h-8 shrink-0 rounded-control! bg-field px-3.5 text-ui text-ink-2 shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={onClose}>
          返回工作区
        </Button>
      </header>
      <div className="flex min-h-0 flex-1 flex-col gap-4 @3xl:flex-row @3xl:gap-6">
        <label className="flex h-9 shrink-0 items-center gap-2 rounded-control bg-surface px-3 text-meta text-ink-3 @3xl:hidden">
          分组
          <select
            aria-label="设置分组"
            className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none"
            value={group}
            onChange={(event) => setGroup(event.target.value as SettingsGroup)}
          >
            {GROUPS.map((row) => <option key={row.id} value={row.id}>{row.label}</option>)}
          </select>
        </label>
        <nav aria-label="设置分组" className="hidden shrink-0 space-y-1 overflow-y-auto @3xl:block @3xl:w-[220px]">
          {GROUPS.map((row) => (
            <button
              key={row.id}
              type="button"
              aria-label={row.label}
              aria-pressed={group === row.id}
              onClick={() => setGroup(row.id)}
              className={
                'flex h-12 w-full flex-col justify-center gap-1 rounded-control border-l-2 px-2.5 py-1.5 text-left ' +
                (group === row.id
                  ? 'border-accent bg-surface text-ink'
                  : 'border-transparent text-ink-2 hover:bg-hover hover:text-ink')
              }
            >
              <span className="block text-ui font-medium">{row.label}</span>
              <span className="block text-meta text-ink-3">{row.hint}</span>
            </button>
          ))}
        </nav>
        <div className="min-h-0 min-w-0 flex-1 overflow-auto">
          <div className="w-full max-w-[892px] rounded-card bg-surface p-4 shadow-card md:p-6">
            {groupContent}
          </div>
        </div>
      </div>
    </section>
  );
}
