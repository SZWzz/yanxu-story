import {
  Collapse,
  EditPencil,
  Expand,
  Folder,
  FolderPlus,
  HomeSimple,
  MediaImage,
  MediaVideo,
  MultiplePages,
  MusicNote,
  NavArrowLeft,
  NavArrowRight,
  Page,
  PagePlus,
  Trash,
} from "iconoir-react";

/**
 * 本切片的图标词汇表——**唯一的图标来源**。
 *
 * 全仓的图标一律从这里取（`iconoir-react`，见 Global Constraints 的图标策略）：不允许
 * emoji、不允许文本字形充当图标、也不允许组件直接 import `iconoir-react`。把 import
 * 收敛到这一个文件，是为了将来换图标集时只改一处；同时也让「这个图标叫什么、在哪儿用」
 * 有一个可读的清单。
 *
 * **不在此列的「文字」继续保持文字**：排序模式提示（`A↓` 那类）、`↑↓` / `↵` / `esc`
 * 键盘提示都是旧版可观测的内容，换成图标会改变文本节点，属于行为偏离。
 *
 * 所有图标在使用处必须带 `aria-hidden="true"`——可访问名由承载它的按钮的 `aria-label`
 * 承担（两者都不能省，否则屏幕阅读器会把图标名念出来）。
 */
export {
  Collapse,
  EditPencil,
  Expand,
  Folder,
  FolderPlus,
  HomeSimple,
  MediaImage,
  MediaVideo,
  MultiplePages,
  MusicNote,
  NavArrowLeft,
  NavArrowRight,
  Page,
  PagePlus,
  Trash,
};

export type MediaKind = "note" | "image" | "audio" | "video" | "document";

/**
 * 媒体类型 → 图标。对应旧版 `getMediaIcon`（`app.js:9172-9181`）。
 *
 * 旧版返回的是 emoji 字面量（`🖼️` / `✏️` / `🎵` / `🎬` / `📄`），新版按约束换成
 * `iconoir-react` 图标。旧版的 `drawing` 一档在本切片的类型联合里并入 `document`
 * （手绘图也走文档图标），因此图标表里没有单独一档。
 *
 * 未知类型返回 `null`（旧版返回空字符串）——调用方据此决定是否渲染图标节点，
 * 「没有图标」与「有一个空图标」在 DOM 上必须能区分。
 */
export function mediaIconFor(type: MediaKind) {
  const icons: Record<MediaKind, typeof Folder> = {
    note: Page,
    image: MediaImage,
    audio: MusicNote,
    video: MediaVideo,
    document: MultiplePages,
  };
  return icons[type] ?? null;
}
