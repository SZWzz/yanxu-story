import { type Ref, useCallback, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { Switch } from '../../components/ui/Switch';
import { SettingsPanel } from './SettingsPanel';
import { useLayoutStore } from '../../state/layout';
import { useThemeStore } from '../../state/theme';
import {
  runRetrievalTrial,
  type RetrievalTrial,
  fetchAgenticRagSettings,
  fetchEmbeddingSettings,
  fetchRerankerSettings,
  fetchRetrievalSettings,
  fetchStoryProject,
  saveAgenticRagSettings,
  saveEmbeddingSettings,
  saveRerankerSettings,
  saveRetrievalSettings,
  saveStoryProject,
  type AgenticRagSettings,
  type EmbeddingSettings,
  type RerankerSettings,
  type RetrievalSettings,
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
  | 'project'
  | 'appearance';

const GROUPS: { id: SettingsGroup; label: string; hint: string }[] = [
  { id: 'connection', label: '连接', hint: '模型与连接' },
  { id: 'retrieval', label: '检索', hint: '检索策略' },
  { id: 'embedding', label: '向量', hint: '内置 / 远程' },
  { id: 'reranker', label: '重排', hint: '内置 / 远程' },
  { id: 'agentic', label: 'Agentic 检索', hint: '独立模型配置' },
  { id: 'project', label: '项目', hint: '名字与简介' },
  { id: 'appearance', label: '外观', hint: '主题与布局' },
];

const WIDE_MODEL_GROUPS = GROUPS.filter((row) => row.id !== 'project' && row.id !== 'appearance');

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
    <section aria-label={title} className="max-w-[760px] text-[13px]">
      <h2 className="text-[15px] font-semibold">{title}</h2>
      <p className="mt-1 text-[12px] text-ink-2">{description}</p>
      {notice ? <p role="status" data-testid="settings-group-notice" className="mt-2 text-[12px] text-ink-2">{notice}</p> : null}
      <div className="mt-3 space-y-3">{children}</div>
      {footer ? <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">{footer}</div> : null}
    </section>
  );
}

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-ink-2">{label}</span>
      {hint ? <span className="text-[11px] text-ink-3">{hint}</span> : null}
      {children}
    </label>
  );
}

