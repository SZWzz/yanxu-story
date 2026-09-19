import { beforeEach, describe, expect, it, vi } from "vitest";

// 用假的 fetch 装出 /api/locales 的响应，断言的是**请求序列**与 key 解析语义。
const localeRequests: string[] = [];

vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
  const url = String(input);
  localeRequests.push(url);
  if (url.includes("/api/locales/zh-CN")) {
    return new Response(JSON.stringify({ sidebar: { files: "文件" } }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }
  if (url.includes("/api/locales/en-US")) {
    return new Response(JSON.stringify({ sidebar: { files: "Files", user_files: "Notes" } }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }
  return new Response("{}", { status: 404, headers: { "content-type": "application/json" } });
});

const { initI18n, t, applyTranslations } = await import("@app/i18n");

describe("i18n", () => {
  beforeEach(() => {
    localStorage.clear();
    localeRequests.length = 0;
    applyTranslations({ locale: {}, fallback: {} });
  });

  it("按 locale 预载，且非 en-US 时再取一次 en-US 作为回退", async () => {
    localStorage.setItem("locale", "zh-CN");
    await initI18n();
    expect(localeRequests.map((url) => new URL(url).pathname)).toEqual([
      "/api/locales/zh-CN",
      "/api/locales/en-US",
    ]);
  });

  it("点号路径解析、当前语言优先、缺失时回落英文、都缺时返回 key", async () => {
    localStorage.setItem("locale", "zh-CN");
    await initI18n();
    expect(t("sidebar.files")).toBe("文件");
    expect(t("sidebar.user_files")).toBe("Notes"); // 中文缺这条 → 回落英文
    expect(t("sidebar.not_translated_anywhere")).toBe("sidebar.not_translated_anywhere");
  });

  it("按 {{param}} 展开参数，缺参数时保留占位符字面量", async () => {
    applyTranslations({
      locale: { sidebar: { delete_file_for: "删除 {{name}}" } },
      fallback: {},
    });
    expect(t("sidebar.delete_file_for", { name: "开篇.md" })).toBe("删除 开篇.md");
    expect(t("sidebar.delete_file_for")).toBe("删除 {{name}}");
  });

  it("把 html lang 设成 locale 的主语言子标签", async () => {
    localStorage.setItem("locale", "zh-CN");
    await initI18n();
    expect(document.documentElement.lang).toBe("zh");
  });
});
