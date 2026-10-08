# 已验证的 Figma token 映射

仅记录 join 原本按值推测、随后通过实际渲染确认的映射。

| FigmaName | ref |
| --- | --- |
| page | page-v2 |

2026-10-07：蓝图工作面 `19:2354` / `20:2751` 的 page 对应
`frontend/src/design/globals.css` 的 `--color-page-v2`；发出 `bg-page-v2`。
该 token 引用 `--figma-v2-page`，浅深色分别随现有主题切换。已检查全书与章节的
1440px 渲染、390px 浅深色渲染，与 Figma page 的语义和当前色值一致。
