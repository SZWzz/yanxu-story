import { useState } from 'react';
import { Plus, Trash } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import {
  type CustomAgent,
  type SimulationCastMember,
  type SimulationPreset,
  type SimulationRoleKind,
  type SimulationTopologyKind,
} from '../../services/simulations';
import { fetchEntities, type StoryChapterRow, type StoryEntityRow } from '../../services/story';

const ROLE_LABELS: Record<string, string> = {
  director: '导演',
  character: '角色',
  analyst: '审校分析',
  critic: '节奏编辑',
};

const TOPOLOGY_LABELS: Record<SimulationTopologyKind, string> = {
  router: '由导演安排发言',
  round_robin: '轮流博弈',
  fanout_gather: '各自回应后汇总',
  handoff: '轮流指定下一位',
};

export function makeEmptyCastRow(index: number): SimulationCastMember {
  return {
    actor_id: `actor_${Date.now().toString(36)}_${index}`,
    role_kind: index === 0 ? 'director' : 'analyst',
    name: index === 0 ? '导演裁判' : `成员 ${index + 1}`,
    entity_id: '',
    persona_prompt: '',
    max_requests: 8,
  };
}

export function StageCreateRoomForm({
  projectId,
  newTitle,
  newGoal,
  newTopology,
  newMaxRounds,
  newPresetId,
  newChapterId,
  presets,
  chapters,
  entities,
  customAgents,
  draftCast,
  busy,
  confirmDeleteSelectedPreset,
  onTitleChange,
  onGoalChange,
  onTopologyChange,
  onMaxRoundsChange,
  onPresetChange,
  onChapterChange,
  onToggleDeleteSelectedPreset,
  onDeletePreset,
  onSaveAsPreset,
  onCreate,
  onAddCustomAgent,
  onAddEmptyMember,
  onUpdateCastRow,
  onRemoveCastRow,
}: {
  projectId: string;
  newTitle: string;
  newGoal: string;
  newTopology: SimulationTopologyKind;
  newMaxRounds: number;
  newPresetId: string;
  newChapterId: string;
  presets: SimulationPreset[];
  chapters: StoryChapterRow[];
  entities: StoryEntityRow[];
  customAgents: CustomAgent[];
  draftCast: SimulationCastMember[];
  busy: boolean;
  confirmDeleteSelectedPreset: boolean;
  onTitleChange: (value: string) => void;
  onGoalChange: (value: string) => void;
  onTopologyChange: (value: SimulationTopologyKind) => void;
  onMaxRoundsChange: (value: number) => void;
  onPresetChange: (presetId: string) => void;
  onChapterChange: (chapterId: string) => void;
  onToggleDeleteSelectedPreset: (open: boolean) => void;
  onDeletePreset: (presetId: string) => void;
  onSaveAsPreset: () => void;
  onCreate: () => void;
  onAddCustomAgent: (agent: CustomAgent) => void;
  onAddEmptyMember: () => void;
  onUpdateCastRow: (index: number, patch: Partial<SimulationCastMember>) => void;
  onRemoveCastRow: (index: number) => void;
}) {
  const [characterQuery, setCharacterQuery] = useState('');
  const [searchedCharacters, setSearchedCharacters] = useState<StoryEntityRow[] | null>(null);
  const [searchingCharacters, setSearchingCharacters] = useState(false);

  const characterEntities = searchedCharacters ?? entities.filter((ent) => ent.kind === 'character');

  const handleSearchCharacters = async () => {
    setSearchingCharacters(true);
    const res = await fetchEntities(projectId, {
      kind: 'character',
      ...(characterQuery.trim() ? { q: characterQuery.trim() } : { status: 'active' }),
      limit: 50,
      offset: 0,
    });
    setSearchingCharacters(false);
    if (res.kind === 'ok') {
      setSearchedCharacters(res.entities);
    }
  };

  return (
    <div className="@container/form flex min-w-0 shrink-0 flex-col gap-3 rounded-card border border-line bg-page p-3 @sm/stage:p-4">
      <div className="grid grid-cols-1 gap-2 @xl/form:grid-cols-2 @5xl/form:grid-cols-4">
        <input
          aria-label="推演标题"
          placeholder="场次标题（如：码头暗战）"
          value={newTitle}
          onChange={(e) => onTitleChange(e.target.value)}
          className="h-8 min-w-0 rounded-control border border-line bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
        />
        <div className="flex items-center gap-1">
          <select
            aria-label="团队预设"
            value={newPresetId}
            onChange={(e) => onPresetChange(e.target.value)}
            className="h-8 min-w-0 flex-1 rounded-control border border-line bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <option value="">自定义阵容</option>
            {presets.map((p) => (
              <option key={p.preset_id} value={p.preset_id}>
                {p.title}{p.is_builtin ? '' : '（自定义）'}
              </option>
            ))}
          </select>
          {newPresetId ? (
            confirmDeleteSelectedPreset ? (
              <div className="flex shrink-0 items-center gap-1">
                <Button size="xs" variant="danger" disabled={busy} onClick={() => onDeletePreset(newPresetId)}>
                  删
                </Button>
                <Button size="xs" variant="quiet" onClick={() => onToggleDeleteSelectedPreset(false)}>
                  取消
                </Button>
              </div>
            ) : (
              <button
                type="button"
                aria-label="删除所选预设"
                title="删除当前选中的预设"
                onClick={() => onToggleDeleteSelectedPreset(true)}
                className="grid size-8 shrink-0 place-items-center rounded-control border border-line bg-surface text-ink-3 hover:bg-red-tint hover:text-red"
              >
                <Trash className="size-3" aria-hidden />
              </button>
            )
          ) : null}
        </div>
        <select
          aria-label="发言顺序"
          value={newTopology}
          onChange={(e) => onTopologyChange(e.target.value as SimulationTopologyKind)}
          className="h-8 min-w-0 rounded-control border border-line bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {(Object.keys(TOPOLOGY_LABELS) as SimulationTopologyKind[]).map((key) => (
            <option key={key} value={key}>
              {TOPOLOGY_LABELS[key]}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-meta text-ink-2">
          最大轮次
          <input
            aria-label="最大轮次"
            type="number"
            min={1}
            max={16}
            value={newMaxRounds}
            onChange={(e) => onMaxRoundsChange(Math.max(1, Math.min(16, Number(e.target.value) || 4)))}
            className="h-8 w-16 rounded-control border border-line bg-surface px-2 font-mono text-ui text-ink"
          />
        </label>
        <select
          aria-label="关联章节"
          value={newChapterId}
          onChange={(e) => onChapterChange(e.target.value)}
          className="h-8 min-w-0 rounded-control border border-line bg-surface px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent @xl/form:col-span-2 @5xl/form:col-span-1"
        >
          <option value="">不关联章节（自由推演）</option>
          {chapters.map((chapter) => (
            <option key={chapter.id} value={chapter.id}>
              {chapter.title}
            </option>
          ))}
        </select>
        <input
          aria-label="本场目标"
          placeholder="本场核心目标与禁忌（如：双方都在试探对方底牌，禁止直接掀桌）"
          value={newGoal}
          onChange={(e) => onGoalChange(e.target.value)}
          className="h-8 min-w-0 rounded-control border border-line bg-surface px-2 text-ui text-ink @xl/form:col-span-2 @5xl/form:col-span-3"
        />
      </div>

      {/* Editable Cast Builder */}
      <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-meta font-semibold text-ink-2">
            出场成员（<span className="font-mono">{draftCast.length}</span>）
          </span>
          {customAgents.map((agent) => (
            <button
              key={agent.agent_id}
              type="button"
              onClick={() => onAddCustomAgent(agent)}
              className="rounded-full border border-line bg-surface px-2 py-1 text-meta text-ink-2 hover:border-accent-ring hover:bg-accent-tint hover:text-accent-ink"
            >
              + {agent.name}
            </button>
          ))}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <input
              aria-label="搜索演员人物"
              placeholder="搜人物设定…"
              value={characterQuery}
              onChange={(e) => setCharacterQuery(e.target.value)}
              className="h-7 w-32 rounded-control border border-line bg-surface px-2 text-meta text-ink"
            />
            <Button size="xs" variant="quiet" disabled={searchingCharacters} onClick={() => void handleSearchCharacters()}>
              {searchingCharacters ? '搜索中…' : '筛选人物'}
            </Button>
            {searchedCharacters !== null ? (
              <Button size="xs" variant="quiet" onClick={() => { setCharacterQuery(''); setSearchedCharacters(null); }}>
                重置
              </Button>
            ) : null}
            <Button size="xs" variant="quiet" onClick={onAddEmptyMember}>
              <Plus className="size-3" aria-hidden />
              添加成员
            </Button>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-2 @xl/form:max-h-60 @xl/form:overflow-y-auto">
          {draftCast.map((member, index) => {
            const selectedNotInList = member.entity_id
              && !characterEntities.some((ent) => ent.id === member.entity_id)
              ? entities.find((ent) => ent.id === member.entity_id)
              : null;
            return (
              <div key={`${member.actor_id}:${index}`} className="flex flex-wrap items-center gap-2 rounded-control border border-line bg-surface p-2">
                <input
                  aria-label={`成员 ${index + 1} 名称`}
                  value={member.name}
                  placeholder="成员名称"
                  onChange={(e) => onUpdateCastRow(index, { name: e.target.value })}
                  className="h-8 min-w-0 flex-[1_1_8rem] rounded-control border border-line bg-field px-2 text-meta text-ink"
                />
                <select
                  aria-label={`成员 ${index + 1} 角色`}
                  value={member.role_kind}
                  onChange={(e) => onUpdateCastRow(index, { role_kind: e.target.value as SimulationRoleKind })}
                  className="h-8 max-w-full min-w-0 rounded-control border border-line bg-field px-2 text-meta text-ink"
                >
                  {(Object.keys(ROLE_LABELS) as SimulationRoleKind[]).map((rk) => (
                    <option key={rk} value={rk}>{ROLE_LABELS[rk]}</option>
                  ))}
                </select>
                {member.role_kind === 'character' ? (
                  <select
                    aria-label={`成员 ${index + 1} 人物`}
                    value={member.entity_id ?? ''}
                    onChange={(e) => onUpdateCastRow(index, { entity_id: e.target.value })}
                    className="h-8 max-w-full min-w-0 rounded-control border border-line bg-field px-2 text-meta text-ink"
                  >
                    <option value="">未绑定角色设定</option>
                    {selectedNotInList ? (
                      <option value={selectedNotInList.id}>{selectedNotInList.name}</option>
                    ) : null}
                    {characterEntities.map((ent) => (
                      <option key={ent.id} value={ent.id}>{ent.name}</option>
                    ))}
                  </select>
                ) : null}
                <input
                  aria-label={`成员 ${index + 1} 职责`}
                  value={member.persona_prompt ?? ''}
                  placeholder="职责/人设提示词（可选）"
                  onChange={(e) => onUpdateCastRow(index, { persona_prompt: e.target.value })}
                  className="h-8 min-w-0 flex-[1_1_11rem] rounded-control border border-line bg-field px-2 text-meta text-ink"
                />
                <input
                  aria-label={`成员 ${index + 1} 请求上限`}
                  type="number"
                  min={1}
                  max={64}
                  value={member.max_requests ?? 8}
                  onChange={(e) => onUpdateCastRow(index, { max_requests: Math.max(1, Math.min(64, Number(e.target.value) || 8)) })}
                  className="h-7 w-14 rounded-control border border-line bg-field px-2 font-mono text-meta text-ink"
                  title="最大请求次数"
                />
                <button
                  type="button"
                  aria-label={`移除成员 ${member.name}`}
                  onClick={() => onRemoveCastRow(index)}
                  className="grid size-7 place-items-center rounded-control text-ink-3 hover:bg-red-tint hover:text-red"
                >
                  <Trash className="size-3" aria-hidden />
                </button>
              </div>
            );
          })}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button size="sm" variant="quiet" disabled={busy} onClick={onSaveAsPreset}>
          保存为预设
        </Button>
        <Button size="sm" variant="accent" disabled={busy} onClick={onCreate}>
          创建并入场
        </Button>
      </div>
    </div>
  );
}
