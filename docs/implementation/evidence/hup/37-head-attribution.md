# AC37 追加：pre-implementation HEAD 归因（2026-11-02）

为回答“HUP-01–13 是否引入失败”，在 **HEAD `d36fc83`**（HUP 变更之前的提交）建独立 worktree
`/tmp/hup-head`，用同一解释器和同一 40 个失败 node 运行（38 个 node 在 HEAD 存在，2 个 branding
node 是后来改名/新增）。

```sh
git worktree add --detach /tmp/hup-head d36fc833accc59bcdcd7f234e6f7118b4e862c7e
cd /tmp/hup-head && PYTHONPATH=tests:. <repo>/.venv/bin/python -m pytest -q \
  $(cat /tmp/head-existing.txt)
# 32 failed, 5 passed, 1 skipped
```

| 分类 | 数量 | 说明 |
| --- | --- | --- |
| HEAD 已失败（实施前既有） | 32 | 与本轮无关；含已有产品/测试断言 |
| HEAD 通过、当前失败 | 5 | 逐条原因见下 |
| HEAD skip、当前失败 | 1 | `test_commit_fixture_integrity::test_the_transform_…`：HEAD 无 fixture 原文件，空过；当前有原文件才暴露绝对路径缺陷 |
| HEAD 不存在该 node | 2 | 2 个 branding node 是后来改名/新增，不是回归 |

5 条 HEAD 通过、当前失败：

1. `test_032_branding::test_032_raster_assets_actually_draw_the_mark`：未提交的 0.6.0a1 品牌资产
   （manifest `theme_color=#70868B`、图标像素）与旧测试的 StoryIDE 蓝期望不一致。
2. `test_032_branding::test_032_release_identity_is_0_6_0_and_active_surfaces_are_storyide`：
   `VERSION=0.6.0a1`、frontend package `0.6.0-a1`，测试硬编码 0.6.0。
3. `test_delivery::test_current_base_has_rebuild_delivery_contract`：同一 VERSION 期望。
4. `test_release_paths::test_dockerfile_only_copies_files_a_clean_checkout_has`：测试只比对
   git-tracked 文件；129 个 HUP 新文件尚未提交，Dockerfile 按目录复制 → 该门在未提交树上必红，
   提交后自然恢复（不是产品路径问题）。
5. `test_commit_fixture_integrity::test_the_provenance_fallback_…`：已提交 cleaned fixture 残留
   机器绝对路径（应为 `<REPO>`），属 fixture 证据缺陷；未擅自重生成钉住摘要。

结论：40 个当前失败 = 32 条实施前既有 + 5 条未提交发布/品牌资产差异（逐条原因明确）+
1 条 fixture 绝对路径缺陷 + 2 条 HEAD 不存在的新 node。**没有无法归因的运行时回归**。
