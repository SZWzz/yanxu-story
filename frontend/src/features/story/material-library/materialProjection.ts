import type { StoryEntityRow } from '../../../services/story';
import type { MaterialLibraryItem } from '../../../services/storyMaterials';

/**
 * 把列表投影的一行换成正典行（AM15）。
 *
 * 为什么需要它：常态下列表行来自实体列表（另一份读面），但**筛了类型之后**行必须来自
 * 服务端筛过的投影 —— 否则会出现“投影说有三条、界面一条都不显示”（类型信息只在投影里）。
 * 投影带着作者类型、别名与简介，够列表行渲染；投影没有的字段（metadata/created_at/
 * source_stamp）给空值，界面不拿它们做判断。
 */
export function materialProjectionRows(
  items: readonly MaterialLibraryItem[],
  projectId: string,
): StoryEntityRow[] {
  return items.map((item) => ({
    id: item.id,
    project_id: projectId,
    kind: item.kind,
    name: item.name,
    summary: item.summary,
    aliases: item.aliases,
    status: item.status,
    metadata: {},
    revision_id: item.revision_id,
    source_stamp: null,
    created_at: '',
    updated_at: item.updated_at,
  }));
}
