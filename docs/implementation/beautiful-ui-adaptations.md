# beautiful-ui 原语适配台账

本文件记录每次从 `/Volumes/etx/coding/beautiful-ui` 复制原语到 `frontend/src` 时所做的适配动作。
**由人维护**：每复制一个原语就追加一行，并补全图标对照表。

> 与 `docs/implementation/behavior-inventory.md` 的区别：后者由脚本整体覆盖生成，
> 机器生成、生命周期随脚本；本文件是人写的适配决策记录，写进行为清单会被抹掉。

## 固定适配动作（每次复制原语都要做）

1. **`cn` 路径改写**：`@/lib/utils` → `@app/utils/cn`。
   目标文件 `frontend/src/utils/cn.ts`，实现与 beautiful-ui 的 `lib/utils.ts` 等价
   （同为 `twMerge(clsx(inputs))`）。
2. **移除 `"use client"` 指令**：Next.js 专用标记，Vite 下是无害字符串但会污染代码意图。
   源文件没有该指令时记为「不需要（无该指令）」。
3. **图标替换（条件性）**：仅当原语引用了 `@central-icons-react/...` 时才执行，见下节。

> **上游注释逐字保留**：仓库的「中文注释」规则**只适用于新写的代码**，不适用于从
> beautiful-ui 复制进来的原语——那些注释必须与上游一字不差，否则「与上游只差已记录项」
> 这条保证就不成立，而本台账的全部价值正在于这条保证（例：`StatusPill.tsx` 里保留的英文
> 上游注释）。要写中文说明，请写在文件外部或新增行，不要改写上游文字。

## 图标替换规则

`@central-icons-react` 是付费库，需要 `CENTRAL_LICENSE_KEY`，且 `npm install` 时会跑 license 校验，
本项目不采用。引用了它的原语一律替换为 `iconoir-react`（本项目依赖，语义等价的免费图标集）。

**不得机械按名字替换**——必须人工确认语义一致后再替换，并把对照关系记入下表，
避免同一语义在不同组件里用了不同图标。图标只替换「含义」，不改变原有尺寸、颜色与布局类名。

### 图标对照表（`@central-icons-react` 名 → `iconoir-react` 名）

| central-icons 名 | iconoir-react 名 | 语义 | 首次出现于 |
| --- | --- | --- | --- |
| （暂无） | | | |

## 已复制原语

| 原语 | 来源 | 移除 use client | cn 路径改写 | 图标替换 |
| --- | --- | --- | --- | --- |
| StatusPill | atoms/StatusPill.tsx | 不需要（无该指令） | 已完成 | 无图标引用 |

### StatusPill

- 来源：`/Volumes/etx/coding/beautiful-ui/components/atoms/StatusPill.tsx`
- 目标：`frontend/src/components/StatusPill.tsx`，测试：`frontend/src/components/StatusPill.test.tsx`
- 真实契约：**具名导出** `export function StatusPill`；
  props 为 `tone`（`"green" | "orange" | "red" | "accent" | "neutral"`，默认 `"neutral"`）、
  `children`、`dot`（默认 `true`）、`className`。
- 依赖：`class-variance-authority`（`cva` + `VariantProps`）与 `cn`。
- 除固定适配动作外未做任何改动：未重命名、未重排类名、未改动默认值。
