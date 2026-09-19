import { createApiClient } from "@app/services/api-client";

let translations: Record<string, unknown> = {};
let fallbackTranslations: Record<string, unknown> = {};

export function applyTranslations(next: {
  locale: Record<string, unknown>;
  fallback: Record<string, unknown>;
}): void {
  translations = next.locale;
  fallbackTranslations = next.fallback;
}

function lookup(source: Record<string, unknown>, key: string): unknown {
  return key.split(".").reduce<unknown>((value, part) => {
    if (value && typeof value === "object") return (value as Record<string, unknown>)[part];
    return undefined;
  }, source);
}

/**
 * 同步取词。
 *
 * 旧版用**同步 XHR** 在首屏渲染前把词表拉齐（index.html:33-77），因此 `t()` 永远同步。
 * 新版用 `await initI18n()` 达到同样的「首屏不闪 key」，但仍然保持 `t()` 同步。
 */
export function t(key: string, params: Record<string, string | number> = {}): string {
  let value = lookup(translations, key);
  // 新界面并非每个语言都已翻译：先回落英文，再暴露 key 本身。
  if (typeof value !== "string") value = lookup(fallbackTranslations, key);
  if (typeof value !== "string") return key;
  return value.replace(/\{\{(\w+)\}\}/g, (_, name: string) => String(params[name] ?? `{{${name}}}`));
}

function preferredLocale(): string {
  const stored = localStorage.getItem("locale");
  if (stored) return stored;
  return (navigator.language || "").toLowerCase().startsWith("zh") ? "zh-CN" : "en-US";
}

/**
 * 首屏前取词。
 *
 * **请求序列必须与旧版一致**：`/api/locales/{locale}`，当 locale 不是 en-US 时再取一次
 * `/api/locales/en-US`。顺序或条数不同，任何把 `page.goto` 纳入录制窗口的 oracle 用例
 * 都会在 locale 请求上对不上——那是**配置差异**，不是行为差异。
 */
export async function initI18n(): Promise<void> {
  const locale = preferredLocale();
  document.documentElement.lang = locale.split("-")[0];
  const api = createApiClient();
  let primary: Record<string, unknown> = {};
  try {
    primary = await api.json<Record<string, unknown>>(`/api/locales/${locale}`);
  } catch {
    primary = {};
  }
  let fallback: Record<string, unknown> = {};
  if (locale !== "en-US") {
    try {
      fallback = await api.json<Record<string, unknown>>("/api/locales/en-US");
    } catch {
      fallback = {};
    }
  }
  applyTranslations({ locale: primary, fallback });
}
