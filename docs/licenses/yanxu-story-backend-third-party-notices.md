# 后端与离线浏览器库许可声明

Yanxu Story 本身采用 **AGPL-3.0-or-later** 许可。以下为后端主要运行时依赖及随包离线浏览器库（版本以 `requirements.txt` / `frontend/public/vendor/` 为准）。

## 后端 Python 依赖

| 包 | 版本 | 许可 |
| --- | --- | --- |
| `fastapi` | `0.141.1` | MIT |
| `uvicorn[standard]` | `0.53.0` | BSD-3-Clause |
| `starlette` | `1.6.0` | BSD-3-Clause |
| `pydantic` | `2.13.5` | MIT |
| `jsonschema` | `4.26.0` | MIT |
| `python-multipart` | `0.0.32` | Apache-2.0 |
| `aiofiles` | `25.1.0` | Apache-2.0 |
| `pyyaml` | `6.0.3` | MIT |
| `markdown` | `3.10.3` | BSD-3-Clause |
| `pypdf` | `6.20.0` | BSD-3-Clause |
| `cryptography` | `46.0.7` | Apache-2.0 OR BSD-3-Clause |
| `bcrypt` | `5.0.0` | Apache-2.0 |
| `itsdangerous` | `2.2.0` | BSD License |
| `slowapi` | `0.1.10` | MIT |
| `colorama` | `0.4.6` | BSD License |
| `yanxu-harness` | `0.8.0a1` | MIT |
| `yanxu-plugin-sdk` | `0.2.0` | MIT |
| `mcp`（可选） | `2.3.0` | MIT |

## 随包原生推理运行时

| 组件 | 版本 | 许可 |
| --- | --- | --- |
| `llama.cpp` (`llama-server`) | `b12977` | MIT |

## 随包离线浏览器库

| 库 | 版本 | 许可 |
| --- | --- | --- |
| `dompurify` | `3.0.8` | Apache-2.0 |
| `highlight.js` | `11.9.0` | BSD-3-Clause |
| `marked` | `12.0.2` | MIT |
| `mathjax` | `3.2.2` | Apache-2.0 |
| `mermaid` | `11.12.2` | MIT |

> 后端直接运行时依赖完整许可原文见 [`backend-runtime-licenses.txt`](backend-runtime-licenses.txt)；离线浏览器库完整原文位于 `frontend/public/vendor/*/LICENSE`。
