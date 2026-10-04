import type { StoryEntityRow } from '../../../services/story';
import { fetchObjectProfile, patchObjectProfile } from '../../../services/storyObjectProfile';
import { StructuredProfileEditor } from '../profile/StructuredProfileEditor';
import { OBJECT_PROFILE_FIELDS } from './objectProfileFields';

export function ObjectProfileEditor({
  projectId,
  entity,
  onEntityReloaded,
}: {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
}) {
  return (
    <StructuredProfileEditor
      projectId={projectId}
      entity={entity}
      title="物件档案"
      description="描述类别、外观、用途与限制；持有、转移、损坏和出现位置以关系、事件及证据维护。"
      saveLabel="保存物件档案"
      fields={OBJECT_PROFILE_FIELDS}
      fetchProfile={fetchObjectProfile}
      patchProfile={patchObjectProfile}
      onEntityReloaded={onEntityReloaded}
    />
  );
}
