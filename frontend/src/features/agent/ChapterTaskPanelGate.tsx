import type { ChapterTaskPanelProps } from './ChapterTaskPanel';
import { ChapterTaskPanel } from './ChapterTaskPanel';
import { CapabilityGate } from '../../components/licensing/CapabilityNotice';

/**
 * 本章任务面板的授权闸门（P1-T04）。
 *
 * 单独一个包装而不是在 Composer 里内联：Composer 有行数上限（`module-size-guard`），
 * 而"这里该不该显示"属于授权面，不属于输入框。
 */
export function ChapterTaskPanelGate(props: ChapterTaskPanelProps) {
  return (
    <CapabilityGate feature="agent.long_tasks">
      <ChapterTaskPanel {...props} />
    </CapabilityGate>
  );
}