const inputClass = 'rounded border border-line bg-inset px-2 py-1 text-ink';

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
  if (state.kind === 'loading') return <p role="status" className="text-[12px] text-ink-3">读取检索策略中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-[12px] text-red">检索策略读不到：{state.message}</p>;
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
        <span className="text-[11px] text-ink-3">关掉后取稿不再读手稿与故事资料，重排与索引一并停用。</span>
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
        <span className="text-[11px] text-ink-3">除手稿外，把人物、地点、事实、故事线一并纳入取回。</span>
      </div>
      <fieldset className="rounded-control border border-line p-3">
        <legend className="px-1 text-[12px] text-ink-2">三路权重</legend>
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
        <p className="mt-2 text-[11px] text-ink-3">
          这三个数是相对权重：不要求和为 1，但必须非负、不能全为 0（全 0 服务端拒收）。
        </p>
      </fieldset>
      <p className="text-[11px] text-ink-3">
        索引范围 {value.indexScope || '未报'} · 中文分词{value.cjkSupport ? '已启用' : '未启用'}
      </p>

      {/* 检索试跑（Figma 210）：权重和方式靠这个调，不靠猜。 */}
      <fieldset className="rounded-control border border-line p-3" data-testid="retrieval-trial">
        <legend className="px-1 text-[12px] text-ink-2">检索试跑</legend>
        <p className="text-[11px] text-ink-3">拿一句话试一次，看现在的设置到底取回了什么。</p>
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
        {trialError ? <p role="alert" className="mt-2 text-[12px] text-red">试跑读不到：{trialError}</p> : null}
        {trial ? (
          <dl className="mt-2 space-y-0.5 text-[12px]" data-testid="retrieval-trial-result">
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
      {saving ? <p role="status" className="text-[12px] text-ink-3">正在保存…</p> : null}
    </GroupFrame>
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
  if (state.kind === 'loading') return <p role="status" className="text-[12px] text-ink-3">读取中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-[12px] text-red">读不到：{state.message}</p>;
  const value = state.value;
  const isBuiltin = value.runtime === 'builtin';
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
          ? '走 OpenAI 兼容的 /embeddings：base url 与模型都必填，缺一个服务端直接拒。'
          : '走 OpenAI 兼容的重排端点：base url 与模型都必填，缺一个服务端直接拒。'
      }
      notice={notice}
    >
      <Row label="用哪一家的">
        <SegmentedControl
          ariaLabel={kind === 'embedding' ? '向量来源' : '重排来源'}
          options={['builtin-local', 'remote'] as const}
          value={value.provider === 'builtin-local' ? 'builtin-local' : 'remote'}
          labels={{ 'builtin-local': '内置', remote: '远程' }}
          onChange={(nextProvider) => save({ provider: nextProvider })}
        />
      </Row>
      {isBuiltin ? (
        <>
          <dl className="space-y-0.5 text-[12px]">
            <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">模型</dt><dd>{value.model}</dd></div>
            <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">Base URL</dt><dd>（空）</dd></div>
            {kind === 'embedding' && 'dimensions' in value ? (
              <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">维度</dt><dd>{value.dimensions ?? '—'}</dd></div>
            ) : null}
          </dl>
          <p className="text-[11px] text-ink-3">
            内置是本地算的：不联网、不要密钥、开箱就是 ready。这两格由服务端覆写，所以画成只读。
          </p>
          <p className="text-[11px] text-ink-3">密钥：不需要密钥。</p>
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
            <span className="text-[12px] text-ink-3">
              密钥只活在服务端进程内存里（secret_storage = {value.secretStorage}），重启后要重填。
            </span>
            {value.hasApiKey ? (
              <Button size="sm" variant="secondary" disabled={saving} onClick={() => save({ clearApiKey: true })}>
                清除密钥
              </Button>
            ) : null}
          </div>
        </>
      )}
      {saving ? <p role="status" className="text-[12px] text-ink-3">正在保存…</p> : null}
    </GroupFrame>
  );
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
  const typedKey = apiKey.trim() !== '';
  useEffect(() => {
    onDirtyChange?.(typedKey);
  }, [typedKey, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined) return;
    setApiKey('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);
  if (state.kind === 'loading') return <p role="status" className="text-[12px] text-ink-3">读取 Agentic 检索设置中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-[12px] text-red">读不到：{state.message}</p>;
  const value = state.value;
  const save = (patch: Parameters<typeof saveAgenticRagSettings>[1]) => {
    setSaving(true);
    void saveAgenticRagSettings(projectId, patch).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存。');
      if (outcome.kind === 'ok') setApiKey('');
    });
  };
  const credentialRows = Object.entries(value.providerCredentials);
  return (
    <GroupFrame
      title="Agentic 检索"
      description="另一套独立的模型配置：agent 自己多轮检索时用它，和「模型与连接」不是同一个东西。"
      notice={notice}
    >
      <div className="flex items-center gap-2">
        <Switch checked={value.enabled} onChange={(checked) => save({ enabled: checked })} label="启用 Agentic 检索" />
        <span className="text-[11px] text-ink-3">关着时这一组完全不参与取稿。</span>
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
        <legend className="px-1 text-[12px] text-ink-2">上下文预算（服务端当场算的只读事实）</legend>
        <dl className="grid gap-x-4 gap-y-0.5 text-[12px] sm:grid-cols-2">
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">上下文窗口</dt><dd>{value.contextWindow ?? '未报'}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">最大输出</dt><dd>{value.maxOutputTokens ?? '未报'}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">有效输入</dt><dd>{value.effectiveInputTokens === null ? '未报' : `${value.effectiveInputTokens} tokens`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">有效输出</dt><dd>{value.effectiveOutputTokens === null ? '未报' : `${value.effectiveOutputTokens} tokens`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">有效输入字符</dt><dd>{value.effectiveInputChars === null ? '未报' : `${value.effectiveInputChars} 字`}</dd></div>
          <div className="flex gap-2"><dt className="w-28 shrink-0 text-ink-3">来源</dt><dd>{value.contextWindowSource || '未报'}</dd></div>
        </dl>
        <p className="mt-2 text-[11px] text-ink-3">
          这几行是 `context_budget_details` 的投影：设置页、排队回合快照、模型工厂三处读的是同一个数。
        </p>
      </fieldset>

      <fieldset className="rounded-control border border-line p-3">
        <legend className="px-1 text-[12px] text-ink-2">只读事实</legend>
        <p className="text-[12px] text-ink-2">状态：{value.status}（provider = offline 时不需要密钥）</p>
        <p className="mt-1 text-[12px] text-ink-2">
          每个 provider 的密钥：
          {credentialRows.length === 0
            ? '未报'
            : credentialRows
              .map(([name, row]) => `${name} ${row.hasApiKey ? '已配置' : '不需要或未配置'}`)
              .join(' · ')}
        </p>
        <p className="mt-1 text-[12px] text-ink-2">最多检索轮数：{value.maxRounds}（服务端写死，不可改）</p>
      </fieldset>
      {saving ? <p role="status" className="text-[12px] text-ink-3">正在保存…</p> : null}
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
  if (state.kind === 'loading') return <p role="status" className="text-[12px] text-ink-3">读取项目中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-[12px] text-red">项目读不到：{state.message}</p>;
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
      <div className="flex gap-2 text-[12px]">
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
        <span className="w-28 shrink-0 text-[12px] text-ink-2">主题</span>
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
        <span className="w-28 shrink-0 text-[12px] text-ink-2">左右互换</span>
        <SegmentedControl
          ariaLabel="文稿栏停靠方向"
          options={['left', 'right'] as const}
          value={dockSide}
          labels={{ left: '写作区在左', right: '写作区在右' }}
          onChange={(side) => setDockSide(side)}
        />
        <span className="text-[11px] text-ink-3">对应 `state/layout.ts` 的 dockSide：写作区在左还是在右，跟项目存本地。</span>
      </div>
    </GroupFrame>
  );
}

