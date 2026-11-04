import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';

const SUMMARY_HINTS: Record<string, string> = {
  character: '用一段话介绍人物；性格、目标和经历可在下方「人物设定」分项补充。',
  place: '概括地点的环境与用途；具体特点可在下方档案中分项补充。',
  location: '概括地点的环境与用途；具体特点可在下方档案中分项补充。',
  organization: '可先写简要说明；具体成员关系作为关系单独维护。',
  faction: '可先写简要说明；具体成员关系作为关系单独维护。',
  world: '用一段话概括世界；具体设定可在下方档案中分项补充。',
  world_rule: '先用一段话概括规则；适用范围、条件、效果与例外在下方分项维护。',
  object: '可先写简要说明；明确的归属关系可在下方登记。',
  item: '可先写简要说明；明确的归属关系可在下方登记。',
  term: '可先用一段话解释含义和使用边界。',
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
  const hint = SUMMARY_HINTS[kind] ?? '用一段话记录这条资料的主要设定。';
  return (
    <div className="space-y-2">
      <ProjectTextField
        label="名称"
        ariaLabel="资料名称"
        value={name}
        onChange={onNameChange}
        inputClassName="bg-surface"
      />
      <ProjectTextAreaField
        label="简介"
        ariaLabel="资料简介"
        value={summary}
        onChange={onSummaryChange}
        rows={3}
        description={hint}
        textareaClassName="bg-surface"
      />
    </div>
  );
}
