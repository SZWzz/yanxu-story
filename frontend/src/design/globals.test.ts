// beautiful-ui 基础层契约测试。
//
// globals.css 的 :root/.dark 变量块与 @theme inline 映射块必须完整保留：
// 只保留变量而删掉 @theme inline，bg-ink / shadow-overlay / rounded-window
// 这类 utility 会全部不存在，组件静默失去样式且没有任何报错。
// 用 Vite 的 ?raw 读取源文件，避免引入 node:fs 与对应的 @types/node。
// utility 是否真的生效由 browser-tests/next-design.spec.mjs 负责。
import { describe, expect, it } from "vitest";
import globalsCss from "./globals.css?raw";

/**
 * 全 `src/` 的源文件正文（**排除测试**）。用 Vite 的 `import.meta.glob` 而不是 `node:fs`：
 * 与上面同一条理由（不引 `@types/node`），且 `?raw` 拿到的就是源文件正文。
 */
const SOURCES = import.meta.glob("/src/**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

const SCANNED = Object.entries(SOURCES).filter(([path]) => !path.includes(".test."));

/**
 * 剥掉块注释与行注释。
 *
 * 行注释的规则**故意保守**：`//` 前面紧挨着 `:` 的一律当成 URL（`https://…`）不动。
 * 已知的残留缺口：同一行里「URL 在前、真实违规在后」会被一起吞掉
 * （`const u = "https://a"; const cls = "bg-nope"`）。这个方向是安全的——
 * 它只会**漏报**一行里的第二个违规，不会误报；而按 `//` 一刀切会误伤大量 URL 字面量。
 * 「剥完不能把文件吃掉」由调用处的比值断言兜住。
 */
function stripComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, " ").replace(/(^|[^:])\/\/.*$/gm, "$1");
}

describe("beautiful-ui 基础层契约", () => {
  it("@theme inline 映射块存在", () => {
    expect(globalsCss).toContain("@theme inline");
  });

  it("语义 token 定义存在", () => {
    for (const token of ["--shadow-overlay", "--radius-window", "--font-sans"]) {
      expect(globalsCss, `缺少 ${token}`).toContain(token);
    }
  });

  it("暗色变体块存在", () => {
    expect(globalsCss).toContain(".dark");
  });
});

/**
 * token 名的**存在性**检查。
 *
 * 症状先说清楚：`globals.css` 里没有的 token 名**既不报错也不回退**——
 * - 内联 `var(--nope)`：整条声明在**计算值阶段**失效（元素退回继承值或初始值）；
 * - 类名 `bg-nope`：Tailwind v4 根本不生成这条规则，类名在 DOM 上、样式不存在。
 *
 * 两条路径在 jsdom 里都看不见（jsdom 不加载 CSS），真实浏览器也不报错，所以整套单测可以是绿的。
 * 本仓已经因此踩过两次：`Breadcrumb` 抄了旧版的 `--accent-primary`（两节颜色变得**完全相同**，
 * 只有量计算样式才看得见），以及确认框的红色底 `var(--error)`（按钮实际上没有底色）。
 *
 * 检查范围与口径（逐条对应上面两条路径）：
 * 1. 每个 `var(--x)` 里的 `--x` 必须在 `globals.css` 里有定义；
 * 2. 每个形如 `(bg|text|border|shadow|rounded)-<token 族>…` 的**自有 token 类名**，必须在
 *    `@theme inline` 里映射过（颜色看 `--color-<name>`、阴影看 `--shadow-<name>`、
 *    圆角看 `--radius-<name>`）。Tailwind 的内建类（`text-sm`、`shadow-lg`、`border-t`…）
 *    不在这个族里，因此不会被误报。
 *
 * **注释会被剥掉后再扫**（`stripComments`）。这里与 `scripts/check-discipline.mjs`（禁用的 API
 * 字面形式**连注释一起**命中）**有意不同**：那条纪律防的是「把禁用 API 抄进注释当范例」，
 * 而 token 名出现在注释里正是**说明**——`Breadcrumb.tsx` 的头注释要讲清楚「旧版那几个名字
 * 在新版用的是别的名字」就必须写出旧名字。带注释扫会逼着文档把名字藏起来，那是更坏的结果。
 */
