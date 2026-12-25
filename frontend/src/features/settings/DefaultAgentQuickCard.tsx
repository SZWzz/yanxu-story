import { useCallback, useEffect, useState } from 'react';
import { cn } from '../../lib/utils';
import {
  SIMULATIONS_CHANGED_EVENT,
  fetchAgent,
  fetchAgentCapabilities,
  notifySimulationsChanged,
  updateCustomAgent,
  type AgentAvatarColor,
  type AgentResponseStyle,
  type CustomAgent,
  type SoulTemplate,
} from '../../services/simulations';
import { AgentSoulEditor } from '../agents/AgentSoulEditor';
import { GroupFrame } from './settingsShared';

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
 * Per-project default agent quick editor embedded directly in `设置 › 默认智能体与技能`.
 * Reads/writes the exact same `/simulations/agents/default` endpoint and reuses `AgentSoulEditor`
 * as `智能体` — zero duplicate schemas or divergent forms.
 */
export function DefaultAgentQuickCard({ projectId }: { projectId: string }) {
  const [agent, setAgent] = useState<CustomAgent | null>(null);
  const [nameDraft, setNameDraft] = useState('');
  const [templates, setTemplates] = useState<SoulTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [agentRes, capRes] = await Promise.all([
      fetchAgent(projectId, 'default'),
      fetchAgentCapabilities(projectId),
    ]);
    if (agentRes.kind === 'ok') {
      setAgent(agentRes.value);
      setNameDraft(agentRes.value.name);
    }
    if (capRes.kind === 'ok') {
      setTemplates(capRes.value.soul_templates ?? []);
    }
    setLoading(false);
  }, [projectId]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  useEffect(() => {
    const onChanged = () => { void load(); };
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
  }, [load]);

  const patch = async (
    body: Parameters<typeof updateCustomAgent>[2],
    message = '已保存默认智能体设置。',
  ) => {
    setSaving(true);
    setNotice(null);
    const res = await updateCustomAgent(projectId, 'default', body);
    setSaving(false);
    if (res.kind !== 'ok') {
      setNotice(`保存失败：${res.detail}`);
      return;
    }
    setAgent(res.value);
    setNameDraft(res.value.name);
    notifySimulationsChanged();
    setNotice(message);
  };

  if (loading) {
    return (
      <GroupFrame title="默认主智能体（按项目独立）" notice={null}>
        <p className="text-meta text-ink-3">正在读取主智能体配置…</p>
      </GroupFrame>
    );
  }

  const color: AgentAvatarColor = agent?.avatar_color ?? 'accent';
  const style: AgentResponseStyle = agent?.response_style ?? 'default';

  return (
    <GroupFrame title="默认主智能体（按项目独立）" notice={notice}>
      <p className="text-meta text-ink-3">
        此处修改的是当前项目的主智能体身份与 <code className="rounded-chip bg-inset px-1 font-mono text-meta text-ink-2">SOUL.md</code>，与「智能体」工作台完全同步；模型覆盖、记忆、工具与试聊请在「智能体」中管理。
      </p>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_180px]">
        <label className="flex flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">智能体名称</span>
          <input
            aria-label="默认智能体名称"
            value={nameDraft}
            onChange={(e) => setNameDraft(e.target.value)}
            onBlur={() => {
              const trimmed = nameDraft.trim();
              if (trimmed && agent && trimmed !== agent.name) {
                void patch({ name: trimmed }, '已更新默认智能体名称。');
              }
            }}
            placeholder="例如：主执笔 Agent"
            className="h-9 rounded-control border border-line bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-meta font-medium text-ink-2">默认对话风格</span>
          <select
            aria-label="默认智能体风格"
            value={style}
            onChange={(e) => void patch({ response_style: e.target.value as AgentResponseStyle }, '已更新对话风格。')}
            className="h-9 rounded-control border border-line bg-field px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {(Object.keys(STYLE_LABELS) as AgentResponseStyle[]).map((st) => (
              <option key={st} value={st}>{STYLE_LABELS[st]}</option>
            ))}
          </select>
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <span className="text-meta font-medium text-ink-2">头像颜色</span>
        {(['accent', 'neutral', 'orange', 'green', 'red'] as AgentAvatarColor[]).map((c) => (
          <button
            key={c}
            type="button"
            onClick={() => void patch({ avatar_color: c }, '已更新头像颜色。')}
            className={cn(
              'flex items-center gap-1 rounded-full border px-2 py-1 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              color === c ? 'border-accent-ring bg-accent-tint text-accent-ink font-medium' : 'border-line bg-page text-ink-2 hover:border-line-strong hover:bg-hover',
            )}
          >
            <span aria-hidden className={cn('size-3 rounded-full ring-1 ring-inset ring-black/10', AVATAR_COLOR_CLASSES[c])} />
            {AVATAR_COLOR_LABELS[c]}
          </button>
        ))}
      </div>

      <div className="border-t border-line-soft pt-3">
        <h3 className="mb-2 text-ui font-medium text-ink">指令（SOUL.md）</h3>
        <AgentSoulEditor
          key={`${projectId}:${agent?.agent_id ?? 'default'}`}
          compact
          initialMarkdown={agent?.soul_md ?? agent?.persona_prompt ?? ''}
          initialSections={agent?.soul_sections}
          templates={templates}
          saving={saving}
          onSave={({ soul_md, soul_sections }) =>
            void patch({ persona_prompt: soul_md, soul_md, soul_sections }, '已保存并同步 SOUL.md。')
          }
        />
      </div>
    </GroupFrame>
  );
}
