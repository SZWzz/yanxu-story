import type { NoteSummary } from "./folder-tree";

export type NoteLookupMaps = {
  byPath: Map<string, string>;
  byPathLower: Map<string, string>;
  byName: Map<string, string>;
  byNameLower: Map<string, string>;
  byEndPath: Map<string, string>;
};

export type MediaLookup = Map<string, string>;

export type LookupMaps = { noteLookup: NoteLookupMaps; mediaLookup: MediaLookup };

const setFirst = (map: Map<string, string>, key: string, value: string) => {
  if (!map.has(key)) map.set(key, value);
};

/**
 * 搬运自 `app.js:7466-7520`。**唯一被授权的改造**：返回值而不是写 `this._noteLookup` /
 * `this._mediaLookup`。
 *
 * 口径说明（旧版数据字段的注释是错的，实现为准）：
 * - 值是笔记的 **URL 路径**（去掉 `.md`），不是 `true`；
 * - 键按「原样」与「小写」分别存进**不同的 Map**，不是统一小写的一张表；
 * - 冲突一律**先到先得**（与 `resolveWikiLink`、`handleInternalLink` 同一条规则）；
 * - 媒体键是**带扩展名**的文件名（小写），笔记键是**去掉 `.md`** 的名称。
 */
export function buildNoteLookupMaps(notes: NoteSummary[]): LookupMaps {
  const noteLookup: NoteLookupMaps = {
    byPath: new Map(),
    byPathLower: new Map(),
    byName: new Map(),
    byNameLower: new Map(),
    byEndPath: new Map(),
  };
  const mediaLookup: MediaLookup = new Map();

  for (const note of notes) {
    const path = note.path;
    const pathLower = path.toLowerCase();
    const name = note.name;
    const nameLower = name.toLowerCase();

    if (note.type !== "note") {
      const filenameWithExt = path.split("/").pop()?.toLowerCase() ?? "";
      setFirst(mediaLookup, filenameWithExt, path);
      continue;
    }

    const nameWithoutMd = name.replace(/\.md$/i, "");
    const nameWithoutMdLower = nameWithoutMd.toLowerCase();
    const urlPath = path.replace(/\.md$/i, "");

    setFirst(noteLookup.byPath, path, urlPath);
    setFirst(noteLookup.byPath, urlPath, urlPath);
    setFirst(noteLookup.byPathLower, pathLower, urlPath);
    setFirst(noteLookup.byPathLower, pathLower.replace(/\.md$/i, ""), urlPath);
    setFirst(noteLookup.byName, name, urlPath);
    setFirst(noteLookup.byName, nameWithoutMd, urlPath);
    setFirst(noteLookup.byNameLower, nameLower, urlPath);
    setFirst(noteLookup.byNameLower, nameWithoutMdLower, urlPath);
    setFirst(noteLookup.byEndPath, `/${nameWithoutMdLower}`, urlPath);
    setFirst(noteLookup.byEndPath, `/${nameLower}`, urlPath);
  }

  return { noteLookup, mediaLookup };
}

/** 搬运自 `app.js:7524-7539`。八级优先级的**顺序**是承重的，不要重排。 */
export function resolveWikiLink(maps: LookupMaps, linkTarget: string): string | null {
  const { noteLookup } = maps;
  const targetLower = linkTarget.toLowerCase();
  return (
    noteLookup.byPath.get(linkTarget) ??
    noteLookup.byPath.get(`${linkTarget}.md`) ??
    noteLookup.byPathLower.get(targetLower) ??
    noteLookup.byPathLower.get(`${targetLower}.md`) ??
    noteLookup.byName.get(linkTarget) ??
    noteLookup.byNameLower.get(targetLower) ??
    noteLookup.byEndPath.get(`/${targetLower}`) ??
    noteLookup.byEndPath.get(`/${targetLower}.md`) ??
    null
  );
}

/** 搬运自 `app.js:7542-7544`。 */
export function wikiLinkExists(maps: LookupMaps, linkTarget: string): boolean {
  return resolveWikiLink(maps, linkTarget) !== null;
}

/** 搬运自 `app.js:7548-7551`。 */
export function resolveMediaWikilink(maps: LookupMaps, mediaName: string): string | null {
  return maps.mediaLookup.get(mediaName.toLowerCase()) ?? null;
}
