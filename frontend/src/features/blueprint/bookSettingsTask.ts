import type { BookSelection } from '../agent/chapterTask';
import { withMaterial } from './BlueprintAgentActions';

export function bookSettingsTask(bookSelection: BookSelection, excerpt?: string) {
  return {
    title: '拟定全书设定',
    text: withMaterial('请拟定全书蓝图提案，只改我选中的设定，交给我审阅。其他内容保留原样。', excerpt),
    candidateOnly: true,
    bookSelection,
  };
}
