import { useEffect, useMemo, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createSettingsService } from "../services/settings-service";
import { createSettingsStore, useSettingsStore } from "../state/settings-store";
import { invokeWorkspace } from "./workspace-bridge";
import type { WorkspaceSnapshot } from "./workspace-types";

type SettingsPageProps = {
  snapshot: WorkspaceSnapshot;
  onDirtyChange?: (dirty: boolean) => void;
};

type Values = Record<string, any>;
type LoadState = "loading" | "ready" | "error" | "unknown";

const api = createApiClient();
const service = createSettingsService(api);
const providers = ["offline", "fake", "openai-compatible", "openai", "deepseek", "glm", "opencode-go", "command-code", "minimax", "grok"];
const providerDefaults: Record<string, { base_url: string; model: string }> = {
  offline: { base_url: "", model: "" },
  fake: { base_url: "", model: "" },
  "openai-compatible": { base_url: "", model: "" },
  openai: { base_url: "https://api.openai.com/v1", model: "gpt-5-mini" },
  deepseek: { base_url: "https://api.deepseek.com", model: "deepseek-v4-flash" },
  glm: { base_url: "https://open.bigmodel.cn/api/paas/v4", model: "glm-5.2" },
  "opencode-go": { base_url: "https://opencode.ai/zen/go/v1", model: "deepseek-v4-flash" },
  "command-code": { base_url: "https://api.commandcode.ai/provider/v1", model: "deepseek/deepseek-v4-flash" },
  minimax: { base_url: "https://api.minimax.io/v1", model: "MiniMax-M2.7" },
  grok: { base_url: "https://api.x.ai/v1", model: "grok-4.6" },
};
const modelCatalog: Record<string, string[]> = {
  openai: ["gpt-5-mini", "gpt-5"],
  deepseek: ["deepseek-v4-flash", "deepseek-v4-pro"],
  glm: ["glm-5.2", "glm-4.7"],
  "opencode-go": ["deepseek-v4-flash", "kimi-k2.5", "glm-5", "minimax-m2.5"],
  "command-code": ["deepseek/deepseek-v4-flash"],
  minimax: ["MiniMax-M2.7", "MiniMax-M2.5"],
  grok: ["grok-4.6", "grok-4.1-fast"],
};

function copy<T extends Values>(value: T): T {
  return { ...value } as T;
}

function draftFromSaved(saved: Values | null | undefined, defaults: Values): Values {
  return {
    ...defaults,
    ...(saved || {}),
    api_key: "",
    clear_api_key: false,
    context_window_override: saved?.context_window_source === "manual" ? String(saved?.context_window || "") : "",
  };
}

function contextLabel(value: unknown) {
  const number = Number(value || 0);
  if (!Number.isFinite(number) || number <= 0) return "未知";
  return `${Math.round(number / 1000)}K tokens`;
}

function reasoningValues(provider: string, model: string) {
  const name = model.toLowerCase().split("/").pop() || "";
  if (provider === "offline" || provider === "fake") return ["none"];
  if (provider === "opencode-go") {
    if ((name.startsWith("deepseek-v") && !name.startsWith("deepseek-v3")) || ["deepseek-reasoner", "deepseek-flash"].includes(name)) return ["none", "low", "medium", "high", "max"];
    if (name.startsWith("kimi-k2")) return ["none", "low", "medium", "high"];
    if (name === "glm-5" || name.includes("glm-5.2") || name.includes("glm-5-2")) return ["none", "high", "max"];
    return ["none"];
  }
  if (provider === "openai" && name.startsWith("gpt-5")) return ["none", "minimal", "low", "medium", "high"];
  if (["openai", "openai-compatible", "deepseek", "glm", "minimax", "grok"].includes(provider)) return ["none", "low", "medium", "high"];
  return ["none"];
}

function providerOptions() {
  return providers.map((value) => <option value={value} key={value}>{value}</option>);
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="block text-xs font-medium" style={{ color: "var(--text-secondary)" }}><span className="block mb-1">{label}</span>{children}</label>;
}

