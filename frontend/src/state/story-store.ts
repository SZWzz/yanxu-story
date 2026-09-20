import { create } from "zustand";

/**
 * 故事工作区的**视图态**。
 *
 * 只放视图态：`storyWorkspaceOpen` / `storyWorkspaceView` / `storyWorkspaceActiveSection` /
 * `storyHistoryOpen` 四个字段的名字与默认值逐字取自旧版控制器（各行号见下方注释）。
 * **数据一律不进这里**——十条故事事实各自在 query cache 里（设计 §2.1），
 * 再装一个「一个对象装所有故事事实」的 store 就是总设计 §8 判定的双事实源。
 *
 * 这四个字段在旧版都**不持久化**（不是 localStorage 偏好），所以这里不读写 localStorage。
 */
export type StoryWorkspaceView =
  /** 默认视图：overview（`app.js:573`）。 */
  | "overview"
  /** 项目创建/认领面（`app.js:2794`）。 */
  | "project-setup"
  /** 交付面（`app.js:4609`）。 */
  | "delivery"
  /** 故事工具面（`app.js:4688`；面板本体归计划 4）。 */
  | "tools";

type StoryState = {
  /** 工作区是否打开（`app.js:547`）。 */
  storyWorkspaceOpen: boolean;
  /** 工作区当前面（`app.js:573`）。 */
  storyWorkspaceView: StoryWorkspaceView;
  /**
   * overview 导航当前高亮的段（`app.js:1474`）。
   *
   * 值就是被高亮那一段的 DOM id；「`story-story-control` 命中时记为 `story-canon-boundary`」
   * 这条归并规则**不在这里**实现（那是 domain 的 scroll-spy，计划 §4.1），store 只存最终值。
   */
  storyWorkspaceActiveSection: string;
  /** 历史 `<details id="story-history-disclosure">` 的开合（`app.js:694`、`index.html:5753`）。 */
  storyHistoryOpen: boolean;

  setStoryWorkspaceOpen: (open: boolean) => void;
  setStoryWorkspaceView: (view: StoryWorkspaceView) => void;
  setStoryWorkspaceActiveSection: (sectionId: string) => void;
  setStoryHistoryOpen: (open: boolean) => void;
  resetForTests: () => void;
};

const INITIAL = {
  storyWorkspaceOpen: false,
  storyWorkspaceView: "overview",
  storyWorkspaceActiveSection: "story-continue-writing",
  storyHistoryOpen: false,
} as const;

export const useStoryStore = create<StoryState>((set, get) => ({
  ...INITIAL,

  // 同值不产生新状态：订阅者按引用比较（硬纪律 2 的落地方式），
  // 滚动定位每次都会写一次当前段，写空包会让整条导航无谓重渲染。
  setStoryWorkspaceOpen: (storyWorkspaceOpen) => {
    if (get().storyWorkspaceOpen === storyWorkspaceOpen) return;
    set({ storyWorkspaceOpen });
  },
  setStoryWorkspaceView: (storyWorkspaceView) => {
    if (get().storyWorkspaceView === storyWorkspaceView) return;
    set({ storyWorkspaceView });
  },
  setStoryWorkspaceActiveSection: (storyWorkspaceActiveSection) => {
    if (get().storyWorkspaceActiveSection === storyWorkspaceActiveSection) return;
    set({ storyWorkspaceActiveSection });
  },
  setStoryHistoryOpen: (storyHistoryOpen) => {
    if (get().storyHistoryOpen === storyHistoryOpen) return;
    set({ storyHistoryOpen });
  },

  resetForTests: () => set({ ...INITIAL }),
}));
