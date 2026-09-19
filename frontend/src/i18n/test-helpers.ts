import { applyTranslations } from "@app/i18n";

/**
 * 把组件用到的 key 装成哨兵值 `«key»`。
 *
 * 用途：断言「可访问名来自 t()，不是硬编码中文」。写死中文字面量的组件拿不到哨兵，
 * 因此这条断言对硬编码是**结构性**失败的，不是靠碰巧对上的字符串。
 */
export function installSentinelDictionary(keys: string[]): void {
  const dict: Record<string, unknown> = {};
  for (const key of keys) {
    const parts = key.split(".");
    let node = dict;
    parts.forEach((part, index) => {
      if (index === parts.length - 1) {
        node[part] = sentinel(key);
        return;
      }
      node[part] ??= {};
      node = node[part] as Record<string, unknown>;
    });
  }
  applyTranslations({ locale: dict, fallback: {} });
}

export function sentinel(key: string): string {
  return `«${key}»`;
}
