import { QueryClient } from "@tanstack/react-query";

/**
 * 默认值刻意与旧版的可观察行为对齐，三点都要保留注释，因为三点各自防一类假通过：
 * - `retry: false`：旧版不重试。开重试会在 oracle 里给**失败路径**多出请求，
 *   而那正是最需要看清楚的路径（旧版不重试 → 新版也不能重试，否则两侧 trace 必然不同）。
 * - `refetchOnWindowFocus: false`：旧版没有聚焦重取。开了会在录制窗口外多打请求。
 * - `staleTime` 给一个有限的窗口：列表数据在同一次操作序列内不被无谓重取，
 *   但项目切换靠 query key 自然隔离，不依赖过期时间。
 * - `refetchOnMount: false`：**挂载即取数是 React Query 的默认行为，而旧版只在明确的动作上
 *   取数。** 任何组件的重新挂载（面板切换、条件渲染、后续计划里的抽屉）只要发生在
 *   `staleTime` 过期之后，就会多打一次请求——那是一条会被 oracle 报出来的假差异，
 *   而且极难查（请求发得对、数据也对，只是多发了一次）。
 *   显式 `invalidateQueries` / `removeQueries` 仍会重取，失败恢复路径不受影响。
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        refetchOnWindowFocus: false,
        refetchOnMount: false,
        staleTime: 30_000,
      },
    },
  });
}
