import { useEffect, useMemo, useState } from 'react';

import { PromptBar, type ModelSummary } from '../../components/ui/PromptBar';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { selectionContext, useDocumentsStore } from '../../state/documents';
import { useAgentStore } from '../../state/agent';
import { useSettingsStore } from '../../state/settings';
import type { AgentWorkflow, AuthorizationMode } from '../../services/agent';
import type { ModelSettings, SettingsStatus } from '../../state/settings';

/**
 * 「读到了但没配」「还没读到」「读失败了」「要登录」是四件不同的事，必须说四句话。
 *
 * 这一格原本是 `models={[]}` 一个字面量 —— 于是无论服务端配没配，界面都写「未配置模型」。
 * F01 实测到最坏的一种：桩 provider 已经写进服务端配置且写入成功，屏幕上仍然是那句假话。
 * 判据按服务端真形状来（空 vault 实测 `status:"offline"`、`model:""`），不靠"有没有数组"。
 */
export function modelSummaryOf(status: SettingsStatus, settings: ModelSettings | null): ModelSummary {
  if (status === 'unauthorized') return { label: '需要登录才能读取模型配置', tone: 'warn' };
  if (status === 'failed') return { label: '读取模型配置失败，可在设置里重试', tone: 'error' };
  if (status !== 'ready' || settings === null) return { label: '模型配置读取中…', tone: 'neutral' };
  if (settings.status === 'offline' || settings.model.trim() === '') return { label: '未配置模型', tone: 'warn' };
  return { label: `${settings.provider} · ${settings.model}`, tone: 'ok' };
}

/**
 * The composer (T14): what the author types, which task it is for, which session it goes
 * to, and under which authorization mode. Both switches are real values on the wire —
 * the mode decides whether a tool write needs approval, and the task decides what kind of
 * artifact the run is allowed to produce and where it may be applied.
 */
const MODES: ReadonlyArray<{ id: AuthorizationMode; label: string; hint: string }> = [
  { id: 'ask', label: '逐项确认', hint: '每一次写文件都要你批准' },
  { id: 'auto', label: '自动执行', hint: '低风险动作自动执行，高风险仍要批准' },
  { id: 'full', label: '完全授权', hint: 'Agent 可直接写入项目文件（仍可取消）' },
];

const MODE_LABELS = Object.fromEntries(MODES.map((mode) => [mode.id, mode.label])) as Record<
  AuthorizationMode,
  string
>;

/**
 * The three tasks this version delivers, plus the plain answer they displaces
 * (main plan §「本版交付三类真实任务」). Choosing one is not cosmetics: it decides what
 * kind of artifact the run produces and therefore where the author may apply it, so the
 * hint text is the promise the composer makes before sending.
 */
const WORKFLOWS: ReadonlyArray<{
  id: AgentWorkflow;
  label: string;
  hint: string;
  needsSelection?: boolean;
}> = [
  { id: '', label: '普通回答', hint: '不绑定目标；成果可以读、精修，或改绑到一份文档后整篇写入' },
  {
    id: 'continue_chapter',
    label: '续写本章',
    hint: '接着任务绑定的章节往后写；应用只追加，不替换已有正文',
  },
  {
    id: 'rewrite_selection',
    label: '局部重写',
    hint: '只替换你引用的那一段；先在文稿里选中一段',
    needsSelection: true,
  },
  {
    id: 'continuity_check',
    label: '连续性检查',
    hint: '对照设定、事实与伏笔列出冲突条目和建议；报告不能「应用」到文件上',
  },
];

const WORKFLOW_LABELS = Object.fromEntries(WORKFLOWS.map((item) => [item.id, item.label])) as Record<
  AgentWorkflow,
  string
>;

