import { applyTranslations } from "@app/i18n";

/**
 * 把组件用到的 key 装成哨兵值 `«key»`。
 *
 * 用途：断言「可访问名来自 t()，不是硬编码中文」。写死中文字面量的组件拿不到哨兵，
 * 因此这条断言对硬编码是**结构性**失败的，不是靠碰巧对上的字符串。
 *
 * `overrides` 是给**带占位符**的 key 用的逃生口：哨兵值里没有 `{{name}}` 这类占位符，
 * 于是「参数有没有真的插进去」在哨兵字典下**测不出来**（`t()` 返回的是整串哨兵）。
 * 需要验插值时，用 overrides 把那一两条 key 换成真实词条，其余仍是哨兵——
 * 这样「文案来自词表」与「参数被替换」两条都在同一次断言里成立。
 */
export function installSentinelDictionary(
  keys: string[],
  overrides: Record<string, string> = {},
): void {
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
  for (const [key, value] of Object.entries(overrides)) {
    const parts = key.split(".");
    let node = dict;
    parts.forEach((part, index) => {
      if (index === parts.length - 1) {
        node[part] = value;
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
