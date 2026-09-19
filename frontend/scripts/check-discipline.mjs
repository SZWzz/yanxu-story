#!/usr/bin/env node
// 三条硬纪律的静态检查（设计文档 §8.5）。
// 评审确认的缺陷几乎全部源于这些纪律被违反，因此机器强制，不靠人记住。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { extname, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL("..", import.meta.url));
const SRC = resolve(frontendRoot, "src");

const RULES = [
  {
    rule: "硬纪律 1：禁止 MutationObserver 删除旧 DOM",
    test: (source) => /new\s+MutationObserver/.test(source),
  },
  {
    rule: "硬纪律 2：禁止定时器驱动的状态广播",
    test: (source) => /setInterval\s*\(/.test(source),
  },
];

const SERVICE_RULE = {
  rule: "services 层必须经 api-client 访问网络，不得直接调用 fetch",
  test: (source) => /(^|[^.\w])fetch\s*\(/.test(source),
};

// 设计文档 §7.6：react-bits 组件只能从选用清单导入，以静态检查强制。
// 复制来的组件统一放在 components/react-bits/，因此按目录内文件名比对白名单。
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
  if (filePath.startsWith("components/react-bits/")) {
    const name = (filePath.split("/").pop() ?? "").replace(/\.tsx?$/, "");
    if (!REACT_BITS_ALLOWLIST.has(name)) {
      found.push({
        file: filePath,
        rule: `设计文档 §7.6：react-bits 组件 ${name} 不在选用清单内`,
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
  const violations = [];
  for (const file of walk(SRC)) {
    const rel = relative(SRC, file);
    violations.push(...findViolations(rel, readFileSync(file, "utf8")));
  }
  if (violations.length === 0) {
    console.log("三条硬纪律检查通过");
    return;
  }
  for (const { file, rule } of violations) console.error(`src/${file}: ${rule}`);
  console.error(`\n共 ${violations.length} 处违规`);
  process.exitCode = 1;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main();
