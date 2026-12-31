import { useCallback, useEffect, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { cn } from '../../lib/utils';
import type { AuthorizationMode } from '../../services/agent';
import {
  SIMULATIONS_CHANGED_EVENT,
  fetchAgent,
  fetchCustomAgents,
  type AgentAvatarColor,
  type AgentResponseStyle,
  type CustomAgent,
} from '../../services/simulations';
import {
  CHAT_DEFAULTS_CHANGED_EVENT,
  getDefaultNewChatAgent,
  setDefaultNewChatAgent,
  useChatDefaultsStore,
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
export function DefaultAgentQuickCard({
  projectId,
  onOpenAgents,
}: {
  projectId: string;
  onOpenAgents?: () => void;
}) {
  const [agent, setAgent] = useState<CustomAgent | null>(null);
  const [customAgents, setCustomAgents] = useState<CustomAgent[]>([]);
  const [defaultNewAgentId, setDefaultNewAgentId] = useState<string>(() => getDefaultNewChatAgent(projectId) ?? '');
  const [loading, setLoading] = useState(true);
  const defaultAuthMode = useChatDefaultsStore((state) => state.defaultAuthorizationMode);
  const setDefaultAuthMode = useChatDefaultsStore((state) => state.setDefaultAuthorizationMode);

  const load = useCallback(async () => {
    const [agentRes, listRes] = await Promise.all([
      fetchAgent(projectId, 'default'),
      fetchCustomAgents(projectId),
    ]);
    if (agentRes.kind === 'ok') setAgent(agentRes.value);
    if (listRes.kind === 'ok') setCustomAgents(listRes.value.agents);
    setDefaultNewAgentId(getDefaultNewChatAgent(projectId) ?? '');
    setLoading(false);
  }, [projectId]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  useEffect(() => {
    const onChanged = () => { void load(); };
    const onDefaults = () => setDefaultNewAgentId(getDefaultNewChatAgent(projectId) ?? '');
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
    window.addEventListener(CHAT_DEFAULTS_CHANGED_EVENT, onDefaults);
    return () => {
      window.removeEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
      window.removeEventListener(CHAT_DEFAULTS_CHANGED_EVENT, onDefaults);
    };
  }, [load, projectId]);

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
      {loading ? (
        <p className="text-meta text-ink-3">正在读取主智能体设置…</p>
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
          <p className="text-meta text-ink-3">以下设置适用于本项目的新对话，也可以在侧栏「新建对话」中更改。</p>
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-meta font-medium text-ink-2">新建对话默认授权模式</span>
          <SegmentedControl
            ariaLabel="新建对话默认授权模式"
            className="h-auto! min-h-8 [&>button]:min-w-0 [&>button]:whitespace-normal [&>button]:leading-snug"
            options={['auto', 'ask', 'full'] as const}
            value={defaultAuthMode}
            labels={{ auto: '帮我批准', ask: '请求批准', full: '完全访问权限' }}
            onChange={(mode: AuthorizationMode) => setDefaultAuthMode(mode)}
          />
          <p className="text-meta text-ink-3">{AUTH_MODE_NOTES[defaultAuthMode]}</p>
        </div>
        <label className="flex max-w-[320px] flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">新建对话默认智能体</span>
          <select
            aria-label="新建对话默认智能体"
            value={defaultNewAgentId}
            onChange={(event) => {
              const nextId = event.target.value || null;
              setDefaultNewAgentId(nextId ?? '');
              setDefaultNewChatAgent(projectId, nextId);
            }}
            className="h-9 rounded-control border border-line-strong bg-field px-2.5 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <option value="">{agent?.name || '主笔助手'}（默认主智能体）</option>
            {customAgents
              .filter((item) => item.agent_id !== 'default')
              .map((item) => (
                <option key={item.agent_id} value={item.agent_id}>
                  {item.name}
                </option>
              ))}
          </select>
        </label>
      </section>
    </GroupFrame>
  );
}
