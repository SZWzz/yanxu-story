import type { StoryEntityRow } from '../../../services/story';
import { fetchOrganizationProfile, patchOrganizationProfile } from '../../../services/storyOrganizationProfile';
import { StructuredProfileEditor } from '../profile/StructuredProfileEditor';
import { ORGANIZATION_PROFILE_FIELDS } from './organizationProfileFields';

export function OrganizationProfileEditor({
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
      title="组织档案"
      description="记录组织的宗旨、正式结构与运作方式；成员、总部和隶属关系由资料关系维护。"
      saveLabel="保存组织档案"
      fields={ORGANIZATION_PROFILE_FIELDS}
      fetchProfile={fetchOrganizationProfile}
      patchProfile={patchOrganizationProfile}
      onEntityReloaded={onEntityReloaded}
    />
  );
}
