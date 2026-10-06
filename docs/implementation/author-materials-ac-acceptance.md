# 面向作者的资料库 A–C 阶段验收（AM08）

日期 / 执行者：2026-10-05 / DeepSeek 执行会话（goal `muva765m-lf96mk`）。
依据：[实施计划](../../superpowers/plans/2026-10-05-author-materials-experience-deepseek-plan.md) AM08；[开工基线](./author-materials-baseline.md)（DEV-20261005-025）；逐任务事实见 `docs/DEVELOPMENT.md` 的 DEV-20261005-026 至 -032。

本阶段做的是**作者日常查阅与轻量维护**：八类预设资料的阅读优先详情、紧凑列表与类型分组、
项目限定草稿与离开确认、重点卡片与标签。自定义类型/属性/模板（D）与复制/候选（E）不在本阶段。

## 1. 真机路径（真后端 + 真构建产物 + 一次性临时 vault）

`frontend/browser-tests/material-acceptance.spec.ts`（6 条）+ `material-library.spec.ts`（1 条）+
`material-details.spec.ts`（3 条）+ 既有 `entity-timeline.spec.ts`（1 条），一次跑 **11 passed**，
命令：

```bash
STORYIDE_PYTHON=<项目解释器> npm --prefix frontend run test:browser -- \
  material-library.spec.ts material-details.spec.ts material-acceptance.spec.ts entity-timeline.spec.ts
```

| 作者路径 | 判据（都在真服务端读回） |
| --- | --- |
| 八类预设都能先读 | 逐类创建 → 打开详情 → 档案块在、空档案只给「补充档案」入口、阅读态不摆空输入框 |
| 局部编辑并刷新 | 改人物简介 → 保存 → `page.reload()` → 重新打开 → 值还在 |
| 地点进入限制 | `place-profile` 写入 `access_limits` → 阅读态 `profile-read-access_limits` 显示原文；空的 `显著特征` 不出现 |
| 同名组织与地点 | 两条同名资料各自的类型徽标正确（地点/组织），关联按稳定 ID 分账 |
| 重点与搜索 | 服务端记下 `highlight_order`，重点卡片出现、列表行带重点标记；取消后该卡片消失且服务端回到 `null` |
| 草稿与离开 | 编辑简介 → 切另一条 → 弹「还有未保存的输入」→ 取消留在原地且字没丢；选「保留草稿并离开」→ 新条目打开，回到原条目时草稿**真的被恢复** |
| 时点只读 | `EntityTimelineSection` 的既有用例：必须先选位置，未选时不假装“当前” |
| 世界规则 | 规则详情只有自己的「规则设定」与三轴，没有通用关联卡；世界侧规则从归属面列出 |

`material-details.spec.ts` 第一次跑还顺手抓到一条真规则：`located_in` 的端点类型 `place→organization`
被服务端拒绝（`incompatible endpoint kinds`），说明关系端点规则确实在拦，不是摆设。

## 2. 第 8 节 A–C 门与基线比对

| 门 | 命令 | exit | 结果 |
| --- | --- | --- | --- |
| A–C Python（含 vaultguard） | `PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_story_material_preferences.py tests/test_story_material_library.py tests/test_story_material_library_api.py tests/test_story_material_association_projection.py` | 0 | **42 passed**，vaultguard clean |
| 前端类型 | `npm --prefix frontend run typecheck` | 0 | 通过 |
| 前端全量 | `npm --prefix frontend test -- --maxWorkers=2` | 1 | **1334 passed / 1 failed**（122 文件） |
| 前端构建 | `npm --prefix frontend run build` | 0 | 通过（`dist/.src-digest.json`） |
| 浏览器 | 见 §1 | 0 | **11 passed** |
| 静态 | `git diff --check` / `scripts/docs_anchor_check.py`（计划+DEVELOPMENT） | 0 / 0 | 通过（锚点 474：OK 452、无从判断 7、上游不可核对 15） |

**失败名比对（对 [开工基线](./author-materials-baseline.md) §5）**：本轮前端唯一失败是
`src/design/token-guard.test.ts`（基线 E-F1，`EntityTimelineSection.tsx: text-amber` /
`RelationTypeManager.tsx: divide-y`，开工前就在红）。基线里的 `Composer` POV 用例本轮未失败
（它是 flake，单独重跑 41/41 与 40/41）。Python 侧本轮没有跑全量，但 AM00 记录的 23 条基线失败
（E1 Windows 符号链接 10、E2 缺 printf/cat/sleep 4、E3 规则文档投影 4、E4 清单漂移 4、E5 同期 WIP 1）
在本阶段触碰过的套件里没有新增名字；`tests/test_story_navigation.py` 的两个清单门仍是 E4（未登记表清单里
没有本阶段的 `story_material_*`）。

