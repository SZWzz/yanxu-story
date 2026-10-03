# CommandCode Model Settings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make CommandCode's live chat model list and model-specific reasoning effort selectable in settings, and send the saved effort through the Agent provider adapter.

**Architecture:** The existing backend `/story/model-settings/models` endpoint remains the source of available models and reasoning effort metadata. The settings draft may supply its unsaved API key for that read-only catalog request; the backend returns effort options by model without returning secrets. The existing OpenAI-compatible Agent adapter sends CommandCode's selected effort as top-level `reasoning_effort`.

**Tech Stack:** Python/FastAPI provider service, React/TypeScript settings panel, pytest, Vitest.

## Global Constraints

- Only models that support OpenAI Chat Completions may be offered to the current Agent adapter.
- The draft API key is used only to authenticate the model-catalog request; it is never persisted or returned.
- UI options and the Agent request adapter must use the same CommandCode effort vocabulary: `low`, `medium`, `high`, `xhigh`, `max`; absent exact model metadata, expose that generic list plus the default option.
- Keep the existing single Agent model loop and surface provider rejection as a failure; do not silently discard a selected CommandCode effort.
- Do not run the real-provider canary.

---

### Task 1: Backend catalog and reasoning contract

**Files:**
- Modify: `backend/ai.py`
- Modify: `tests/test_ai_providers.py`

**Interfaces:**
- Extend `list_provider_models(...)` response with `reasoning_effort_options_by_model: dict[str, list[dict[str, str]]]`.
- Preserve only recognized exact per-row effort values from the provider catalog; if absent, use the generic CommandCode ladder.
- Keep existing `models`, `model_metadata`, `source`, and failure response fields compatible.
- Success payload shape for two models is:

```python
{
    "models": ["vendor/exact", "vendor/generic"],
    "reasoning_effort_options_by_model": {
        "vendor/exact": [{"value": "none"}, {"value": "low"}],
        "vendor/generic": [
            {"value": "none"}, {"value": "low"}, {"value": "medium"},
            {"value": "high"}, {"value": "xhigh"}, {"value": "max"},
        ],
    },
}
```

- [x] **Step 1: Add a red catalog test** with two Chat Completions rows (one declaring `reasoning_efforts`) and one messages-only row. Assert both chat model ids are returned, the messages-only id is filtered, exact declared options are preserved, and the other model gets the generic fallback.
- [x] **Step 2: Run the focused test** with `.venv/Scripts/python.exe -m pytest -q tests/test_ai_providers.py::test_command_code_model_catalog_returns_reasoning_options_per_chat_model`; confirm it fails because the response currently has no per-model effort map.
- [x] **Step 3: Implement the smallest backend change:** parse a validated optional `reasoning_efforts` list from each provider model row, retain it through catalog enrichment, include the per-model options map in success responses, and provide CommandCode's generic fallback ladder when the provider omits exact values. The existing explicit-key backend path is already covered by `test_list_provider_models_uses_draft_api_key_without_persisting_it`.
- [x] **Step 4: Run** `.venv/Scripts/python.exe -m pytest -q tests/test_ai_providers.py`; expect all tests to pass.

### Task 2: Agent CommandCode wire behavior

**Files:**
- Modify: `backend/ai.py`
- Modify: `backend/agent_runtime/provider.py`
- Modify: `tests/test_ai_providers.py`
- Modify: `tests/agent_runtime/test_provider_openai_compat.py`

**Interfaces:**
- `reasoning_effort_options("command-code", model)` returns default plus the documented generic efforts.
- `normalize_reasoning_effort("command-code", model, effort)` accepts only CommandCode's effort vocabulary and preserves a valid selected effort.
- `capability_for("command-code").reasoning_source` becomes `wire_field`; `OpenAICompatStreamFn.build_payload` consequently adds `reasoning_effort` for a non-default effort and omits it for the default.

- [x] **Step 1: Add red tests** for the CommandCode option list, effort normalization, and Chat Completions payload. Assert `high` is transmitted and the default omits the field.
- [x] **Step 2: Run only those tests** and confirm failure because current normalization returns `none` and the capability matrix drops the field.
- [x] **Step 3: Update** `reasoning_effort_options`, `normalize_reasoning_effort`, and the CommandCode capability row to accept the documented vocabulary and route valid values through the existing wire field.
- [x] **Step 4: Run** `.venv/Scripts/python.exe -m pytest -q tests/test_ai_providers.py tests/agent_runtime/test_provider_openai_compat.py`; expect all tests to pass.

