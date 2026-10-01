const SUMMARY_COPY: Record<string, { label: string; hint: string }> = {
  character: { label: '性格、喜好与目标', hint: '可先写一段人物简述；关系和认知在各自的卡片中维护。' },
  place: { label: '环境、用途与特点', hint: '地点说明保存在这条资料中；相关人物关系可在下方登记。' },
  location: { label: '环境、用途与特点', hint: '地点说明保存在这条资料中；相关人物关系可在下方登记。' },
  organization: { label: '组织宗旨、成员与结构', hint: '可先写简要说明；具体成员关系作为关系单独维护。' },
  faction: { label: '组织宗旨、成员与结构', hint: '可先写简要说明；具体成员关系作为关系单独维护。' },
  world: { label: '设定范围、限制与例外', hint: '可先写完整的一段设定；故事内时点和人物认知分别登记。' },
  world_rule: { label: '规则范围、限制与例外', hint: '可先写完整的一段规则；故事内时点和人物认知分别登记。' },
  object: { label: '用途、特性与归属位置', hint: '可先写简要说明；明确的归属关系可在下方登记。' },
  item: { label: '用途、特性与归属位置', hint: '可先写简要说明；明确的归属关系可在下方登记。' },
  term: { label: '含义与适用范围', hint: '可先用一段话解释含义和使用边界。' },
};

export function EntityEditorFields({
  kind,
  name,
  summary,
  onNameChange,
  onSummaryChange,
}: {
  kind: string;
  name: string;
  summary: string;
  onNameChange: (value: string) => void;
  onSummaryChange: (value: string) => void;
}) {
  const summaryCopy = SUMMARY_COPY[kind] ?? { label: '简介', hint: '用一段话记录这条资料的主要设定。' };
  return (
    <div className="space-y-2">
      <label className="block text-[11px] text-ink-3">
        名称
        <input
          aria-label="资料名称"
          className="mt-1 w-full rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
          value={name}
          onChange={(event) => onNameChange(event.target.value)}
        />
      </label>
      <label className="block text-[11px] text-ink-3">
        {summaryCopy.label}
        <textarea
          aria-label="资料简介"
          className="mt-1 min-h-16 w-full resize-y rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
          value={summary}
          onChange={(event) => onSummaryChange(event.target.value)}
        />
        <span className="mt-1 block text-[11px] text-ink-3">{summaryCopy.hint}</span>
      </label>
    </div>
  );
}
