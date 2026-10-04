import type { StoryEntityRow } from '../../../services/story';
import { fetchPlaceProfile, patchPlaceProfile } from '../../../services/storyPlaceProfile';
import { StructuredProfileEditor } from '../profile/StructuredProfileEditor';
import { PLACE_PROFILE_FIELDS } from './placeProfileFields';

export function PlaceProfileEditor({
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
      title="地点档案"
      description="描述环境、特征与进入限制；所属世界和上下级地点以资料关系维护。"
      saveLabel="保存地点档案"
      fields={PLACE_PROFILE_FIELDS}
      fetchProfile={fetchPlaceProfile}
      patchProfile={patchPlaceProfile}
      onEntityReloaded={onEntityReloaded}
    />
  );
}
