import { Button } from '../../../components/ui/Button';

/**
 * 三轴信息入口（AM07）：**人物知情 / 读者揭示 / 模型范围**各自维护。
 *
 * 这一块只做两件事：把三条轴分开说清楚，并给出各自已有的入口。
 * 它不合并语义、不替任何一条轴下结论：没登记就是没登记，不等于“已知”“公开”或“进了模型”。
 */
export const MATERIAL_INFORMATION_AXES: ReadonlyArray<{ id: string; label: string; hint: string }> = [
  {
    id: 'cognition',
    label: '人物知情',
    hint: '某个人物知道、误解或怀疑什么；未登记不等于他知道。',
  },
  {
    id: 'disclosure',
    label: '读者揭示',
    hint: '读者什么时候能看到；未登记不等于已经公开。',
  },
  {
    id: 'model_scope',
    label: '模型范围',
    hint: '模型能不能读到这条资料；与上面两轴各自独立。',
  },
];

export function MaterialInformationControl({
  cognitionCount,
  disclosureCount,
  modelReadable,
  onOpenCognitions,
  onOpenDisclosures,
  onOpenScope,
}: {
  /** 读到了就是条数；这一面还没读就是 `null`（不许把“没读”说成“没登记”）。 */
  cognitionCount: number | null;
  disclosureCount: number | null;
  /** 模型是否读得到；`null` 表示这一面还没读。作者资料默认读不到。 */
  modelReadable: boolean | null;
  onOpenCognitions?: () => void;
  onOpenDisclosures?: () => void;
  onOpenScope?: () => void;
}) {
  const counts: Record<string, number | null> = {
    cognition: cognitionCount,
    disclosure: disclosureCount,
    model_scope: modelReadable === null ? null : (modelReadable ? 1 : 0),
  };
  const actions: Record<string, (() => void) | undefined> = {
    cognition: onOpenCognitions,
    disclosure: onOpenDisclosures,
    model_scope: onOpenScope,
  };
  return (
    <section aria-label="信息范围" className="space-y-1" data-testid="material-information-control">
      <ul className="space-y-1">
        {MATERIAL_INFORMATION_AXES.map((axis) => (
          <li key={axis.id} className="flex flex-wrap items-center gap-1" data-testid={`material-axis-${axis.id}`}>
            <span className="text-meta font-medium text-ink-2">{axis.label}</span>
            <span className="text-meta text-ink-3">
              {axis.id === 'model_scope'
                ? (modelReadable === null ? '未读取' : (modelReadable ? '模型可读' : '仅作者查阅'))
                : counts[axis.id] === null
                  ? '未读取'
                  : (counts[axis.id] as number) > 0 ? `已登记 ${counts[axis.id]} 条` : '还没有登记'}
            </span>
            <span className="text-meta text-ink-3">{axis.hint}</span>
            {actions[axis.id] ? (
              <Button size="xs" variant="quiet" onClick={actions[axis.id]}>维护{axis.label}</Button>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
