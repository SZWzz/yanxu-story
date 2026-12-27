import { create } from 'zustand';

export interface WritingPreferences {
  fontSize: number;
  lineHeight: number;
  width: number;
  /** 中文首行缩进两字。默认关闭：现有稿件靠空行分段，开了会变成"缩进 + 空行"两道。 */
  indentFirstLine: boolean;
  /** 段间距：在行高之外给每段一点余量，读长稿时段落边界更清楚。 */
  paragraphGap: 'none' | 'small' | 'large';
  /** 打字机模式：光标所在行保持在视口中部，眼睛不用追着屏幕底部跑。 */
  typewriter: boolean;
  /** 聚焦段落：只把光标所在行留亮，其余段落淡化。 */
  focusParagraph: boolean;
  /** 浏览器拼写检查。默认关闭：中文奇幻专有名词容易满屏红线。 */
  spellcheck: boolean;
  /** 轻量 Markdown 格式工具栏（专注模式自动隐藏）。 */
  showFormatToolbar: boolean;
}

export const DEFAULT_WRITING_PREFERENCES: WritingPreferences = {
  fontSize: 16,
  lineHeight: 1.9,
  width: 768,
  indentFirstLine: false,
  paragraphGap: 'none',
  typewriter: false,
  focusParagraph: false,
  spellcheck: false,
  showFormatToolbar: false,
};
const KEY = 'storyide.writing-preferences.v1';
function validated(raw: unknown): WritingPreferences {
  const value = raw && typeof raw === 'object' ? raw as Partial<WritingPreferences> : {};
  return {
    fontSize: [16, 18, 20].includes(value.fontSize ?? 0) ? value.fontSize! : 16,
    lineHeight: [1.7, 1.9, 2.2].includes(value.lineHeight ?? 0) ? value.lineHeight! : 1.9,
    width: [640, 768, 896].includes(value.width ?? 0) ? value.width! : 768,
    indentFirstLine: value.indentFirstLine === true,
    paragraphGap: value.paragraphGap === 'small' || value.paragraphGap === 'large' ? value.paragraphGap : 'none',
    typewriter: value.typewriter === true,
    focusParagraph: value.focusParagraph === true,
    spellcheck: value.spellcheck === true,
    showFormatToolbar: value.showFormatToolbar === true,
  };
}
function readStored(): WritingPreferences {
  try { return validated(JSON.parse(localStorage.getItem(KEY) ?? 'null')); }
  catch { return { ...DEFAULT_WRITING_PREFERENCES }; }
}
export const useWritingPreferences = create<{
  preferences: WritingPreferences;
  hydrate: () => void;
  update: (patch: Partial<WritingPreferences>) => void;
  reset: () => void;
}>((set, get) => ({
  preferences: readStored(),
  hydrate: () => set({ preferences: readStored() }),
  update: patch => {
    const preferences = validated({ ...get().preferences, ...patch });
    try { localStorage.setItem(KEY, JSON.stringify(preferences)); } catch { /* Apply for this session when storage is unavailable. */ }
    set({ preferences });
  },
  reset: () => set({ preferences: { ...DEFAULT_WRITING_PREFERENCES } }),
}));
