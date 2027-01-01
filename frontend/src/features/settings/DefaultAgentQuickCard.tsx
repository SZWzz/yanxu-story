import { useEffect, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { cn } from '../../lib/utils';
import type { AuthorizationMode } from '../../services/agent';
import {
  SIMULATIONS_CHANGED_EVENT,
  fetchCustomAgents,
  type AgentAvatarColor,
  type AgentResponseStyle,
  type CustomAgent,
} from '../../services/simulations';
import {
  setDefaultNewChatAgent,
  useDefaultAuthorization,
  useDefaultNewChatAgent,
} from '../../state/chatDefaults';
import { GroupFrame } from './settingsShared';

const AUTH_MODE_NOTES: Record<AuthorizationMode, string> = {
  auto: '助手可以按你的要求直接更新故事资料。改正文、删除资料等操作仍会先请你确认。',
  ask: '助手每次修改内容前都会先请你确认。',
  full: '助手可以直接改稿、删除内容或执行获准的命令。请先备份，只在信任的本地工作区使用。',
};

const AVATAR_COLOR_CLASSES: Record<AgentAvatarColor, string> = {
  accent: 'bg-accent text-accent-foreground',
  neutral: 'bg-hover-2 text-ink',
  orange: 'bg-orange-tint text-orange',
  green: 'bg-green-tint text-green',
  red: 'bg-red-tint text-red',
};

const AVATAR_COLOR_LABELS: Record<AgentAvatarColor, string> = {
  accent: '靛蓝',
  neutral: '石墨',
  orange: '琥珀',
  green: '翡翠',
  red: '绯红',
};

const STYLE_LABELS: Record<AgentResponseStyle, string> = {
  default: '默认',
  concise: '简洁直接',
  detailed: '细致推敲',
  critical: '批判审校',
  creative: '创意发散',
};

/**
 * Slim read-only summary card for the current project's default agent.
 * Full identity, SOUL.md, model, memory and tool editing lives in the `智能体` workspace
 * so the app never maintains two competing editor forms.
 */
interface DefaultAgentProps {
  projectId: string;
  onOpenAgents?: () => void;
}

export function DefaultAgentQuickCard(props: DefaultAgentProps) {
  return <ProjectAgentDefaults key={props.projectId} {...props} />;
}

function ProjectAgentDefaults({ projectId, onOpenAgents }: DefaultAgentProps) {
  const [agent, setAgent] = useState<CustomAgent | null>(null);
  const [customAgents, setCustomAgents] = useState<CustomAgent[]>([]);
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [retry, setRetry] = useState(0);
  const [temporary, setTemporary] = useState(false);
  const defaultNewAgentId = useDefaultNewChatAgent(projectId) ?? '';
  const { mode: defaultAuthMode, needsReview, setMode } = useDefaultAuthorization(projectId);

  useEffect(() => {
    let revision = 0;
    const load = () => {
      const request = ++revision;
      setState('loading');
      setAgent(null);
      setCustomAgents([]);
      void fetchCustomAgents(projectId).then(result => {
        if (request !== revision) return;
        const roster = result.kind === 'ok' && result.value.project_id === projectId ? result.value : null;
        const writer = roster?.default_agent;
        if (!writer || writer.agent_id !== 'default' || (writer.project_id && writer.project_id !== projectId)
          || !Array.isArray(roster?.agents)) {
          setState('failed');
          return;
        }
        setAgent(writer);
        const seen = new Set(['default']);
        setCustomAgents(roster.agents.filter(item => {
          if (!item || typeof item.agent_id !== 'string' || !item.agent_id.trim() || seen.has(item.agent_id)
            || typeof item.name !== 'string' || !item.name.trim() || item.enabled === false
            || (item.project_id && item.project_id !== projectId)) return false;
          seen.add(item.agent_id);
          return true;
        }));
        setState('ready');
      }).catch(() => {
        if (request === revision) setState('failed');
      });
    };
    load();
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, load);
    return () => {
      revision++;
      window.removeEventListener(SIMULATIONS_CHANGED_EVENT, load);
    };
  }, [projectId, retry]);

  const color: AgentAvatarColor = agent?.avatar_color ?? 'accent';
  const style: AgentResponseStyle = agent?.response_style ?? 'default';
  const soulText = (agent?.soul_md ?? agent?.persona_prompt ?? '').trim();
  const soulLines = soulText ? soulText.split(/\r?\n/).filter((line) => line.trim().length > 0) : [];
  const soulPreview = soulLines.slice(0, 3).join('\n');

  return (
    <GroupFrame
      title="本项目的主智能体"
      description="在「智能体」中设置它的身份、写作要求、模型、记忆和可用工具。"
      notice={null}
      footer={onOpenAgents ? (
        <Button size="sm" variant="accent" onClick={onOpenAgents}>
          前往智能体工作区编辑 →
        </Button>
      ) : null}
    >
      {state === 'loading' ? (
        <p className="text-meta text-ink-3">正在读取主智能体设置…</p>
      ) : state === 'failed' ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-ui text-ink-2">
          <span>暂时读不到本项目的智能体，已保留原选择。</span>
          <Button size="sm" variant="secondary" onClick={() => setRetry(count => count + 1)}>
            重新读取
          </Button>
        </div>
      ) : (
        <div className="rounded-card border border-line bg-inset/40 p-4">
          <div className="flex flex-wrap items-center gap-3">
            <span
              aria-hidden
              className={cn(
                'grid size-10 shrink-0 place-items-center rounded-full text-ui font-semibold ring-1 ring-inset ring-black/10',
                AVATAR_COLOR_CLASSES[color],
              )}
            >
              {Array.from((agent?.name || '主').trim())[0] ?? '主'}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-ui font-semibold text-ink">{agent?.name || '主笔助手'}</p>
              <p className="mt-1 flex flex-wrap items-center gap-2 text-meta text-ink-3">
                <span>风格：{STYLE_LABELS[style]}</span>
                <span>·</span>
                <span>头像色：{AVATAR_COLOR_LABELS[color]}</span>
                <span>·</span>
                <span>写作要求：{soulLines.length} 行</span>
              </p>
            </div>
          </div>
          {soulPreview ? (
            <pre className="mt-3 max-h-24 overflow-hidden whitespace-pre-wrap rounded-control border border-line-soft bg-field px-3 py-2 font-mono text-meta leading-relaxed text-ink-2">
              {soulPreview}
              {soulLines.length > 3 ? `\n…（其余 ${soulLines.length - 3} 行请在智能体工作区查看）` : ''}
            </pre>
          ) : (
            <p className="mt-3 text-meta text-ink-3">还没有为主智能体写下要求。</p>
          )}
        </div>
      )}

      <section aria-label="对话默认行为" className="mt-6 space-y-4 border-t border-line pt-5">
        <div>
          <h3 className="text-ui font-semibold text-ink">对话默认行为</h3>
          <p className="text-meta text-ink-3">只影响本项目之后新建的对话。已有对话沿用原设置。</p>
          {temporary && <p role="status" className="text-meta text-orange">浏览器未能保存，修改仅在本次打开期间有效。</p>}
        </div>
        <div className="@container flex flex-col gap-2">
          <span className="text-meta font-medium text-ink-2">新建对话默认授权模式</span>
          <SegmentedControl
            ariaLabel="新建对话默认授权模式"
            className="h-auto! min-h-8 @max-sm:min-h-11 [&>button]:min-w-0 [&>button]:whitespace-normal [&>button]:leading-snug @max-sm:[&>button]:px-1 @max-[18rem]:[&>button]:px-0 @max-[18rem]:[&>button]:text-meta"
            options={['auto', 'ask', 'full'] as const}
            value={defaultAuthMode}
            labels={{ auto: '帮我批准', ask: '请求批准', full: '完全访问权限' }}
            onChange={mode => setTemporary(!setMode(mode))}
          />
          <p className="text-meta text-ink-3">{AUTH_MODE_NOTES[defaultAuthMode]}</p>
          {needsReview && <p className="text-meta text-orange">
            旧版的“完全访问权限”没有区分作品。如需继续使用，请在当前项目重新选择。
          </p>}
        </div>
        <label className="flex max-w-[320px] flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">新建对话默认智能体</span>
          <select
            aria-label="新建对话默认智能体"
            disabled={state !== 'ready'}
            value={defaultNewAgentId}
            onChange={event => setTemporary(!setDefaultNewChatAgent(projectId, event.target.value || null))}
            className="h-9 rounded-control border border-line-strong bg-field px-2.5 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <option value="">{agent?.name || '主执笔'}（默认主智能体）</option>
            {defaultNewAgentId && !customAgents.some(item => item.agent_id === defaultNewAgentId) && (
              <option value={defaultNewAgentId} disabled>
                {state === 'ready' ? '原智能体不可用，请重新选择' : state === 'failed' ? '未能核对原选择' : '正在核对原选择'}
              </option>
            )}
            {customAgents.map(item => <option key={item.agent_id} value={item.agent_id}>{item.name}</option>)}
          </select>
        </label>
      </section>
    </GroupFrame>
  );
}