### Task 3: Settings draft model and effort selection

**Files:**
- Modify: `frontend/src/services/retrieval.ts`
- Modify: `frontend/src/services/settings.test.ts`
- Modify: `frontend/src/features/settings/SettingsPanel.tsx`
- Modify: `frontend/src/features/settings/SettingsPanel.test.tsx`

**Interfaces:**
- `ModelCatalog.reasoningEffortOptionsByModel` parses the backend `reasoning_effort_options_by_model` object into `Record<string, { value: string; label?: string }[]>`.
- `fetchProviderModels(projectId, args)` already accepts `apiKey`; the panel supplies the current non-empty draft key and refreshes the catalog after a provider, base URL, or API key change.
- The reasoning-effort select reads options for `draft.model`; switching to a model that does not contain the current value resets the draft to the default option.
- The panel model catalog state is `{ kind, models, message, reasoningEffortOptionsByModel }`; the select options come from `reasoningEffortOptionsByModel[draft.model]` before falling back to the saved settings options.

- [x] **Step 1: Add a red catalog parser test** in `frontend/src/services/settings.test.ts` (the retrieval client has no separate test file). Feed `reasoning_effort_options_by_model: {"vendor/exact":[{"value":"none"},{"value":"low"}]}` to `fetchProviderModels` and assert it becomes `catalog.reasoningEffortOptionsByModel["vendor/exact"]`.
- [x] **Step 2: Run** `npm --prefix frontend test -- settings.test.ts`; confirm failure because the client currently discards this response field.
- [x] **Step 3: Add a red settings-panel test** in `frontend/src/features/settings/SettingsPanel.test.tsx`: select CommandCode, type a draft key, await `fetchProviderModels("alpha", { provider: "command-code", baseUrl: "https://api.commandcode.ai/provider/v1", model: "deepseek/deepseek-v4-flash", apiKey: "cmd-draft-key" })`, and assert that selecting a second model changes the reasoning select to that model's options.
- [x] **Step 4: Run** `npm --prefix frontend test -- SettingsPanel.test.tsx`; confirm failure because the current panel does not pass the draft key or use catalog reasoning options.
- [x] **Step 5: Implement** `ModelCatalog` parsing, pass the draft key on catalog requests with a short debounce to avoid one request per keystroke, render/reset effort options from the currently selected model's catalog entry, and keep CommandCode's generic options available when per-model metadata is unavailable. Update the SettingsPage retrieval mock to include its new provider-options dependency.
- [x] **Step 6: Run** `npm --prefix frontend test -- SettingsPanel.test.tsx SettingsPage.test.tsx settings.test.ts`, then `npm --prefix frontend run typecheck` and `npm --prefix frontend run build`; **30 tests** passed, as did typecheck and build.

### Task 4: Progress record and integrated verification

**Files:**
- Modify: `docs/DEVELOPMENT.md`

- [x] **Step 1: Run backend integration coverage:** `.venv/Scripts/python.exe -m pytest -q tests/test_ai_providers.py tests/test_http_story_settings_router.py tests/agent_runtime/test_provider_openai_compat.py` (**89 passed**).
- [x] **Step 2: Run frontend settings coverage:** `npm --prefix frontend test -- SettingsPanel.test.tsx SettingsPage.test.tsx settings.test.ts` (**30 passed**) and `npm --prefix frontend run typecheck` (passed).
- [x] **Step 3: Inspect** `git diff --check` (passed; Git printed existing LF/CRLF conversion warnings) and the scoped diffs for secret handling, model filtering, effort normalization, and changes to the unique Agent model loop.
- [x] **Step 4: Append a dated DEV record** to `docs/DEVELOPMENT.md` stating the exact changes, test commands/results, and any environment blockers; preserve all existing unrelated WIP.

**Aggregate frontend test note:** `npm --prefix frontend test` ran 64 files / 859 passing assertions but exited 1 because Vitest reported 11 unhandled rejections from story tests (`EntityScopeSections.test.tsx` and `StoryPanel.test.tsx`) where mocked service calls returned `undefined`; the same errors reproduced when those tests ran alone. No settings assertions failed after the required service mocks and CommandCode fallback were added.
