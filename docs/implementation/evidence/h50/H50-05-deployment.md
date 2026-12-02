# H50-05（第一片）冻结部署与稳定身份

实现：`backend/agent_runtime/deployment.py`；用例：`tests/test_h50_deployment.py`（4 passed），
子进程侧 `tests/agent_runtime/h50_deployment_child.py`。全部用临时 vault，未接真实 MCP。

## 交付了什么

- `build_frozen_deployment(registry, context, namespace=…, authorization_scope=…, config_revision=…)`：
  用宿主当前上下文的可见工具（`registry.visible_definitions(context)`）+ 包的
  `harness_definition_for` 投影，走**包的公开装配** `plan_extensions → open_extensions → open()`
  得到 `ExtensionDeployment`，指纹由包算（`sha256:` 前缀），宿主不自己发明摘要算法。
- `FrozenDeployment.to_record()` 只放白名单字段（指纹、宿主 namespace/scope/revision、
  plan namespace、工具名、状态）；`aclose()` 幂等，关闭后 `state` 可读。
- `deployment_identity(record)`：把包指纹与**宿主身份**拼成一行稳定身份（H50-06 的漂移判据）。

## 实测结论（0.5.0a1 的公开语义）

| 事实 | node |
| --- | --- |
| 同一份贡献在**另一个进程**里得到同一 fingerprint（且 run/attempt id 不进摘要） | `test_the_same_contributions_in_another_process_yield_the_same_fingerprint`（子进程输出与父进程一致） |
| 换 `namespace`/`authorization_scope`/`config_revision`：**包指纹不变**，`deployment_identity` 变 | `test_any_identity_change_changes_the_deployment_identity` |
| 工具可见性变化：包指纹与部署身份都变 | `test_a_deployment_with_tool_visibility_drift_has_a_different_identity` |
| `aclose()` 幂等，描述里没有 secret / 机器绝对路径 | `test_the_frozen_deployment_is_stable_and_closes_idempotently` |

第一条差异（包指纹只看贡献）一开始被我自己写错了断言：原以为换 scope 会换指纹。
按发行物实现，`plan_extensions` 的指纹只由工具/技能/扩展定义算出，namespace/scope/
config_revision 属于 `AssemblyPlan` 的**身份字段**而不是内容指纹。测试按实际语义改，
并把两件事分开断言 —— 这正�� H50-06 需要的判据：撤权时即使工具集合碰巧一样，部署身份也必须变。

## 尚未做（H50-05 剩余）

- 扩展 manifest + `ExtensionFactory` + MCP 绑定（`mcp_tool_factory`）的装配、撤权后零新 intent；
- `SkillContribution` 真实冻结（现在 `host_skills=()`）；
- owned/borrowed 资源（共享 MCP manager 不被某个会话关闭）与关闭顺序；
- 真实 stdio/loopback MCP 的部署链（AC19/20/21 的主体）。

因此 AC19–21 只填了"指纹稳定性/变化敏感/关闭幂等/无秘密"这几条。

## 顺带修掉的收集问题

`desktop/` 下的 PyInstaller 打包产物（`out/`、`resources/sidecar/_internal/`）复制了
skills 的测试文件，两份架构同名 basename → 全库 `pytest` 在**收集阶段**就 9 个
`import file mismatch` 中断（与本次升级无关，属当前工作树的既有形状）。
`pytest.ini` 的 `norecursedirs` 加入 `desktop`（壳自己的检查走
`npm --prefix desktop test`，Python 侧合同在 `tests/test_desktop_workspace_contract.py`）。