function inputStyle() {
  return { background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" };
}

export default function SettingsPage({ snapshot, onDirtyChange }: SettingsPageProps) {
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [loadError, setLoadError] = useState("");
  const [backendState, setBackendState] = useState("读取中");
  const [modelSaved, setModelSaved] = useState<Values>({});
  const [agenticSaved, setAgenticSaved] = useState<Values>({});
  const [ragSaved, setRagSaved] = useState<Values>({});
  const [embeddingSaved, setEmbeddingSaved] = useState<Values>({});
  const [rerankerSaved, setRerankerSaved] = useState<Values>({});
  const [model, setModel] = useState<Values>(draftFromSaved(null, { provider: "offline", base_url: "", model: "", timeout_seconds: 30, reasoning_effort: "none" }));
  const [agentic, setAgentic] = useState<Values>(draftFromSaved(null, { enabled: false, provider: "offline", base_url: "", model: "", timeout_seconds: 15, max_output_tokens: "" }));
  const [rag, setRag] = useState<Values>({ enabled: true, max_results: 20, include_story_data: true, retrieval_mode: "hybrid", lexical_weight: 0.45, dense_weight: 0.35, graph_weight: 0.2 });
  const [embedding, setEmbedding] = useState<Values>(draftFromSaved(null, { provider: "builtin-local", base_url: "", model: "storyide-local-hash-384", timeout_seconds: 30 }));
  const [reranker, setReranker] = useState<Values>(draftFromSaved(null, { provider: "builtin-local", base_url: "", model: "storyide-local-reranker-v1", timeout_seconds: 30 }));
  const [catalog, setCatalog] = useState<Record<string, string[]>>({});
  const [metadata, setMetadata] = useState<Record<string, Values>>({});
  const [saving, setSaving] = useState("");
  const [store] = useState(() => createSettingsStore());
  const storeSnapshot = useSettingsStore(store);

  const syncDirty = (patch: Values) => {
    store.edit(patch);
  };

  useEffect(() => {
    onDirtyChange?.(["dirty", "saving", "error", "unknown"].includes(storeSnapshot.status));
  }, [onDirtyChange, storeSnapshot.status]);

  useEffect(() => {
    if (snapshot.activePanel !== "settings") return;
    const removeLegacy = () => document.getElementById("legacy-settings-page")?.remove();
    removeLegacy();
    const observer = new MutationObserver(removeLegacy);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [snapshot.activePanel]);

  const load = async () => {
    setLoadState("loading");
    setLoadError("");
    const results = await Promise.allSettled([
      service.modelSettings(),
      service.agenticRagSettings(),
      service.ragSettings(),
      service.embeddingSettings(),
      service.rerankerSettings(),
      service.config(),
    ]);
    const [modelResult, agenticResult, ragResult, embeddingResult, rerankerResult, configResult] = results;
    const failed = results.find((result) => result.status === "rejected");
    if (failed) {
      setLoadState(failed.reason instanceof TypeError ? "unknown" : "error");
      setLoadError(failed.reason instanceof Error ? failed.reason.message : "设置读取失败");
    } else {
      setLoadState("ready");
      setBackendState(configResult.status === "fulfilled" ? "已连接" : "连接异常");
    }
    if (modelResult.status === "fulfilled") {
      const value = modelResult.value as Values;
      setModelSaved(value);
      setModel(draftFromSaved(value, { provider: "offline", base_url: "", model: "", timeout_seconds: 30, reasoning_effort: "none" }));
    }
    if (agenticResult.status === "fulfilled") {
      const value = agenticResult.value as Values;
      setAgenticSaved(value);
      setAgentic(draftFromSaved(value, { enabled: false, provider: "offline", base_url: "", model: "", timeout_seconds: 15, max_output_tokens: "" }));
    }
    if (ragResult.status === "fulfilled") {
      const value = ragResult.value as Values;
      setRag({ enabled: value.enabled !== false, max_results: Number(value.max_results) || 20, include_story_data: value.include_story_data !== false, retrieval_mode: value.retrieval_mode || "hybrid", lexical_weight: Number(value.weights?.lexical) || 0.45, dense_weight: Number(value.weights?.dense) || 0.35, graph_weight: Number(value.weights?.graph) || 0.2 });
      setRagSaved(value);
    }
    if (embeddingResult.status === "fulfilled") {
      const value = embeddingResult.value as Values;
      setEmbeddingSaved(value);
      setEmbedding(draftFromSaved(value, { provider: "builtin-local", base_url: "", model: "storyide-local-hash-384", timeout_seconds: 30 }));
    }
    if (rerankerResult.status === "fulfilled") {
      const value = rerankerResult.value as Values;
      setRerankerSaved(value);
      setReranker(draftFromSaved(value, { provider: "builtin-local", base_url: "", model: "storyide-local-reranker-v1", timeout_seconds: 30 }));
    }
  };

  useEffect(() => { void load(); }, []);

  const modelOptions = useMemo(() => {
    const provider = String(model.provider || "");
    const values = [...(modelCatalog[provider] || []), ...(catalog[provider] || [])];
    if (model.model && !values.includes(model.model)) values.unshift(model.model);
    return [...new Set(values)];
  }, [catalog, model.model, model.provider]);

  const reasoningOptions = useMemo(() => reasoningValues(String(model.provider || ""), String(model.model || "")), [model.model, model.provider]);
  const updateModel = (patch: Values) => setModel((current) => { const next = { ...current, ...patch }; syncDirty({ model: next }); return next; });
  const updateAgentic = (patch: Values) => setAgentic((current) => { const next = { ...current, ...patch }; syncDirty({ agentic: next }); return next; });
  const updateRag = (patch: Values) => setRag((current) => { const next = { ...current, ...patch }; syncDirty({ rag: next }); return next; });
  const updateEmbedding = (patch: Values) => setEmbedding((current) => { const next = { ...current, ...patch }; syncDirty({ embedding: next }); return next; });
  const updateReranker = (patch: Values) => setReranker((current) => { const next = { ...current, ...patch }; syncDirty({ reranker: next }); return next; });

  const refreshModels = async (next: Values = model) => {
    const result = await service.modelCatalog({ provider: next.provider, base_url: next.base_url, model: next.model, timeout_seconds: Number(next.timeout_seconds) || 30, api_key: next.api_key || undefined });
    const provider = String((result as Values).provider || next.provider);
    setCatalog((current) => ({ ...current, [provider]: Array.isArray((result as Values).models) ? (result as Values).models : [] }));
    setMetadata((current) => ({ ...current, [provider]: (result as Values).model_metadata || {} }));
  };

  const chooseModelProvider = (provider: string) => {
    const defaults = providerDefaults[provider] || providerDefaults.offline;
    const next = { ...model, provider, base_url: defaults.base_url, model: defaults.model, api_key: "", clear_api_key: false, context_window_override: "" };
    updateModel(next);
    if (provider !== "offline" && provider !== "fake") void refreshModels(next).catch(() => undefined);
  };

  const chooseAgenticProvider = (provider: string) => {
    const defaults = providerDefaults[provider] || providerDefaults.offline;
    updateAgentic({ provider, base_url: defaults.base_url, model: defaults.model, api_key: "", clear_api_key: false, context_window_override: "" });
  };

  const save = async (section: string, values: Values, setter: (value: Values) => void, saveRequest: (value: Values) => Promise<unknown>) => {
    setSaving(section);
    const request = store.beginSave();
    try {
      const result = await saveRequest(values);
      const saved = (result || {}) as Values;
      setter(saved);
      store.completeSave(request, { [section]: saved });
    } catch (error) {
      store.fail(error, error instanceof TypeError ? "unknown" : "error");
    } finally {
      setSaving("");
    }
  };

  const saveModel = () => save("model", model, (value) => { setModelSaved(value); setModel(draftFromSaved(value, model)); }, (value) => {
    const payload = { provider: value.provider, base_url: String(value.base_url || "").trim(), model: String(value.model || "").trim(), timeout_seconds: Number(value.timeout_seconds) || 30, reasoning_effort: value.reasoning_effort || "none", clear_api_key: Boolean(value.clear_api_key), context_window_override: String(value.context_window_override || "").trim() ? Number(value.context_window_override) : null, clear_context_window_override: !String(value.context_window_override || "").trim() && modelSaved.context_window_source === "manual", ...(String(value.api_key || "").trim() ? { api_key: String(value.api_key).trim() } : {}) };
    return service.saveModelSettings(payload) as Promise<unknown>;
  });
  const saveAgentic = () => save("agentic", agentic, (value) => { setAgenticSaved(value); setAgentic(draftFromSaved(value, agentic)); }, (value) => service.saveAgenticRagSettings({ enabled: Boolean(value.enabled), provider: value.provider, base_url: String(value.base_url || "").trim(), model: String(value.model || "").trim(), timeout_seconds: Number(value.timeout_seconds) || 15, context_window: value.context_window_override ? null : Number(value.context_window) || null, max_output_tokens: Number(value.max_output_tokens) || null, context_window_source: value.context_window_override ? "manual" : value.context_window_source || null, context_window_override: value.context_window_override ? Number(value.context_window_override) : null, clear_context_window_override: !value.context_window_override && agenticSaved.context_window_source === "manual", clear_api_key: Boolean(value.clear_api_key), ...(String(value.api_key || "").trim() ? { api_key: String(value.api_key).trim() } : {}) }));
  const saveRag = () => save("rag", rag, setRagSaved, (value) => service.saveRagSettings({ enabled: Boolean(value.enabled), max_results: Math.min(100, Math.max(1, Number(value.max_results) || 20)), include_story_data: Boolean(value.include_story_data), retrieval_mode: value.retrieval_mode === "lexical" ? "lexical" : "hybrid", lexical_weight: Number(value.lexical_weight) || 0, dense_weight: Number(value.dense_weight) || 0, graph_weight: Number(value.graph_weight) || 0 }));
  const saveEmbedding = () => save("embedding", embedding, (value) => { setEmbeddingSaved(value); setEmbedding(draftFromSaved(value, embedding)); }, (value) => service.saveEmbeddingSettings({ provider: value.provider, base_url: String(value.base_url || "").trim(), model: String(value.model || "").trim(), timeout_seconds: Number(value.timeout_seconds) || 30, clear_api_key: Boolean(value.clear_api_key), ...(String(value.api_key || "").trim() ? { api_key: String(value.api_key).trim() } : {}) }));
  const saveReranker = () => save("reranker", reranker, (value) => { setRerankerSaved(value); setReranker(draftFromSaved(value, reranker)); }, (value) => service.saveRerankerSettings({ provider: value.provider, base_url: String(value.base_url || "").trim(), model: String(value.model || "").trim(), timeout_seconds: Number(value.timeout_seconds) || 30, clear_api_key: Boolean(value.clear_api_key), ...(String(value.api_key || "").trim() ? { api_key: String(value.api_key).trim() } : {}) }));

  if (snapshot.activePanel !== "settings") return null;

  return (
    <div className="settings-page-scroll flex-1 overflow-y-auto custom-scrollbar" data-react-settings-page="true" onScroll={(event) => {
      const target = event.currentTarget;
      const ids = ["settings-workspace-card", "settings-ai-api", "settings-agentic-rag", "settings-rag", "settings-device-preferences", "settings-creation-preferences", "settings-backend-status"];
      const anchor = target.getBoundingClientRect().top + Math.min(88, target.clientHeight * 0.16);
      const active = ids.map((id) => document.getElementById(id)).filter(Boolean).reverse().find((element) => (element as HTMLElement).getBoundingClientRect().top <= anchor) as HTMLElement | undefined;
      if (active) invokeWorkspace("updateSettingsActiveSection", target);
    }}>
      <div id="settings-model-grid" className="settings-page-content">
        <div id="settings-global-notice" className="settings-global-notice" role="note"><span className="settings-global-notice-badge">全局配置</span><span>模型与检索配置不写入项目正典。</span></div>
        {loadState !== "ready" && <div className="px-3 py-3 text-sm" role={loadState === "loading" ? "status" : "alert"} style={{ color: loadState === "loading" ? "var(--text-secondary)" : "var(--error)" }}>{loadState === "loading" ? "正在读取设置…" : loadError || "设置读取失败"}<button type="button" className="ml-2 rounded px-2 py-1 text-xs" onClick={() => void load()}>重试</button></div>}

        <section id="settings-workspace-card" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-tertiary)", border: "1px solid var(--border-primary)" }} aria-live="polite">
          <h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>当前工作区</h2>
          <p className="mt-1 text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>{snapshot.storyProjectName ? `当前工作区：${snapshot.storyProjectName}` : "尚未选择故事项目"}</p>
          {snapshot.projectId && <span className="settings-workspace-project-id text-[10px] font-mono" style={{ color: "var(--text-tertiary)" }}>{snapshot.projectId}</span>}
        </section>

        <section id="settings-ai-api" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}>
          <div className="mb-3"><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>AI API</h2><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>Provider 模型目录和作者授权使用同一份全局设置。</p></div>
          <dl className="mb-3 grid gap-2 rounded-md p-2 text-[11px] sm:grid-cols-4" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-secondary)" }}>
            <div><dt style={{ color: "var(--text-tertiary)" }}>Provider</dt><dd className="mt-0.5 font-medium" style={{ color: "var(--text-primary)" }}>{model.provider || "offline"}</dd></div>
            <div><dt style={{ color: "var(--text-tertiary)" }}>模型</dt><dd className="mt-0.5 font-medium" style={{ color: "var(--text-primary)" }}>{model.model || "未配置"}</dd></div>
            <div><dt style={{ color: "var(--text-tertiary)" }}>上下文窗口</dt><dd id="settings-ai-context-window" className="mt-0.5 font-medium" style={{ color: "var(--text-primary)" }}>{contextLabel(metadata[model.provider]?.[model.model]?.context_window || modelSaved.context_window)}</dd></div>
            <div><dt style={{ color: "var(--text-tertiary)" }}>有效状态</dt><dd className="mt-0.5 font-medium" style={{ color: "var(--text-primary)" }}>{modelSaved.status || "未知"}</dd></div>
          </dl>
          <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void saveModel(); }}>
            <div className="grid gap-3 sm:grid-cols-2"><Field label="Provider"><select id="settings-ai-provider" value={model.provider} onChange={(event) => chooseModelProvider(event.target.value)} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()}>{providerOptions()}</select></Field><Field label="模型连接地址"><input id="settings-ai-base-url" value={model.base_url || ""} onChange={(event) => updateModel({ base_url: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} placeholder="https://…" /></Field></div>
            <div className="grid gap-3 sm:grid-cols-2"><Field label="模型"><select id="settings-ai-model" value={model.model || ""} onChange={(event) => { const next = event.target.value; updateModel({ model: next, context_window_override: "" }); }} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()}>{modelOptions.map((value) => <option value={value} key={value}>{value}</option>)}</select></Field><Field label="推理强度"><select id="settings-ai-reasoning-effort" value={reasoningOptions.includes(model.reasoning_effort) ? model.reasoning_effort : reasoningOptions[0]} onChange={(event) => updateModel({ reasoning_effort: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()}>{reasoningOptions.map((value) => <option value={value} key={value}>{value}</option>)}</select></Field></div>
            <div className="flex items-center gap-2"><button type="button" className="rounded px-2.5 py-1.5 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void refreshModels().catch(() => undefined)}>获取模型列表</button><span className="text-[11px]" style={{ color: "var(--text-tertiary)" }}>Provider 模型目录{model.provider === "opencode-go" ? " · User-Agent 由服务端处理" : ""}</span></div>
            <div className="grid gap-3 sm:grid-cols-3"><Field label="超时（秒）"><input id="settings-ai-timeout" type="number" min="1" max="600" value={model.timeout_seconds || 30} onChange={(event) => updateModel({ timeout_seconds: Number(event.target.value) })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field><Field label="上下文窗口覆盖"><input id="settings-ai-context-override" type="number" min="1024" max="16777216" value={model.context_window_override || ""} onChange={(event) => updateModel({ context_window_override: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field><Field label="API Key（仅本次保存）"><input id="settings-ai-key" type="password" autoComplete="new-password" value={model.api_key || ""} onChange={(event) => updateModel({ api_key: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} placeholder={modelSaved.has_api_key ? "已配置，留空保持" : "输入 API Key"} /></Field></div>
            <div className="flex justify-end"><button type="submit" className="rounded px-2.5 py-1.5 text-xs font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={saving === "model"}>{saving === "model" ? "保存中…" : "保存模型设置"}</button></div>
          </form>
        </section>

        <section id="settings-agentic-rag" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}>
          <div className="mb-3"><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>Agentic RAG</h2><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>为检索编排保留独立的 provider 能力状态。</p></div>
          <dl className="mb-3 grid gap-2 rounded-md p-2 text-[11px] sm:grid-cols-4" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-secondary)" }}><div><dt style={{ color: "var(--text-tertiary)" }}>状态</dt><dd style={{ color: "var(--text-primary)" }}>{agenticSaved.status || "未知"}</dd></div><div><dt style={{ color: "var(--text-tertiary)" }}>Provider</dt><dd style={{ color: "var(--text-primary)" }}>{agentic.provider}</dd></div><div><dt style={{ color: "var(--text-tertiary)" }}>模型</dt><dd style={{ color: "var(--text-primary)" }}>{agentic.model || "未配置"}</dd></div><div><dt style={{ color: "var(--text-tertiary)" }}>上下文窗口</dt><dd id="settings-agentic-rag-context-window" style={{ color: "var(--text-primary)" }}>{contextLabel(agentic.context_window)}</dd></div></dl>
          <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void saveAgentic(); }}><label className="flex items-center gap-2 text-xs" style={{ color: "var(--text-secondary)" }}><input type="checkbox" checked={Boolean(agentic.enabled)} onChange={(event) => updateAgentic({ enabled: event.target.checked })} />启用 Agentic RAG</label><div className="grid gap-3 sm:grid-cols-2"><Field label="Provider"><select id="settings-agentic-rag-provider" value={agentic.provider} onChange={(event) => chooseAgenticProvider(event.target.value)} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()}>{providerOptions()}</select></Field><Field label="连接地址"><input id="settings-agentic-rag-base-url" value={agentic.base_url || ""} onChange={(event) => updateAgentic({ base_url: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} placeholder="https://…" /></Field></div><Field label="模型"><input id="settings-agentic-rag-model" value={agentic.model || ""} onChange={(event) => updateAgentic({ model: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} placeholder="model-name" /></Field><div className="flex items-center gap-2"><button type="button" className="rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)", minWidth: "120px" }} onClick={() => void service.agenticRagModelCatalog({ provider: agentic.provider, base_url: agentic.base_url, model: agentic.model }).catch(() => undefined)}>获取模型列表</button><span className="text-[11px]" style={{ color: "var(--text-tertiary)" }}>可选的 provider 能力探测</span></div><div className="grid gap-3 sm:grid-cols-3"><Field label="超时（秒）"><input id="settings-agentic-rag-timeout" type="number" min="1" max="120" value={agentic.timeout_seconds || 15} onChange={(event) => updateAgentic({ timeout_seconds: Number(event.target.value) })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field><Field label="上下文窗口覆盖"><input id="settings-agentic-rag-context-override" type="number" min="1024" max="16777216" value={agentic.context_window_override || ""} onChange={(event) => updateAgentic({ context_window_override: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field><Field label="最大输出 tokens"><input id="settings-agentic-rag-output" type="number" min="256" max="65536" value={agentic.max_output_tokens || ""} onChange={(event) => updateAgentic({ max_output_tokens: Number(event.target.value) })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field></div><div className="flex justify-end"><button type="submit" className="rounded px-2.5 py-1.5 text-xs font-medium text-white" style={{ background: "var(--accent-primary)", minWidth: "10rem" }} disabled={saving === "agentic"}>{saving === "agentic" ? "保存中…" : "保存 Agentic RAG 配置"}</button></div></form>
        </section>

        <section id="settings-rag" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}><div className="mb-3"><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>RAG</h2><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>控制当前项目的检索范围和排序权重。</p></div><form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void saveRag(); }}><label className="flex items-center gap-2 text-xs" style={{ color: "var(--text-secondary)" }}><input type="checkbox" checked={Boolean(rag.enabled)} onChange={(event) => updateRag({ enabled: event.target.checked })} />启用 RAG</label><div className="grid gap-3 sm:grid-cols-2"><Field label="最大结果数"><input id="settings-rag-max-results" type="number" min="1" max="100" value={rag.max_results} onChange={(event) => updateRag({ max_results: Number(event.target.value) })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field><Field label="检索模式"><select id="settings-rag-mode" value={rag.retrieval_mode} onChange={(event) => updateRag({ retrieval_mode: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()}><option value="hybrid">混合</option><option value="lexical">词法</option></select></Field></div><label className="flex items-center gap-2 text-xs" style={{ color: "var(--text-secondary)" }}><input type="checkbox" checked={Boolean(rag.include_story_data)} onChange={(event) => updateRag({ include_story_data: event.target.checked })} />包含故事资料</label><div className="flex justify-end"><button type="submit" className="rounded px-2.5 py-1.5 text-xs font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={saving === "rag"}>{saving === "rag" ? "保存中…" : "保存 RAG 设置"}</button></div></form></section>

        <section id="settings-embedding" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}><div className="mb-3"><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>Embedding 模型</h2><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>内置本地模型无需配置 provider secret。</p></div><form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void saveEmbedding(); }}><div className="grid gap-3 sm:grid-cols-2"><Field label="Provider"><select id="settings-embedding-provider" value={embedding.provider} onChange={(event) => updateEmbedding({ provider: event.target.value, model: event.target.value === "builtin-local" ? "storyide-local-hash-384" : embedding.model })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()}><option value="builtin-local">内置本地模型</option><option value="openai-compatible">OpenAI Compatible</option></select></Field><Field label="模型"><input id="settings-embedding-model" value={embedding.model || ""} readOnly={embedding.provider === "builtin-local"} onChange={(event) => updateEmbedding({ model: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field></div><div className="flex justify-end"><button type="submit" className="btn btn-primary btn-sm" disabled={saving === "embedding"}>{saving === "embedding" ? "保存中…" : "保存 Embedding 配置"}</button></div></form></section>

        <section id="settings-reranker" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>Reranker 模型</h2><form className="mt-3 space-y-3" onSubmit={(event) => { event.preventDefault(); void saveReranker(); }}><div className="grid gap-3 sm:grid-cols-2"><Field label="Provider"><select id="settings-reranker-provider" value={reranker.provider} onChange={(event) => updateReranker({ provider: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()}><option value="builtin-local">内置本地模型</option><option value="openai-compatible">OpenAI Compatible</option></select></Field><Field label="模型"><input id="settings-reranker-model" value={reranker.model || ""} onChange={(event) => updateReranker({ model: event.target.value })} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle()} /></Field></div><div className="flex justify-end"><button type="submit" className="btn btn-primary btn-sm" disabled={saving === "reranker"}>{saving === "reranker" ? "保存中…" : "保存 Reranker 配置"}</button></div></form></section>

        <section id="settings-device-preferences" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>编辑器偏好</h2><p className="mt-1 text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>主题、语言和布局偏好只保存到当前设备，不进入项目正典。</p><div id="react-device-preferences-root" className="mt-3" /><button type="button" className="mt-3 rounded px-2 py-1 text-xs" style={{ color: "var(--accent-primary)", border: "1px solid var(--border-primary)" }} onClick={() => void invokeWorkspace("goHome")}>返回文档工作区</button></section>
        <section id="settings-creation-preferences" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>创作偏好</h2><p className="mt-1 text-xs leading-5" style={{ color: "var(--text-tertiary)" }}>自动保存、Markdown 语义和 Agent 上下文沿用当前项目边界。</p></section>
        <section id="settings-backend-status" data-react-settings-section="true" className="mb-4 rounded-lg p-3" style={{ background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}><h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>后端与功能状态</h2><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>后端连接：<strong style={{ color: "var(--text-primary)" }}>{backendState}</strong></p><p className="mt-1 text-xs" style={{ color: "var(--text-tertiary)" }}>Secret 只由服务端 credential store 处理，不进入项目数据库、备份或 React store。</p></section>
      </div>
    </div>
  );
}
