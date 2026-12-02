# H50-05/06（AC20）：关闭后的部署必须拒绝派发

## 先 RED（这是缺陷，不是文档缺口）

关闭前闸门放行 `""`；`await deployment.aclose()` **之后**再调用同一闸门，仍返回 `""`。
原因：`HostExecutionBindingGuard` 只比"指纹是否漂移"，而 `aclose()` 不会改变 `facts`
——于是已关闭部署上的旧绑定还能派发。

## 修复

`make_dispatch_guard(..., deployed_open=lambda: deployment.state.value != "closed")`：
生命周期判据先于指纹判据，关闭即返回 `deployment_closed`。

## 用例

`tests/test_h50_closed_deployment.py` **1 passed**：

- 关闭前 `guard() == ""`
- `aclose()` 后 `guard() == "deployment_closed"`

（`FrozenDeployment.state` 是包里 `ExtensionState` 的透传：`new/opening/ready/invalidated/closing/closed/failed`。）

## 接进执行路径（第二片）

`refusing_dispatch_hook(guard)`：把返回拒绝码的闸门包成**会抛**的钩子，挂到
`execute_step(..., before_model_dispatch=...)` → `AgentLoopConfig.before_model_dispatch`。

为什么必须抛：包里的循环是 `await _maybe(config.before_model_dispatch())`，**返回值被丢掉**；
如果只"返回拒绝码"，闸门说的话没人听。

用例 `tests/test_h50_dispatch_hook.py` **1 passed**：关闭部署 + 该钩子 → `ExecutionBindingRefused`，
`stream` 一次都没被调用（`calls == []`）。

## 尚未做

- 真实调度器（`execute_ready_steps` 的生产接线）还没默认挂这个钩子——需要把 claim 时解析的 binding 与部署生命周期一起传下去；
- 撤销（`authorization_revoked`）已有用例，但"关闭 + 撤销"同时发生时的优先级未定。
