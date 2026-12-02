# 蓝图采用状态的两个问题：诊断与修复

2026-11-24。作者反馈两个症状：

1. 「蓝图上实际已经采用设定了，为什么还是显示未采用」
2. 「蓝图采用的状态需要刷新网页才会重新显示正确的」

## 结论

**症状 2 是真 bug**（已修）。**症状 1 不是 bug，是文案误导**（已改文案）。

| 症状 | 性质 | 修法 |
| --- | --- | --- |
| 显示「未采用」 | 数据准确，文案误导 | 「旧章规划（未采用）」→「有内容，尚未采用」 |
| 要刷新网页才对 | 真 bug | `onRefresh` 只重读内容面，补上重读章节列表 |

## 症状 1：为什么显示「未采用」

### 诊断过程

先确认后端算的是什么。第一章：

```
alignment: adopted
adopted_revision_id: blueprint_rev_0f36d8c4a61943b39c3055686d3ca233
```

后端**算对了**。再看第三章：

```
blueprint keys: ['schema_version', 'purpose', 'direction', 'outline', ...]
adopted_revision_id: None
台账 heads: 0
台账 revisions: 0
```

第三章的蓝图内容**在 `contract.blueprint` 里**，但**台账里没有任何 revision** ——
说明它是通过别的入口（早期版本 / 文档同步）写进去的，从未走过「采用」流程。

### 根因

`backend/story_blueprint_service.py:205`：

```python
elif content["goals"] or content["purpose"] or content["direction"]:
    # 蓝图之前的旧章：保留旧 goals 与 ID，但不宣称这是作者采用过的版本。
    alignment = ALIGNMENT_LEGACY
```

`legacy` 的语义是「蓝图之前的旧章」—— **数据上准确**：内容在，但没有采用记录。

### 真正的问题在文案

前端 `ALIGNMENT_WORDS.legacy` 原来写的是「旧章规划（未采用）」。

作者看到自己写的设定还在，却被标成「未采用」，会以为设定丢了。
这一档的真实含义是「内容在，但没走过采用流程」。

**改成「有内容，尚未采用」**，并保留「打开本章蓝图核对」的下一步提示。

### 数据核对

真实 vault 的 10 章：

| 章 | goals | blueprint 键 | 有内容 | 显示 |
| --- | --- | --- | --- | --- |
| 第一章 | 4 | 9 | 是 | 已采用 |
| 第二章 | 4 | 0 | 是 | 有内容，尚未采用 |
| 第三章 | 4 | 8 | 是 | 有内容，尚未采用 |
| 第四章 | 4 | 0 | 是 | 有内容，尚未采用 |
| 第五章 | 5 | 4 | 是 | 有内容，尚未采用 |
| 第六章 | 5 | 6 | 是 | 有内容，尚未采用 |
| 第七–十章 | 0 | 0 | 否 | 尚未开始 |

文案与数据完全对得上。

## 症状 2：为什么要刷新网页

### 根因

`BlueprintWorkspace.tsx` 有三处 `onRefresh`，全都只重读**内容面**：

```tsx
onRefresh={() => { void loadCurrent(projectId, scopeKey); }}
```

采用成功后 `BlueprintEditor` 调 `onRefresh()` —— 内容面变了，但左侧章节列表的
`alignment` 还是上一次 `loadChapters` 的快照。所以列表要等整页刷新才更新。

### 修法

抽一个 `refreshBlueprint`，**同时**重读列表与内容面，三处都用它：

```tsx
const refreshBlueprint = useCallback(() => {
  void loadChapters(projectId, null);
  void loadCurrent(projectId, scopeKey);
}, [loadChapters, loadCurrent, projectId, scopeKey]);
```

### 验证

真实应用上记录 `/blueprints/chapters` 的请求次数：

```
点刷新前: 1 次
点刷新后: 2 次   ← 列表真的重读了
```

## 判据

新增 `BlueprintWorkspace.test.tsx` 一条：

> 采用成功后重读章节列表，不只重读内容面

它断言「触发内容面重读之后，`fetchBlueprintChapters` 的调用次数增加」。
修之前红（只调 `loadCurrent`），修之后绿。

## 验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend run lint` | 0 error / 34 warning |
| `npm --prefix frontend test` | **2014 用例全通过**（基线 2013，+1） |
| `npm --prefix frontend run build` | 通过，357 产物文件 |

真实应用实测：10 章的显示状态与数据完全一致；刷新链路生效。

## 一个留给作者的判断

那 5 章「有内容，尚未采用」的蓝图，是**早期写进去的**（没有采用记录）。
现在有两个选择：

1. **保持现状**：作者打开每章蓝图，核对后点「采用此版本」—— 会生成正式 revision。
2. **批量回填**：写一个迁移，把现有 `contract.blueprint` 内容补成 revision 并标为已采用。

第 2 个选项要动数据，且「回填的采用」与「作者真的核对过的采用」语义不同 ——
**我没有替作者做这个决定**。如果要做，需要作者明确授权。
