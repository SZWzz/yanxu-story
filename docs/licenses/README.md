# 第三方许可清单（索引）

> 本目录只列**第三方组件**的许可。Yanxu Story 自身的许可为根目录 [`LICENSE`](../../LICENSE)
> 的 GNU Affero General Public License v3 或更高版本（AGPL-3.0-or-later），它同样随源码、
> Docker 镜像与桌面安装包分发。

`docs/licenses/` 是**随包分发**的第三方 notices 目录：开发树、Docker 镜像与 PyInstaller
sidecar 读的是同一份（`backend/http/routers/licenses.py` 的 `/api/licenses` 只列本目录
**顶层**普通文件，`historical/` 子目录不在其中）。

## 当前随包分发

| 文件 | 组件 | 说明 |
| --- | --- | --- |
| `yanxu-story-frontend-third-party-notices.md` | 前端依赖与来源 | 精简摘要表（来源、版本与许可边界） |
| `yanxu-story-backend-third-party-notices.md` | 后端依赖与离线浏览器库 | 精简摘要表（`requirements.txt` / `requirements-mcp.txt` / `vendor/`） |
| `beautiful-ui-MIT.txt` | beautiful-ui | MIT 许可全文 |
| [expert-skills-NOTICE.txt](expert-skills-NOTICE.txt) | 八位创作专家的内置技能 | 上游来源、改编范围、三份 MIT、Apache-2.0 与上游 NOTICE 原文 |
| `frontend-bundled-licenses.txt` | 前端运行时闭包（自动生成） | 104 个运行时 npm 包完整许可原文 |
| `backend-runtime-licenses.txt` | 后端直接运行时依赖（自动生成） | 18 个 Python 依赖完整许可原文 |

## 历史条目（`historical/`，不再随包分发）

| 文件 | 组件 | 说明 |
| --- | --- | --- |
| `historical/pydantic-ai-slim-2.43.0.md` | `pydantic-ai-slim[openai]==2.43.0` | **0.6.0 起不再随包**：P10 移除了 PydanticAI 模型循环，`pydantic-ai-slim` 与它带进来的 `httpx2` 已从 `requirements.txt` / `pyproject.toml` 退出声明，生产代码也不再 import（守卫：`tests/test_agent_core_boundaries.py::test_removed_model_engine_is_not_a_declared_dependency`、`::test_no_production_module_imports_the_removed_model_engine`）。保留此条只为记录 0.4.x / 0.5.x 早期构建**曾经分发**过该组件。 |

## 维护规则

- 新增依赖 → 在顶层加条目；移除依赖 → 移到 `historical/` 并在上表记一句「从哪个版本起不再随包」，
  或直接删除（若该组件从未出现在任何已分发构建里）。
- 不要把本目录当成「当前依赖闭包」的证据：依赖闭包以 `requirements.txt` / `pyproject.toml` 与 `frontend/package-lock.json` 为准。
- 变更依赖后重新生成完整许可原文并校验：
  `.venv/bin/python scripts/generate_bundled_licenses.py && .venv/bin/python scripts/generate_bundled_licenses.py --check`
