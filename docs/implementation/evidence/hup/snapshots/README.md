# 可恢复基线快照（2026-11-01）

HUP-00 只保存了 sha256 清单，**不能还原旧字节**。这里补一份从现在开始**可恢复**的快照，
供以后逐 node 归因使用（AC37）。

## 内容

| 项 | 值 |
| --- | --- |
| tracked 变更（含未提交修改/删除） | `git stash create` 生成的悬空提交 `e41bbedc6e3bb29de93a4ed18010fe769b3626f7`（**没有** push、没有改 index、没有改工作树） |
| untracked 源文件 | `untracked-sources-20261101.tar.gz`，sha256 `af33cd0f818245a0160488307e8e89b84154c7d2de00a25c8b2f8f97213211f8`（549 个文件，压缩后 6.1 MB） |
| HEAD | `e048c9ea23ffa625a6d0272f69359bbc62190e14` |

## 怎么恢复

```sh
# tracked 差异（在干净 checkout 或临时 worktree 里）
git stash apply e41bbedc6e3bb29de93a4ed18010fe769b3626f7
# 或只取某个文件
git checkout e41bbedc6e3bb29de93a4ed18010fe769b3626f7 -- <path>

# untracked
tar -xzf docs/implementation/evidence/hup/snapshots/untracked-sources-20261101.tar.gz -C <tempdir>
```

## 注意

- 悬空提交可能被 `git gc` 回收；在需要长期保留前先 `git stash store` 或把它打成 patch
  （`git diff e048c9e e41bbedc > snapshot.patch`）。
- 快照里的文件是**当前**（2026-11-01 17:22）状态，不是 HUP-00 之前的状态；它解决“从现在起可归因”，
  不补造实施前证据。
- 不含 `node_modules/`、`frontend/dist/`、`.venv/`、`data/`、`build/`、`test-results/` 等生成物。
