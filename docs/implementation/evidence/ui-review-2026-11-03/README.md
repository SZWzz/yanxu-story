# 2026-11-03 前端 UI 评审证据

对应 [完整评审](../../reviews/2026-11-03-ui-full-review.md)。所有截图均来自本轮独立临时资料库，故事人物、章节和会话是审查夹具，没有作者真实正文或 Provider 密钥。

- [observations.json](observations.json)：实际尺寸、复现状态、请求响应、构建摘要和截图 SHA256。
- [gate-results.txt](gate-results.txt)：完整前端门禁结果及所有失败节点；未据此宣称通过。
- `ui-full-settings-dirty-before/after.png`：未保存项目输入切换设置分组后丢失。
- `ui-full-doc-mobile.png`：正文宽度已改善，顶部章节操作仍被裁切。
- `ui-full-plan-enable-failed-mobile.png`：已有控制 schema 的项目启用计划返回 409。
- `ui-full-delivery-manual-block.png`：手工保存正文后仍需完成章节，当前修正入口无状态操作。
- `ui-full-delivery-mobile.png`：31px 的问题说明列。
- `ui-full-delivery-ready-mobile.png`：API 完成章节夹具后的成功交付分支，不能当作完成状态已有 UI 的证据。
- `ui-full-graph-wide.png`、`ui-full-graph-mobile-selected.png`：普通关系边与尺寸切换后离屏节点。
- `ui-full-settings-Agent行为-mobile.png`：路由分段控件局部越界。
- `ui-full-provider-error-mobile.png`：已有模型配置入口，诊断与错误正文仍待收敛。
- `ui-full-plan-dialog-mobile.png`：临时 API 创建候选后查看编辑表单，未批准、未执行模型。
- `ui-full-home-390.png`、`ui-full-material-dark-mobile.png`、`ui-full-settings-dark-mobile.png`、`ui-full-project-switch-mobile.png`：其他工作面的覆盖记录。

测试与限制的解释以评审正文为准。浏览器全量测试使用其现有本机 stub，不构成真实 Provider canary 或文学质量结论。
