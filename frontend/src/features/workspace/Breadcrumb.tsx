import { t } from "@app/i18n";
import { homepageBreadcrumb } from "./homepage";

type BreadcrumbProps = {
  /** 当前首页目录（`''` = 项目根）。 */
  folderPath: string;
  /** 点某一节：`path` 就是那一节的落点（根那节是 `''`）。 */
  onNavigate: (path: string) => void;
};

/**
 * 首页面包屑（旧版 `index.html:9031-9048`）。
 *
 * 与旧版逐条对齐：
 * - 根名取 `homepage.title`，段间分隔符是**斜杠文本** `/`（旧版是 `<span x-show="index > 0">`）；
 * - 当前目录加粗（`font-weight: 600`）+ accent 色，其余节用次级文字色——旧版是内联 `:style`
 *   的两个分支，这里同样写成内联样式。
 *
 * **变量名不能用旧版那一套（实测踩到的坑）**：旧版 `index.html` 的内联样式写的是
 * `var(--accent-primary)` / `var(--text-secondary)`，那是**冻结旧版样式表**里的名字；
 * 新版的 token 在 `src/design/globals.css` 里叫 `--accent` / `--ink-2`（`--color-*` 只是
 * Tailwind v4 的别名）。`var()` 引用一个不存在的自定义属性时，这条声明在计算值阶段
 * **整条失效**（不是回落到某个默认色），元素于是继承父节点的颜色——`font-weight` 却照常生效，
 * 所以「加粗了但没变色」在 jsdom 里和真实浏览器里都**不报错**，只能量计算样式才看得见。
 * 本组件第一版就是抄了旧版的变量名，浏览器实测两节的 `color` 完全相同（都是 `--ink-2`），
 * 改成新版 token 后当前节是 `oklch(0.626 0.205 254.947)`（accent）、其余节是 `--ink-2`。
 *
 * **与旧版的唯一形态差异（有意）**：旧版每一节是 `<span @click>`——键盘不可达、
 * 也不是按钮。这里换成 `<button>`：可访问名就是节名本身（`首页` / `第一卷`），
 * 与旧版文本节点的内容一致，因此按名字定位的行为不变。`aria-current="page"` 标出当前节
 * （本仓既有的「当前位置」形态，见 `mobile-bottom-tab` 与 `react/app/WorkspaceNav.tsx`）。
 */
export default function Breadcrumb({ folderPath, onNavigate }: BreadcrumbProps) {
  const crumbs = homepageBreadcrumb(folderPath, t("homepage.title"));

  return (
    <div className="mb-4 flex items-center gap-2 text-sm text-ink-2">
      {crumbs.map((crumb, index) => {
        const current = crumb.path === folderPath;
        return (
          <div key={crumb.path || "__homepage_root__"} className="flex items-center gap-2">
            {index > 0 && (
              <span aria-hidden="true" className="text-xs text-ink-3">
                /
              </span>
            )}
            <button
              type="button"
              data-crumb-path={crumb.path}
              aria-current={current ? "page" : undefined}
              onClick={() => onNavigate(crumb.path)}
              style={
                current ? { color: "var(--accent)", fontWeight: 600 } : { color: "var(--ink-2)" }
              }
              className="cursor-pointer hover:underline"
            >
              {crumb.name}
            </button>
          </div>
        );
      })}
    </div>
  );
}