describe("theme token 的存在性（死 token 会静默失效）", () => {
  /** `globals.css` 里所有 `--x:` 定义。 */
  const defined = new Set(Array.from(globalsCss.matchAll(/(--[a-z0-9-]+)\s*:/g), (m) => m[1]));
  /** 能让类名生效的三族映射名（去掉 `--color-` 这类前缀后的名字）。 */
  const usable = new Set(
    Array.from(globalsCss.matchAll(/(--(?:color|shadow|radius)-[a-z0-9-]+)\s*:/g), (m) =>
      m[1].replace(/^--/, ""),
    ),
  );

  /**
   * 自有 token 的族名。`error|light|primary|secondary` 是**旧版样式表**里的名字
   * （`--error` / `--accent-light` / `--accent-primary` / `--text-secondary`），
   * 它们在 `globals.css` 里一个都不存在——加进来是为了让「再抄一次旧版名字」也会红
   * （本轮的 `text-error` / `border-error` 就是这一族，扫出来的地方有 6 个文件）。
   */
  const FAMILY =
    "(accent|ink|line|surface|page|canvas|inset|hover|field|green|orange|red|error|light|primary|secondary)";
  const CLASS_RE = new RegExp(`\\b(bg|text|border|shadow|rounded)-${FAMILY}(-[a-z0-9]+)?\\b`, "g");
  const PREFIX_TO_TOKEN = {
    bg: "color",
    text: "color",
    border: "color",
    shadow: "shadow",
    rounded: "radius",
  } as const;

  it("每个 var(--x) 都在 globals.css 里定义", () => {
    const offenders: string[] = [];
    let checked = 0;
    let keptRatio = 0;
    for (const [path, source] of SCANNED) {
      const code = stripComments(source);
      // 剥注释**不能把文件吃掉**：比值异常说明剥离规则写坏了，之后的检查会静默变空。
      keptRatio += code.length / Math.max(source.length, 1);
      for (const match of code.matchAll(/var\(\s*(--[a-z0-9-]+)/g)) {
        checked += 1;
        if (!defined.has(match[1])) offenders.push(`${path}: var(${match[1]})`);
      }
    }
    expect(keptRatio / SCANNED.length, "剥注释后剩余的正文太少——剥离规则写坏了？").toBeGreaterThan(0.5);
    // **非空转断言**：样式里一个 `var()` 都没有时，上面的循环一次都不执行，
    // 这条检查会静默变成「永远通过」。把「扫到过东西」本身也断言掉。
    expect(checked, "一个 var() 都没扫到——检查已空转，范围写错了？").toBeGreaterThan(0);
    expect(offenders, "引用了 globals.css 里不存在的 token（声明会整条失效）").toEqual([]);
  });

  it("每个自有 token 类名都在 @theme inline 里映射过", () => {
    const offenders: string[] = [];
    let checked = 0;
    for (const [path, source] of SCANNED) {
      for (const match of stripComments(source).matchAll(CLASS_RE)) {
        checked += 1;
        const key = `${PREFIX_TO_TOKEN[match[1] as keyof typeof PREFIX_TO_TOKEN]}-${match[2]}${match[3] ?? ""}`;
        if (!usable.has(key)) offenders.push(`${path}: ${match[0]}`);
      }
    }
    expect(checked, "一个自有 token 类名都没扫到——检查已空转，范围写错了？").toBeGreaterThan(0);
    expect(offenders, "类名没有对应的 --color-*/--shadow-*/--radius-* 映射（Tailwind 不会生成它）").toEqual([]);
  });
});
