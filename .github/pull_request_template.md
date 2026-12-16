## 变更摘要

<!-- 改了什么、为什么改、对应哪个 Issue/计划。 -->

## 影响范围

- [ ] 作者授权 / 写入边界
- [ ] 项目隔离 / 密钥 / 备份
- [ ] 数据迁移 / 升级 / 恢复
- [ ] 前端 / 桌面 / 插件
- [ ] 仅文档

## 验证

<!-- 列出实际运行的命令与结果；未运行的检查请说明原因。 -->

```bash
# 例如：
# .venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
# npm --prefix frontend run typecheck
# .venv/bin/python scripts/docs_anchor_check.py
# git diff --check
```

## 文档

<!-- 更新了哪些 README / docs / 实现记录？没有则写“无”。 -->

## 提交前确认

- [ ] 行为变更先写了聚焦测试，并确认失败后再实现。
- [ ] 已运行相关测试与检查，或明确记录未运行原因。
- [ ] 没有提交 Provider 密钥、真实 vault 内容、未公开作品正文、生成产物或测试临时 vault。
- [ ] 没有用破坏性 Git 命令覆盖他人的未提交改动。
- [ ] 新增第三方代码、素材或字体已注明来源与许可，并更新相应 notices。
- [ ] 用户可见行为变化已同步中文 README、`README.en.md` 与相关文档。
