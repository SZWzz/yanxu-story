# CommandCode 模型与推理强度设置修复

## 目标

让设置页能够在尚未保存新 API Key 时读取 CommandCode 的可用模型，并按当前草稿选择模型的推理强度；保存后，Agent 请求必须实际带上选定的强度。

## 现状与根因

- 设置页的模型目录请求只发送 provider、base URL 和当前 model，没有发送刚输入的草稿 API Key。连接测试使用草稿密钥，因此会出现连接成功但模型目录仍查询失败的状态。
- CommandCode 的内置回退列表只有 `deepseek/deepseek-v4-flash`。远端目录失败时，设置页会显示单一回退型号，容易看起来像模型列表没有选择项。
- CommandCode 的推理强度在服务端固定为 `none`；Agent provider capability matrix 也声明 `reasoning_source="none"`，即使 UI 保存了强度，请求仍会静默省略该字段。
- 推理强度下拉读取的是已保存设置，不随草稿 provider/model 更新。

## 方案

1. 设置页模型目录查询在用户输入草稿 API Key 后使用该密钥；密钥只在本次本地目录请求中用于上游认证，不回显或保存。目录调用在 provider、base URL 或密钥变化后刷新，并继续只展示支持 Chat Completions 的 CommandCode 模型。
2. 后端模型目录为每个可选型号返回推理档位。若远端型号行声明了精确档位，优先使用该列表；未声明时，CommandCode 使用通用 `low`、`medium`、`high`、`xhigh`、`max` 档位，并保留服务端默认项。设置页按当前草稿型号显示这些选项；切换型号后，若当前档位不可用则回到默认项。
3. Agent 的 CommandCode 适配器将非默认档位作为顶层 `reasoning_effort` 发送，不再静默丢弃。目录失败、认证失败或上游拒绝请求继续按显式失败状态显示，不伪装成可用连接。

## 边界

- 不改变唯一 Agent 模型循环，不在前端硬编码 CommandCode 模型名。
- 继续过滤仅支持 Anthropic Messages 等其他协议的型号，避免呈现 Agent 当前不能调用的模型。
- 不运行真实 Provider canary；用请求夹具覆盖目录鉴权、档位选择和 wire payload。

## 验收

- 草稿 API Key 能用于 `/models` 查询，且不进入持久设置或公开响应。
- CommandCode 远端返回的多个 Chat Completions 型号可选，messages-only 型号仍不可选。
- 若目录行提供精确 effort 列表，选项随模型切换；缺少该字段时显示已确认的通用档位。
- 保存非默认档位后，Agent 的 CommandCode Chat Completions payload 含对应 `reasoning_effort`；默认档位省略该字段。
- 相关前端和后端聚焦测试通过，并记录命令及环境限制。
