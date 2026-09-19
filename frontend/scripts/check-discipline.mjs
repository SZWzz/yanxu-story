#!/usr/bin/env node
// 三条硬纪律的静态检查（设计文档 §8.5）。
// 评审确认的缺陷几乎全部源于这些纪律被违反，因此机器强制，不靠人记住。
//
// 已知边界：本脚本按文本匹配，不做词法分析，因此**注释里的禁用写法同样会命中**——
// `// 不要用 new MutationObserver 删 DOM` 这类说明文字会让门禁变红。
// 这是有意为之的保守选择：剥离注释需要词法级处理，用正则去 `//` 会误伤
// `"https://…"` 这类字符串字面量、反而漏掉真实违规。所以请勿在 src/ 内书写
// 被禁 API 的字面形式（包括注释与文档）。
// 万一被命中（例如某句注释/字符串里确实写了禁用字面量），正确反应是**改写那句话**——
// 换一种不出现禁用字面形式的说法，让门禁重新变绿；而不是放宽本规则或给命中处开豁免。
// 门禁一旦为个别注释开口子，口子只会越开越大，最终谁也不再当真。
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
// 本检查证明"components/react-bits/ 下每个 .ts/.tsx 文件都归入清单内的组件名"：
// 平铺文件按文件名判定；嵌套文件要么是所属组件目录的附属文件（随目录名判定），
// 要么按自身文件名判定。因此目录里的组件名确实都在选用清单内。
// 它**不证明**该组件真的取自上游清单：放到别的目录、或把 Ballpit 改名成
// 清单里的名字，本条都拦不住。要证明来源只能靠评审记录，不靠这个脚本。
//
// 目录约定（该目录尚未创建，此处先定死，避免第一个拷进来的组件就误报）：
//   components/react-bits/<组件名>.tsx      —— 平铺
//   components/react-bits/<组件名>/…        —— folder-per-component
// 组件名判定见 reactBitsComponentName()：
//   平铺：取文件名；附属文件 <组件名>.<后缀> 随其组件判定。
//   嵌套：组件名取**所在组件目录名**（不是路径第一段），且只有附属文件
//         （index / <目录名> / <目录名>.<后缀>）随目录判定；其余文件按自身
//         文件名判定——否则 <组件名>/Ballpit.tsx 会因为目录叫 <组件名> 而被放行。
// 后缀白名单只有 .stories 一项（见 REACT_BITS_AUX_SUFFIXES）：DotField.helpers.tsx、
// DotField.types.ts 不在其列，仍按自身文件名判定，会被检出。
// 根目录下只放组件条目，辅助文件放进组件文件夹内或 src 其他位置——
// 根级 index.ts 桶文件也在拦截之列（它可以 re-export 目录外的组件）。
const REACT_BITS_DIR = "components/react-bits/";
// 附属文件后缀白名单（含前导点）。保持最小：只放真正与组件同名的非组件文件后缀，
// 每加一项都等于扩大一处豁免，必须同时在注释里写明。
const REACT_BITS_AUX_SUFFIXES = [".stories"];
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
 * 求某个 react-bits 路径归属的组件名（调用方保证它以 REACT_BITS_DIR 开头）。
 * 平铺：文件名去掉扩展名；若命中附属后缀则再剥掉后缀。
 * 嵌套：只有 index（含 index.<附属后缀>，如 index.stories）/ <目录名> /
 *       <目录名>.<附属后缀> 算附属文件，归其目录名；
 *       其余文件（如 DotField/Ballpit.tsx）按自身文件名判定，不继承目录豁免。
 * @param {string} filePath
 * @returns {string}
 */
export function reactBitsComponentName(filePath) {
  const segments = filePath.slice(REACT_BITS_DIR.length).split("/");
  const basename = (segments[segments.length - 1] ?? "").replace(/\.tsx?$/, "");
  const stripAuxSuffix = (name) => {
    for (const suffix of REACT_BITS_AUX_SUFFIXES) {
      if (name.endsWith(suffix)) return name.slice(0, -suffix.length);
    }
    return name;
  };
  if (segments.length === 1) return stripAuxSuffix(basename); // 平铺
  const parent = segments[segments.length - 2] ?? "";
  // 先归一（剥附属后缀）再比较，不能拿原始 basename 去比 "index"：否则
  // DotField/index.stories.tsx 会被当成 index.stories 而非 index、误报为清单外组件。
  const normalised = stripAuxSuffix(basename);
  if (normalised === "index" || normalised === parent) return parent;
  return basename; // 非附属文件：按自身文件名判定
}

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
    const componentName = reactBitsComponentName(filePath);
    if (!REACT_BITS_ALLOWLIST.has(componentName)) {
      found.push({
        file: filePath,
        rule: `设计文档 §7.6：components/react-bits/ 内不得放置选用清单外的组件 ${componentName}（本检查只看落位目录，不校验来源）`,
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
  const self = fileURLToPath(import.meta.url);
  try {
    return realpathSync(process.argv[1]) === realpathSync(self);
  } catch {
    // realpath 失败（argv[1] 缺失，或脚本被删/移走后路径已不可解析）时不能一律
    // 吞成 false——那等于静默关掉门禁、退出码 0。退回字面比较：只有 argv[1]
    // 恰好就是本脚本真实路径时才运行 main()。
    // 被测试 import 时 argv[1] 是测试文件路径，字面比较不相等，main() 不会跑。
    return process.argv[1] === self;
  }
}

if (isCliEntry()) main();
