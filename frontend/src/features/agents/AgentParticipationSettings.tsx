import { useState } from 'react';
import { Button } from '../../components/ui/Button';
import type { CustomAgent } from '../../services/simulations';

export function CreativePreferences({ agent, saving, onSave }: {
  agent: CustomAgent;
  saving: boolean;
  onSave: (patch: { specialties: string[]; auto_participate: boolean }) => void;
}) {
  const [input, setInput] = useState((agent.specialties ?? []).join('、'));
  const [automatic, setAutomatic] = useState(agent.auto_participate ?? true);
  const specialties = Array.from(new Set(input.split(/[,，、]/).map((tag) => tag.trim()).filter(Boolean)));
  const invalid = specialties.length > 16 || specialties.some((tag) => tag.length > 120);
  const changed = specialties.join('、') !== (agent.specialties ?? []).join('、')
    || automatic !== (agent.auto_participate ?? true);
  return (
    <div className="flex flex-col gap-2">
      <label className="flex flex-col gap-1">
        <span className="text-meta font-medium text-ink-2">擅长领域</span>
        <input
          className="min-h-11 rounded-control border border-line bg-field px-2 text-ui text-ink"
          placeholder="选填，如人物动机、悬疑、节奏"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          disabled={saving}
        />
      </label>
      {invalid ? <p role="alert" className="text-meta text-red">最多填写 16 项，每项不超过 120 字。</p> : null}
      <label className="flex min-h-11 items-center gap-2 text-ui text-ink">
        <input
          type="checkbox"
          checked={automatic}
          onChange={(event) => setAutomatic(event.target.checked)}
          disabled={saving}
        />
        允许自动参与
      </label>
      <p className="text-meta text-ink-3">
        {automatic ? '多人构思时，主执笔可按擅长领域邀请这位助手。' : '主执笔不会自动邀请，你仍可点名请这位助手参与。'}
      </p>
      <Button
        variant="accent"
        className="min-h-11 self-start"
        disabled={saving || invalid || !changed}
        onClick={() => onSave({ specialties, auto_participate: automatic })}
      >
        保存协作偏好
      </Button>
    </div>
  );
}

export function BudgetEditor({
  maxRequests,
  maxOutputTokens,
  maxConsecutiveTurns,
  runDeadlineSeconds,
  saving,
  onSave,
}: {
  maxRequests: number;
  maxOutputTokens: number | null;
  maxConsecutiveTurns: number;
  runDeadlineSeconds: number | null;
  saving: boolean;
  onSave: (patch: {
    max_requests: number;
    max_output_tokens?: number | null;
    clear_max_output_tokens?: boolean;
    max_consecutive_turns: number;
    run_deadline_seconds?: number | null;
    clear_run_deadline_seconds?: boolean;
  }) => void;
}) {
  const [req, setReq] = useState(maxRequests);
  const [tokens, setTokens] = useState(maxOutputTokens ? String(maxOutputTokens) : '');
  const [consec, setConsec] = useState(maxConsecutiveTurns);
  const [deadline, setDeadline] = useState(runDeadlineSeconds ? String(runDeadlineSeconds) : '');
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      <label className="flex flex-col gap-1">
        <span className="text-meta text-ink-3">单场请求上限</span>
        <input
          type="number"
          min={1}
          max={128}
          value={req}
          onChange={(e) => setReq(Math.max(1, Math.min(128, Number(e.target.value) || 32)))}
          className="h-9 rounded-control border border-line bg-field px-2 font-mono text-ui text-ink"
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-meta text-ink-3">单轮最大输出 Tokens</span>
        <input
          type="number"
          min={64}
          max={32768}
          placeholder="不限"
          value={tokens}
          onChange={(e) => setTokens(e.target.value)}
          className="h-9 rounded-control border border-line bg-field px-2 font-mono text-ui text-ink"
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-meta text-ink-3">连续发言上限（轮）</span>
        <input
          type="number"
          min={1}
          max={16}
          value={consec}
          onChange={(e) => setConsec(Math.max(1, Math.min(16, Number(e.target.value) || 3)))}
          className="h-9 rounded-control border border-line bg-field px-2 font-mono text-ui text-ink"
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-meta text-ink-3">单次运行超时（秒）</span>
        <input
          type="number"
          min={5}
          max={600}
          placeholder="默认"
          value={deadline}
          onChange={(e) => setDeadline(e.target.value)}
          className="h-9 rounded-control border border-line bg-field px-2 font-mono text-ui text-ink"
        />
      </label>
      <div className="flex justify-end sm:col-span-2">
        <Button
          size="sm"
          variant="accent"
          disabled={saving}
          onClick={() => {
            const parsedTokens = Number(tokens);
            const parsedDeadline = Number(deadline);
            onSave({
              max_requests: req,
              max_consecutive_turns: consec,
              ...(tokens.trim() && Number.isFinite(parsedTokens)
                ? { max_output_tokens: Math.max(64, Math.min(32768, Math.round(parsedTokens))) }
                : { clear_max_output_tokens: true }),
              ...(deadline.trim() && Number.isFinite(parsedDeadline)
                ? { run_deadline_seconds: Math.max(5, Math.min(600, Math.round(parsedDeadline))) }
                : { clear_run_deadline_seconds: true }),
            });
          }}
        >
          保存用量限制
        </Button>
      </div>
    </div>
  );
}