export function Composer({
  projectId,
  sessionId,
  onOpenSettings,
}: {
  projectId: string;
  sessionId: string | null;
  /** 摘要只读；要改模型就得去设置那一格（那里改的是安装级全局，见 G2）。 */
  onOpenSettings: () => void;
}) {
  const draft = useAgentStore((state) => (sessionId ? state.drafts[sessionId] ?? '' : ''));
  const settingsStatus = useSettingsStore((state) => state.status);
  const settings = useSettingsStore((state) => state.settings);
  const setDraft = useAgentStore((state) => state.setDraft);
  const submit = useAgentStore((state) => state.submit);
  const setMode = useAgentStore((state) => state.setMode);
  const status = useAgentStore((state) => state.status);
  const detail = useAgentStore((state) => state.detail);
  const submitting = useAgentStore((state) => (sessionId ? state.pending[sessionId] !== undefined : false));
  const session = useAgentStore((state) => state.sessions.find((row) => row.id === sessionId) ?? null);

  const activeDocumentId = useDocumentsStore((state) => state.activeDocumentId);
  const documents = useDocumentsStore((state) => state.openDocuments);
  // Recomputed whenever the open set changes, so the quoted range cannot drift away
  // from the document the author is looking at.
  const selection = useMemo(
    () => (activeDocumentId ? selectionContext(activeDocumentId) : null),
    [activeDocumentId, documents],
  );

  const workflow = useAgentStore((state) => state.workflow);
  const setWorkflow = useAgentStore((state) => state.setWorkflow);
  const [workflowNotice, setWorkflowNotice] = useState<string | null>(null);
  const unavailableWorkflows = useMemo(
    () => WORKFLOWS.filter((item) => item.needsSelection && !selection).map((item) => item.id),
    [selection],
  );
  useEffect(() => {
    // 引用被取消后这次任务的前提就没了：说清楚并退回普通回答，不留一个做不到的选择。
    if (!unavailableWorkflows.includes(workflow)) return;
    setWorkflow('');
    setWorkflowNotice('已退回「普通回答」：局部重写需要先选中一段文字。');
  }, [unavailableWorkflows, workflow, setWorkflow]);
  const workflowHint = WORKFLOWS.find((item) => item.id === workflow)?.hint ?? '';

  const blocked =
    sessionId === null
      ? '先选择或新建一个任务，再提交。'
      : status === 'unauthorized'
        ? '需要登录后才能提交。'
        : status === 'loading'
          ? '任务列表读取中…'
          : status === 'failed'
            ? '任务列表读取失败，重试后才能提交。'
            : null;

  const hint = MODES.find((mode) => mode.id === (session?.authorization_mode ?? 'ask'))?.hint ?? '';

  function send() {
    if (sessionId) void submit(projectId, sessionId, selection);
  }

  return (
    <div className="flex shrink-0 flex-col gap-2">
      {selection ? (
        <p className="flex flex-wrap items-center gap-2 text-[11px] text-ink-3">
          <span className="rounded-chip bg-inset px-2 py-0.5">
            选段：{selection.path} 第 {selection.start + 1}–{selection.end} 字
          </span>
          <span className="max-w-[46ch] truncate">
            “{selection.text.slice(0, 40)}
            {selection.text.length > 40 ? '…' : ''}”
          </span>
          {selection.dirty ? <span className="text-orange">草稿未保存</span> : null}
          <span>随消息一起发送，Agent 只会读到这一段的引用</span>
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <SegmentedControl
          ariaLabel="任务类型"
          options={WORKFLOWS.map((item) => item.id)}
          labels={WORKFLOW_LABELS}
          value={workflow}
          onChange={(value) => {
            setWorkflow(value);
            setWorkflowNotice(null);
          }}
          disabledOptions={unavailableWorkflows}
        />
        <span className="text-[11px] text-ink-3" role="status">
          {workflowHint}
        </span>
      </div>

      {workflowNotice ? (
        <p role="alert" className="text-orange">
          {workflowNotice}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <SegmentedControl
          ariaLabel="授权模式"
          options={MODES.map((mode) => mode.id)}
          labels={MODE_LABELS}
          value={session?.authorization_mode ?? 'ask'}
          onChange={(value) => {
            if (sessionId) void setMode(projectId, sessionId, value);
          }}
          disabled={session === null}
        />
        <span className="text-[11px] text-ink-3" role="status">
          {hint}
        </span>
      </div>

      <PromptBar
        value={draft}
        onChange={(value) => {
          if (sessionId) setDraft(sessionId, value);
        }}
        onSubmit={send}
        contexts={selection ? [{ id: selection.documentId, label: selection.path }] : []}
        onRemoveContext={() => useDocumentsStore.getState().setSelection(activeDocumentId ?? '', null)}
        modelSummary={modelSummaryOf(settingsStatus, settings)}
        onOpenSettings={onOpenSettings}
        disabled={blocked !== null}
        disabledReason={blocked}
        submitting={submitting}
        error={blocked === null && detail !== '' ? detail : null}
      />
    </div>
  );
}
