# 备份、升级与恢复

备份、升级与恢复用于保护项目数据：项目 ZIP 备份与恢复；`yanxu-story diagnose` / `preflight` / `upgrade` 检查并生成新 vault 与预升级 SQLite 快照；`restore` 从项目 ZIP 恢复到新目录。升级不会替换源 vault。

## 适合什么时候打开

- 升级版本、迁移 vault 或换机前。
- 需要确认当前 vault 的 schema、备份与可升级状态。
- 需要从项目 ZIP 恢复到一个新目录。
- 需要保留原 vault 作为整体回退副本。
- 需要确认备份年龄与是否需要备份。

## 入口在哪里

- **设置 → 工作区**：查看备份年龄与是否需要备份。
- 命令行 `yanxu-story`：`diagnose`、`preflight`、`upgrade`、`restore`。
- 项目 ZIP 备份与恢复：按应用 / CLI 提供的入口操作；备份文件保存在 `backups/` 或指定位置。
- 升级目标与预升级快照必须是新路径；快照须位于源 vault 外。

## 推荐使用路径

1. 先停止服务，确保 Markdown 与数据库来自同一时间点。
2. 运行 `diagnose` 查看当前 vault 状态。
3. 运行 `preflight` 模拟升级，确认是否 `upgrade_required` / `up_to_date` / `new_vault` / `manual_review` / `unsupported_schema`。
4. 运行 `upgrade` 生成新 vault 与预升级 SQLite 快照；源 vault 保持不变。
5. 确认新 vault 可用后，再切换到新 vault；保留原 vault 作为整体回退副本。
6. 需要恢复项目时，用 `restore` 从项目 ZIP 恢复到新目录。
7. 需要回退时，使用原 vault 或预升级快照；不要把旧引擎打开已迁移的新目标数据库。

## 命令示例

```bash
yanxu-story diagnose --vault /path/to/vault
yanxu-story preflight --vault /path/to/vault
yanxu-story upgrade --vault /path/to/vault \
  --target /path/to/vault-upgraded \
  --backup /path/to/recovery/pre-upgrade.sqlite3
yanxu-story restore /path/to/project-backup.zip --target /path/to/restored-vault
```

- `--vault-root` 与 `--vault` 等价；省略 `--vault` 时读取当前配置。
- 省略项目 ID 时使用配置项目；显式 vault 下取 `STORY_PROJECT_ID` 或 `default`。
- 升级目标与预升级快照必须是新路径；快照须位于源 vault 外。
- `.sqlite3` 是数据库恢复快照，不是项目 ZIP；`restore` 只处理项目 ZIP。

## 备份内容与位置

- 项目数据位于 `<vault>/.storyide/`：`story.sqlite3`、`agent.sqlite3`、`knowledge.sqlite3`、`auth.sqlite3`、`deliveries/`、`backups/`。
- Markdown 文稿保留在 vault 中；项目 ZIP 备份包含项目数据与文稿。
- Provider 密钥、身份 token 不在项目数据库、项目备份、Story Commit 或导出中。
- 备份文件保存在 `backups/` 或指定位置；**设置 → 工作区** 显示备份年龄与是否需要备份。
- 重要项目建议定期备份；升级前保留原 vault 作为整体回退副本。

## 升级与恢复的边界

- `upgrade` 只发布新的目标 vault；源 vault 不被写入或替换。
- 目标发布失败时清理 staging 并保留源与已验证快照。
- 升级要求维护窗口，因为数据库 / WAL 指纹无法冻结正在服务的 Markdown 文件。
- `restore` 写入新或空目录；不会覆盖已有项目。
- 升级前停止服务；不要让旧引擎打开已迁移的新目标数据库。
- 当前正式版本为 `0.6.3`（pre-1.0）；接口、数据形状与界面仍可能变化，升级前请备份 vault。

## 常见问题

### 升级会改原 vault 吗

不会。`upgrade` 生成新 vault 与预升级 SQLite 快照，源 vault 保持不变；保留原 vault 作为整体回退副本。

### 为什么 preflight 返回 manual_review

可能是 schema 形状不完整、磁盘不足、迁移异常或测量期间源数据库变化。先看报告，不要强行升级。

### 为什么 restore 失败

确认输入是项目 ZIP，不是 `.sqlite3` 快照；目标必须是新或空目录；项目 ID 与备份匹配。

### 备份年龄显示“需要备份”怎么办

按 [推荐使用路径](#推荐使用路径) 生成项目 ZIP 或整体备份；升级前保留原 vault。

## 相关文档

- [工作区与项目](workspace.md)
- [安装与启动](installation.md)
- [升级证明](../implementation/n-upgrade-proof.md)
- [故障排查](troubleshooting.md)
