#!/usr/bin/env node
// 三条硬纪律的静态检查（设计文档 §8.5）。
// 评审确认的缺陷几乎全部源于这些纪律被违反，因此机器强制，不靠人记住。
import { readdirSync, readFileSync, realpathSync, statSync } from "node:fs";
import { extname, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL("..", import.meta.url));
const SRC = resolve(frontendRoot, "src");

const RULES = [
  {
    rule: "硬纪律 1：禁止 MutationObserver 删除旧 DOM",
    // 允许 window. / globalThis. 作用域前缀，以及 `(window as any)["MutationObserver"]`
    // 这类防御性拼写——它们照样是 new 出观察者，不能因为多写了前缀就漏掉。
    // 不 new 的合法用法（特性探测、比较、传递给别的 API）不受影响。
    test: (source) =>
      /new\s+(?:(?:window|globalThis)\s*\.\s*|\(\s*(?:window|globalThis)[^)]*\)\s*\.?\s*)?\[?\s*["']?MutationObserver/.test(
        source,
      ),
  },
  {
    rule: "硬纪律 2：禁止定时器驱动的状态广播",
    test: (source) => /setInterval\s*\(/.test(source),
  },
];

const SERVICE_RULE = {
  rule: "services 层必须经 api-client 访问网络，不得直接调用 fetch",
  // 房子风格就是 globalThis.fetch（见 react/services/api-client.ts），所以作用域前缀
  // （globalThis/window/self）必须一并算作违规，否则照抄本仓既有写法即可绕过。
  // 前面的 (^|[^.\w]) 保证只匹配裸调用：api.fetch(...)、prefetch(...)、
  // 以及 `globalThis.fetch.bind(...)` 这种只取引用不调用的写法都不算违规。
  test: (source) => /(^|[^.\w])(?:(?:globalThis|window|self)\.)?fetch\s*\(/.test(source),
};

// 设计文档 §7.6：react-bits 组件只能从选用清单导入，以静态检查强制。
//
// 本条检查的是**落位目录约定**，不是来源：react-bits 组件是复制进仓的源码，
// 而不是从某个包里 import 的，所以没有任何 import 说明符能反推它的出处——
// 这里做不了 import 站点检查（写了也只能空转），故不做。
// 本检查证明"components/react-bits/ 里的组件名在选用清单内"，
// 它**不证明**该组件真的取自上游清单：放到别的目录、或把 Ballpit 改名成
// 清单里的名字，本条都拦不住。要证明来源只能靠评审记录，不靠这个脚本。
//
// 目录约定（该目录尚未创建，此处先定死，避免第一个拷进来的组件就误报）：
//   components/react-bits/<组件名>.tsx      —— 平铺
//   components/react-bits/<组件名>/…        —— folder-per-component
// 组件名取路径第一段；同名附属文件（<组件名>.stories.tsx 等）随其组件判定。
// 根目录下只放组件条目，辅助文件放进组件文件夹内或 src 其他位置——
// 根级 index.ts 桶文件也在拦截之列（它可以 re-export 目录外的组件）。
const REACT_BITS_DIR = "components/react-bits/";
const REACT_BITS_ALLOWLIST = new Set([
  // TextAnimations
  "CountUp", "BlurText", "ShinyText", "GradientText", "RotatingText",
  // Components
  "AnimatedList", "Folder", "Stepper", "SpotlightCard", "BorderGlow",
  // Micro
  "SlideCommit", "HoldButton", "SwipeToast", "WarmTooltip", "StatusMark",
  // Backgrounds（仅 7 个零重依赖组件中的 4 个，且须 React.lazy 加载）
  "DotField", "ShapeGrid", "Waves", "ShapeWaves",
]);

/**
 * @param {string} filePath 相对 frontend/ 的路径，用于判定适用范围
 * @param {string} source
 * @returns {Array<{file: string, rule: string}>}
 */
export function findViolations(filePath, source) {
  const found = [];
  // 检查脚本自身的测试夹具会包含被禁模式，必须排除。
  if (filePath.includes(".test.")) return found;
  for (const { rule, test } of RULES) {
    if (test(source)) found.push({ file: filePath, rule });
  }
  if (filePath.startsWith("services/") && SERVICE_RULE.test(source)) {
    found.push({ file: filePath, rule: SERVICE_RULE.rule });
  }
  if (filePath.startsWith(REACT_BITS_DIR)) {
    const segment = (filePath.slice(REACT_BITS_DIR.length).split("/")[0] ?? "")
      .replace(/\.tsx?$/, "") // 平铺文件：去掉扩展名
      .replace(/\.stories$/, ""); // 附属文件：与其组件同名
    if (!REACT_BITS_ALLOWLIST.has(segment)) {
      found.push({
        file: filePath,
        rule: `设计文档 §7.6：components/react-bits/ 内不得放置选用清单外的组件 ${segment}（本检查只看落位目录，不校验来源）`,
      });
    }
  }
  return found;
}

function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = resolve(dir, name);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if ([".ts", ".tsx"].includes(extname(name))) out.push(full);
  }
  return out;
}

function main() {
  const files = walk(SRC);
  const violations = [];
  for (const file of files) {
    const rel = relative(SRC, file);
    violations.push(...findViolations(rel, readFileSync(file, "utf8")));
  }
  if (violations.length === 0) {
    // 打印扫描文件数：空转（扫了 0 个文件）与干净必须能区分开。
    console.log(`三条硬纪律检查通过（已扫描 ${files.length} 个文件）`);
    return;
  }
  for (const { file, rule } of violations) console.error(`src/${file}: ${rule}`);
  console.error(`\n共 ${violations.length} 处违规（已扫描 ${files.length} 个文件）`);
  process.exitCode = 1;
}

// 经符号链接调用时 process.argv[1] 是链接字面路径，而 import.meta.url 已被 Node
// 解析成真实路径，直接字符串比较会不相等——main() 不运行，退出码 0、无任何输出，
// 整个门禁被静默关掉。两边都做 realpath 归一化。
function isCliEntry() {
  try {
    return realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return false;
  }
}

if (isCliEntry()) main();