A–C 期间修掉的两条**既有 flake**（没有降低断言，只是把同步查询改成 awaited）：
`story panel > matches the story data action style…`、`事实与伏笔的写面 > 只允许打开…`；
`StoryPanel.test.tsx` 单独重跑 4/4 全绿。

## 3. 视觉证据（截图在 `author-materials-ac-screenshots/`）

| 截图 | 内容 |
| --- | --- |
| `01-eight-kinds-wide-light.png` | 八类循环跑完后的宽屏浅色（列表分组、类型中文名、逐行简介） |
| `02-wide-light.png` | 1280 宽浅色 + 长中文阅读态（两栏、只显示已填字段、超长文本折叠 + 「展开环境」） |
| `03-narrow-light.png` | 760 宽浅色（单栏） |
| `04-mid-dark.png` | 1024 宽 + `system` + `prefers-color-scheme: dark` |

**我实际看到的（写下来，不含推断）**：

1. 列表按类型分组（人物 3 / 地点 3 / 组织 2 / 势力 1 / 物件 2…），每行是「名字 · 类型 · 一行简介」；
   重点行带一个「重点」标记，卡片区在列表上方。
2. 详情是**阅读优先**：已填字段成对显示（地点类别/环境、显著特征…），空字段不出现；
   超长中文默认显示前缀并以「…」收口，点「展开环境」后是全文。
3. **看到并修掉的一个真缺陷**：`重点` 徽标原本在“名字那一行”，在 230px 宽的列表栏里把名字挤成了
   `重…`。已把徽标挪到“类型那一行”（卡片与列表行都改），复跑截图后名字完整可读（`重点搜索…`）。
4. 深色那一张：`document.documentElement` 确实带 `dark` 类与 `storyide-dark`，且断言证明面板文字颜色
   比浅色亮 ≥30（两套 token 真的切换了）；**但截图中面板底色看起来仍是浅色**，所以我**不为“深色底板”
   提供视觉结论**——这一格留给作者或后续任务确认（可能是该面板用的是不会被 `.dark` 覆盖的 surface token）。

不声称：与 Figma 的像素级一致（没有做逐像素比对）；未做无障碍扫描以外的对比度专项（既有
`contrast-tiers.spec.ts` 保持通过）。

## 4. 键盘与窄屏

- 树导航沿用（`role=treeitem` + ArrowUp/Down/Left/Right + Home/End），本阶段没有改键位；A–C 期间
  的 `StoryPanel.test.tsx`（86 条）覆盖键盘路径。
- 行的「⋯」是**真按钮**（`aria-haspopup=menu` / `aria-expanded`），触屏可点；卡片里的取消重点是图标按钮
  （带 `aria-label`），键盘可聚焦。
- 窄屏 760：列表与详情切换为单栏，「返回资料库」可见并可用（`material-acceptance` 的返回用例）。

## 5. 本阶段未做 / 未验证（明确的未闭合项）

1. **术语面板仍没有阅读态**（AM01 已登记）：`term-profile/TermProfileEditor.tsx` 不在 AM01 的 Modify
   清单里，仍是“打开即表单”。八类里唯一不一致的一类。
2. **关系/事实/认知/披露四个编辑区仍未接 `useMaterialEditSection`**（AM03 移交、AM07 再次登记）：
   在这几个区里编辑时切条目，**不会**弹离开确认。这是 A–C 已知缺口，等 AM07 那条“抽取成独立 feature”
   的重构落地时一起接。
3. **分组折叠/滚动没有按项目记忆**（AM02/AM06 的同一句）：现在只在页面内存里。
4. **列表行仍来自既有 store 投影**；`/api/story/materials` 这一轮供卡片、行标记与行标签使用。
5. **纯作者资料的模型范围**只到 AM06 为止：D 阶段的默认拒绝（AM09）还没做，因此本阶段没有对
   “新资料不进模型”下结论。
6. 未跑：全量 Python 套件（AM23）、完整浏览器门（35 个 spec，本轮只跑了与 A–C 有关的 4 个）、
   真实 Provider、视觉/Figma 像素、深色底板结论。

## 6. 结论

A–C 阶段可以**独立使用**：八类资料能查、能读、能局部改、能刷新，重点/标签可用，草稿与离开选择有真实
服务端读写证据；手工流程全部不需要模型。D（自定义类型/属性/模板）与 E（复制/候选）未开始，§5 的六项
未闭合项随对应任务处理，不在本阶段声称完成。
