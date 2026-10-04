import type { StoryEntityRow } from '../../../services/story';
import { fetchFactionProfile, patchFactionProfile } from '../../../services/storyFactionProfile';
import { StructuredProfileEditor } from '../profile/StructuredProfileEditor';
import { FACTION_PROFILE_FIELDS } from './factionProfileFields';

export function FactionProfileEditor({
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
      title="势力档案"
      description="描述势力的立场、目标、影响范围和行动方式；盟友、对手与成员以资料关系维护。"
      saveLabel="保存势力档案"
      fields={FACTION_PROFILE_FIELDS}
      fetchProfile={fetchFactionProfile}
      patchProfile={patchFactionProfile}
      onEntityReloaded={onEntityReloaded}
    />
  );
}
