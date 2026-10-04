import type { StoryEntityRow } from '../../../services/story';
import { fetchWorldProfile, patchWorldProfile } from '../../../services/storyWorldProfile';
import { StructuredProfileEditor } from '../profile/StructuredProfileEditor';
import { WORLD_PROFILE_FIELDS } from './worldProfileFields';

export function WorldProfileEditor({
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
      title="世界资料"
      description="补充世界整体的时代、地理与社会背景；具体规则由世界规则资料分别维护。"
      saveLabel="保存世界资料"
      fields={WORLD_PROFILE_FIELDS}
      fetchProfile={fetchWorldProfile}
      patchProfile={patchWorldProfile}
      onEntityReloaded={onEntityReloaded}
    />
  );
}
