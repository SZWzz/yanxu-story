# 前端第三方许可声明

Yanxu Story 本身采用 **AGPL-3.0-or-later** 许可。以下为前端使用的第三方源码与主要运行时依赖（完整依赖树与校验哈希见 `frontend/package-lock.json`）。

## 源码参考与适配

| 来源 | 固定版本 | 许可 | 说明 |
| --- | --- | --- | --- |
| beautiful-ui | `ff0f74d6` | MIT（Copyright (c) 2026 Shane Levine，全文见 [`beautiful-ui-MIT.txt`](beautiful-ui-MIT.txt)） | 部分界面原语与交互模式参考 |
| react-bits | `fcf6679d` | **MIT + Commons Clause v1.0**（Copyright (c) 2026 David Haz，全文见 [`react-bits-MIT-Commons-Clause.txt`](react-bits-MIT-Commons-Clause.txt)） | 改写为 `PanelReveal`；仅随本应用分发，不单独作为组件包对外发布 |

## 主要运行时依赖

| 包 | 版本 | 许可 | 用途 |
| --- | --- | --- | --- |
| `react` / `react-dom` | `^19.3.0` | MIT | 界面运行时 |
| `zustand` | `^5.0.15` | MIT | 状态管理 |
| `@heroui/react` / `@heroui/styles` | `3.2.6` | MIT | 基础交互组件与样式 |
| `@xyflow/react` | `12.12.0` | MIT | 故事关系图谱画布 |
| `iconoir-react` | `^7.12.1` | MIT | 图标库 |
| `clsx` / `tailwind-merge` / `class-variance-authority` | `^2.1.1` / `^3.7.0` / `^0.7.1` | MIT | 样式组合工具 |
| `@codemirror/state` / `view` / `commands` / `language` / `search` / `lang-markdown` | `6.x` | MIT | Markdown 编辑器 |
| `@lezer/markdown` / `@lezer/highlight` | `1.7.2` / `1.2.3` | MIT | 语法解析与高亮 |
| `marked` | `16.4.2` | MIT | Markdown 解析 |
| `dompurify` | `3.4.17` | Apache-2.0 OR MPL-2.0 | 预览 HTML 安全净化 |

> 全部运行时依赖的完整许可原文见 [`frontend-bundled-licenses.txt`](frontend-bundled-licenses.txt)；后端依赖与随包离线浏览器库见 [`yanxu-story-backend-third-party-notices.md`](yanxu-story-backend-third-party-notices.md)。