export function SettingsPage({
  projectId,
  projectName,
  onClose,
  wideLayout = false,
  visible = true,
  onDirtyChange,
  discardToken,
  ref,
}: {
  projectId: string;
  projectName: string;
  onClose: () => void;
  wideLayout?: boolean;
  /** 外壳把设置藏起来时显式传 false：藏着的面板不吃焦点、不吃快捷键（B06 步骤 3）。 */
  visible?: boolean;
  /** 这一页里还有没有未保存的改动（切项目要拿它拦一下）。 */
  onDirtyChange?: (dirty: boolean) => void;
  /** 递增即「放弃本地改动」：各组把自己的输入还原到服务端那一版。 */
  discardToken?: number;
  ref?: Ref<HTMLElement>;
}) {
  const [group, setGroup] = useState<SettingsGroup>('connection');
  const activeWideGroup = WIDE_MODEL_GROUPS.some((row) => row.id === group) ? group : 'connection';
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
  return (
    <section
      aria-label="设置"
      data-testid="settings-page"
      aria-hidden={visible ? undefined : true}
      tabIndex={-1}
      ref={ref}
      data-layout={wideLayout ? 'wide-three-group' : 'group-navigation'}
      className="flex h-full min-h-0 flex-col gap-3 overflow-hidden bg-canvas p-3 text-[13px]"
    >
      <header className="flex shrink-0 items-center gap-2">
        <h1 className="text-[15px] font-semibold">设置</h1>
        <span className="text-[12px] text-ink-3">
          {projectName} · 存在项目库里，跟随这个项目 · 全部改动即时生效
        </span>
        <Button className="ml-auto" size="sm" variant="ghost" onClick={onClose}>
          返回工作区
        </Button>
      </header>
      {wideLayout ? (
        <div className="grid min-h-0 flex-1 grid-cols-3 gap-3" data-testid="settings-wide-groups">
          <section aria-label="模型与连接" className="flex min-h-0 min-w-0 flex-col gap-2 overflow-hidden">
            <h2 className="shrink-0 text-[13px] font-semibold">模型与连接</h2>
            <div className="flex min-h-0 min-w-0 flex-1 gap-3">
              <nav aria-label="模型与连接设置分组" className="w-32 shrink-0 space-y-1 overflow-y-auto">
                {WIDE_MODEL_GROUPS.map((row) => (
                  <button
                    key={row.id}
                    type="button"
                    aria-label={row.label}
                    aria-pressed={activeWideGroup === row.id}
                    onClick={() => setGroup(row.id)}
                    className={
                      activeWideGroup === row.id
                        ? 'block w-full rounded-control bg-hover-2 px-2 py-1.5 text-left text-ink'
                        : 'block w-full rounded-control px-2 py-1.5 text-left text-ink-2 hover:bg-hover hover:text-ink'
                    }
                  >
                    <span className="block">{row.label}</span>
                    <span className="block text-[11px] text-ink-3">{row.hint}</span>
                  </button>
                ))}
              </nav>
              <div className="min-h-0 min-w-0 flex-1 overflow-auto pr-1">
                {activeWideGroup === 'connection' ? <SettingsPanel projectId={projectId} onClose={onClose} /> : null}
                {activeWideGroup === 'retrieval' ? <RetrievalGroup projectId={projectId} /> : null}
                {activeWideGroup === 'embedding' ? <ProviderGroup projectId={projectId} kind="embedding" /> : null}
                {activeWideGroup === 'reranker' ? <ProviderGroup projectId={projectId} kind="reranker" /> : null}
                {activeWideGroup === 'agentic' ? <AgenticGroup projectId={projectId} /> : null}
              </div>
            </div>
          </section>
          <section aria-label="项目设置" className="min-h-0 min-w-0 overflow-auto pr-1">
            <ProjectGroup
              projectId={projectId}
              onDirtyChange={(dirty) => reportDirty('project', dirty)}
              discardToken={discardToken}
            />
          </section>
          <section aria-label="外观设置" className="min-h-0 min-w-0 overflow-auto pr-1">
            <AppearanceGroup />
          </section>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 gap-4">
          <nav aria-label="设置分组" className="w-40 shrink-0 space-y-1 overflow-y-auto">
            {GROUPS.map((row) => (
              <button
                key={row.id}
                type="button"
                aria-label={row.label}
                aria-pressed={group === row.id}
                onClick={() => setGroup(row.id)}
                className={
                  group === row.id
                    ? 'block w-full rounded-control bg-hover-2 px-2 py-1.5 text-left text-ink'
                    : 'block w-full rounded-control px-2 py-1.5 text-left text-ink-2 hover:bg-hover hover:text-ink'
                }
              >
                <span className="block">{row.label}</span>
                <span className="block text-[11px] text-ink-3">{row.hint}</span>
              </button>
            ))}
          </nav>
          <div className="min-h-0 min-w-0 flex-1 overflow-auto pr-1">
            {group === 'connection' ? <SettingsPanel projectId={projectId} onClose={onClose} /> : null}
            {group === 'retrieval' ? <RetrievalGroup projectId={projectId} /> : null}
            {group === 'embedding' ? (
              <ProviderGroup
                projectId={projectId}
                kind="embedding"
                onDirtyChange={(dirty) => reportDirty('embedding', dirty)}
                discardToken={discardToken}
              />
            ) : null}
            {group === 'reranker' ? (
              <ProviderGroup
                projectId={projectId}
                kind="reranker"
                onDirtyChange={(dirty) => reportDirty('reranker', dirty)}
                discardToken={discardToken}
              />
            ) : null}
            {group === 'agentic' ? (
              <AgenticGroup
                projectId={projectId}
                onDirtyChange={(dirty) => reportDirty('agentic', dirty)}
                discardToken={discardToken}
              />
            ) : null}
            {group === 'project' ? (
              <ProjectGroup
                projectId={projectId}
                onDirtyChange={(dirty) => reportDirty('project', dirty)}
                discardToken={discardToken}
              />
            ) : null}
            {group === 'appearance' ? <AppearanceGroup /> : null}
          </div>
        </div>
      )}
    </section>
  );
}
