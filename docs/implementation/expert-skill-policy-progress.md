# 自定义智能体固定专家方法

2026-12-31 · [八位专家及参考来源](expert-skill-references.md)

## 扩展设置

- 自定义智能体复用项目内原有 `extensions.json`。GET 与 PUT 仍使用 `/api/projects/{project_id}/simulations/agents/{agent_id}/extensions`。新字段 `expert_skills` 只记录名称，默认为空。未提供该字段时保留仍然可用的绑定，传空数组取消全部固定。旧配置无需重建数据库或迁移文件。
- 每位自定义智能体至多固定两种不同的内置方法。普通技能启用只代表可用，不会自动固定。默认主执笔无法固定。切换到仅选定技能或禁用已固定技能时，保存同一份策略并移除失效绑定。重新启用后，需要作者重新固定。
- 读写时核对项目、插件、私有技能的同名遮蔽。损坏的同名项目技能也不能让同名内置方法自动生效。未固定方法时，读策略不触发额外目录发现。列出多人团队时，在本次请求内共用一次项目技能目录查询。

## 导入和导出

智能体配置沿用 v2 的 `extensions`。导入前后不变更授权。发现同名私有技能或不可用的绑定，导入失败并清理本次刚创建的智能体记录和目录。

作者复制整位助手或勾选导出私有技能时，若某个私有副本的方法名称及正文与本地发布版内置方法一致，导出包的 `private_skills[].attribution` 会附上该版本的许可原文、原声明和改编来源。重新导入时仅从本机发布资源按固定清单恢复声明，不读取或执行导入包提供的文件路径。自编同名技能、改写的副本和与本机版本不同的正文无法按名称认定来源，沿用原私有技能逻辑，不自动附加或恢复本机版本的声明。

## 验证

- 新增 6 项设置和遮蔽用例，旧实现缺少 `expert_skills`，6 项均失败。补充旧文件与默认智能体检查。再用 5 位自定义智能体和默认主执笔查询团队，复现目录被扫描 6 次，修复后 8 项全部通过。
- 旧版导出私有副本仅包含技能名和正文，新增往返用例首次在 `attribution` 缺失处失败。修复后核对组合许可、MIT、Apache-2.0、原声明、来源文件、私有同名自编技能和伪造路径。
- 后端专项回归首次通过 98 项，加入服务启动检查后下列范围共 128 项通过，作品库防护无受保护目录访问。静态检查与差异空白检查通过。使用隔离临时作品，未调用外部模型。

~~~sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_agent_settings_v2.py tests/test_agent_environment.py tests/test_simulation_*.py \
  tests/test_multi_agent_overhaul.py tests/test_agent_skills.py tests/test_agent_tool_skills.py tests/test_backend_bootstrap.py
.venv/bin/ruff check backend/agent_environment.py backend/http/routers/simulations{,_schemas}.py tests/test_agent_settings_v2.py
git diff --check -- backend/agent_environment.py backend/http/routers/simulations{,_schemas}.py tests/test_agent_settings_v2.py
~~~
