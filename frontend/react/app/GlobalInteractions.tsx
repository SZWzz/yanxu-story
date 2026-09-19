import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { createApiClient } from "../services/api-client";
import { createProjectService } from "../services/project-service";
import { createSettingsService } from "../services/settings-service";
import type { NoteSummary } from "../services/service-types";
import { invokeWorkspace, syncWorkspacePreferences } from "./workspace-bridge";
import type { WorkspaceSnapshot } from "./workspace-types";
import { STORYIDE_EVENTS } from "../state/events";

type GlobalInteractionsProps = {
  initialSnapshot: WorkspaceSnapshot;
};

type ToastKind = "error" | "warning" | "success" | "info";
type Toast = { id: number; message: string; type: ToastKind };
type ThemeOption = { id: string; name: string; type?: string };
type LocaleOption = { code: string; name: string; flag?: string; storyide_ready?: boolean };
type RecordValue = Record<string, unknown>;

const api = createApiClient();
const settingsService = createSettingsService(api);
const projectService = createProjectService(api);

function records(value: unknown, key: string) {
  if (!value || typeof value !== "object") return [];
  const list = (value as RecordValue)[key];
  return Array.isArray(list) ? list.filter((item): item is RecordValue => Boolean(item && typeof item === "object")) : [];
}

function durationFor(type: ToastKind) {
  return type === "error" ? 8_000 : type === "warning" ? 6_000 : 4_000;
}

function normalizeToastType(value: unknown): ToastKind {
  return value === "error" || value === "warning" || value === "success" ? value : "info";
}

function applyThemeCss(themeId: string, payload: RecordValue) {
  const css = typeof payload.css === "string" ? payload.css : "";
  if (css) {
    let style = document.getElementById("dynamic-theme");
    if (!(style instanceof HTMLStyleElement)) {
      style = document.createElement("style");
      style.id = "dynamic-theme";
      document.head.appendChild(style);
    }
    style.textContent = css;
  }
  document.documentElement.dataset.theme = themeId;
  const themeType = typeof payload.type === "string"
    ? payload.type
    : /@theme-type:\s*(light|dark)/i.exec(css)?.[1] || (themeId === "light" ? "light" : "dark");
  document.documentElement.dataset.themeType = themeType.toLowerCase();
  const highlightTheme = document.getElementById("highlight-theme");
  if (highlightTheme instanceof HTMLLinkElement) {
    highlightTheme.href = themeType.toLowerCase() === "light"
      ? "/static/vendor/highlight.js/styles/github.min.css"
      : "/static/vendor/highlight.js/styles/github-dark.min.css";
  }
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", themeType.toLowerCase() === "light" ? "#2563EB" : "#111827");
}

function DevicePreferences({
  themes,
  locales,
  themeId,
  locale,
  busy,
  onTheme,
  onLocale,
}: {
  themes: ThemeOption[];
  locales: LocaleOption[];
  themeId: string;
  locale: string;
  busy: string;
  onTheme: (value: string) => void;
  onLocale: (value: string) => void;
}) {
  const inputStyle = { background: "var(--bg-primary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" };
  return (
    <div data-react-device-preferences="true" className="grid gap-3 sm:grid-cols-2">
      <label className="block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
        <span className="block mb-1">主题</span>
        <select id="settings-theme-select" value={themeId} onChange={(event) => onTheme(event.target.value)} disabled={busy === "theme"} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle}>
          {themes.map((theme) => <option value={theme.id} key={theme.id}>{theme.name || theme.id}</option>)}
        </select>
      </label>
      <label className="block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
        <span className="block mb-1">语言</span>
        <select id="settings-locale-select" value={locale} onChange={(event) => onLocale(event.target.value)} disabled={busy === "locale"} className="w-full rounded px-2 py-1.5 text-sm" style={inputStyle}>
          {locales.map((item) => <option value={item.code} key={item.code}>{[item.flag, item.name].filter(Boolean).join(" ") || item.code}</option>)}
        </select>
      </label>
      {busy ? <span className="text-[11px]" style={{ color: "var(--text-tertiary)" }} role="status">正在应用设备偏好…</span> : null}
    </div>
  );
}

export default function GlobalInteractions({ initialSnapshot }: GlobalInteractionsProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [themes, setThemes] = useState<ThemeOption[]>([]);
  const [locales, setLocales] = useState<LocaleOption[]>([]);
  const [themeId, setThemeId] = useState(() => localStorage.getItem("storyIDETheme") || document.documentElement.dataset.theme || "light");
  const [locale, setLocale] = useState(() => localStorage.getItem("locale") || (document.documentElement.lang === "zh" ? "zh-CN" : "en-US"));
  const [busy, setBusy] = useState("");
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [toastSequence, setToastSequence] = useState(0);
  const [quickOpen, setQuickOpen] = useState(false);
  const [quickQuery, setQuickQuery] = useState("");
  const [notes, setNotes] = useState<NoteSummary[]>([]);
  const [notesState, setNotesState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [portalTick, setPortalTick] = useState(0);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useEffect(() => {
    const legacyToastRegion = document.getElementById("legacy-toast-region");
    legacyToastRegion?.remove();
    document.getElementById("legacy-quick-switcher")?.remove();
    (window as Window & { __storyideReactGlobalInteractionsReady?: boolean }).__storyideReactGlobalInteractionsReady = true;
    return () => {
      (window as Window & { __storyideReactGlobalInteractionsReady?: boolean }).__storyideReactGlobalInteractionsReady = false;
    };
  }, []);

  useEffect(() => {
    const onToast = (event: Event) => {
      const detail = (event as CustomEvent<RecordValue>).detail || {};
      const message = typeof detail.message === "string" ? detail.message.trim() : "";
      if (!message) return;
      const type = normalizeToastType(detail.type);
      setToastSequence((value) => {
        const id = value + 1;
        setToasts((current) => [...current, { id, message, type }].slice(-4));
        window.setTimeout(() => setToasts((current) => current.filter((item) => item.id !== id)), Number(detail.durationMs) > 0 ? Number(detail.durationMs) : durationFor(type));
        return id;
      });
    };
    window.addEventListener(STORYIDE_EVENTS.toast, onToast);
    return () => window.removeEventListener(STORYIDE_EVENTS.toast, onToast);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([settingsService.themes(controller.signal), settingsService.locales(controller.signal)]).then(([themesResult, localesResult]) => {
      if (controller.signal.aborted) return;
      if (themesResult.status === "fulfilled") {
        const values = records(themesResult.value, "themes").map((item) => ({ id: String(item.id || ""), name: String(item.name || item.id || "") })).filter((item) => item.id);
        setThemes(values.length ? values : [{ id: "light", name: "🌞 Light" }, { id: "dark", name: "🌙 Dark" }]);
      } else {
        setThemes([{ id: "light", name: "🌞 Light" }, { id: "dark", name: "🌙 Dark" }]);
      }
      if (localesResult.status === "fulfilled") {
        const values = records(localesResult.value, "locales").map((item) => ({ code: String(item.code || ""), name: String(item.name || item.code || ""), flag: typeof item.flag === "string" ? item.flag : undefined, storyide_ready: Boolean(item.storyide_ready) })).filter((item) => item.code);
        setLocales(values.length ? values : [{ code: "en-US", name: "English", flag: "🇺🇸" }, { code: "zh-CN", name: "简体中文", flag: "🇨🇳" }]);
      } else {
        setLocales([{ code: "en-US", name: "English", flag: "🇺🇸" }, { code: "zh-CN", name: "简体中文", flag: "🇨🇳" }]);
      }
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const projectId = snapshot.projectId.trim();
    if (!projectId) {
      setNotes([]);
      setNotesState("ready");
      return undefined;
    }
    const controller = new AbortController();
    setNotesState("loading");
    void projectService.listNotes(projectId, { limit: 200, offset: 0 }).then((result) => {
      if (!controller.signal.aborted) {
        setNotes((result.notes || []).filter((note) => note.type === "note" || !note.type));
        setNotesState("ready");
      }
    }).catch(() => {
      if (!controller.signal.aborted) setNotesState("error");
    });
    return () => controller.abort();
  }, [snapshot.projectId, snapshot.documentTreeRevision]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.altKey && event.key.toLowerCase() === "p") {
        event.preventDefault();
        event.stopImmediatePropagation();
        setQuickOpen(true);
        setQuickQuery("");
      } else if (event.key === "Escape" && quickOpen) {
        event.preventDefault();
        event.stopImmediatePropagation();
        setQuickOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [quickOpen]);

  useEffect(() => {
    if (!quickOpen) return;
    document.getElementById("react-quick-switcher-input")?.focus();
  }, [quickOpen]);

  useEffect(() => {
    if (snapshot.activePanel === "settings") setPortalTick((value) => value + 1);
  }, [snapshot.activePanel]);

  const filteredNotes = useMemo(() => {
    const query = quickQuery.trim().toLocaleLowerCase();
    return notes.filter((note) => !query || [note.name, note.path].some((value) => String(value || "").toLocaleLowerCase().includes(query))).slice(0, 10);
  }, [notes, quickQuery]);

  const pushToast = (message: string, type: ToastKind = "info") => {
    window.dispatchEvent(new CustomEvent(STORYIDE_EVENTS.toast, { detail: { message, type, source: "react-global-interactions" } }));
  };

  const chooseTheme = async (nextTheme: string) => {
    setBusy("theme");
    try {
      const result = await settingsService.theme(nextTheme);
      applyThemeCss(nextTheme, result as RecordValue);
      localStorage.setItem("storyIDETheme", nextTheme);
      syncWorkspacePreferences({ theme: nextTheme });
      setThemeId(nextTheme);
      pushToast("主题已更新", "success");
    } catch (error) {
      pushToast(error instanceof Error ? error.message : "主题应用失败", "error");
    } finally {
      setBusy("");
    }
  };

  const chooseLocale = async (nextLocale: string) => {
    setBusy("locale");
    try {
      const translations = await settingsService.locale(nextLocale);
      localStorage.setItem("locale", nextLocale);
      document.documentElement.lang = nextLocale.split("-")[0];
      (window as Window & { __preloadedTranslations?: unknown }).__preloadedTranslations = translations;
      syncWorkspacePreferences({ locale: nextLocale, translations });
      setLocale(nextLocale);
      window.dispatchEvent(new CustomEvent("storyide-locale-changed", { detail: { locale: nextLocale } }));
      pushToast("语言已更新", "success");
    } catch (error) {
      pushToast(error instanceof Error ? error.message : "语言加载失败", "error");
    } finally {
      setBusy("");
    }
  };

  const quickSwitcherTarget = document.getElementById("react-global-interactions-root");
  const devicePreferencesTarget = portalTick >= 0 ? document.getElementById("react-device-preferences-root") : null;

  return (
    <>
      {quickSwitcherTarget && createPortal(
        <div id="react-global-interactions" data-react-global-interactions="true">
          {toasts.length > 0 && (
            <div data-react-toast-region="true" className="fixed z-[1300] flex w-[min(28rem,calc(100vw-2rem))] flex-col items-stretch gap-2 pointer-events-none" style={{ top: "max(1rem, env(safe-area-inset-top, 0px))", right: "max(1rem, env(safe-area-inset-right, 0px))" }} role="region" aria-label="通知" aria-live="polite">
              {toasts.map((toast) => <div key={toast.id} className="pointer-events-auto flex items-start gap-2 rounded-lg border shadow-lg px-3 py-2.5 text-sm" role={toast.type === "error" ? "alert" : "status"} style={{ background: "var(--bg-secondary)", color: "var(--text-primary)", borderColor: "var(--border-primary)", borderLeftWidth: 4, borderLeftStyle: "solid", borderLeftColor: toast.type === "error" ? "var(--error)" : toast.type === "warning" ? "var(--warning)" : toast.type === "success" ? "var(--success)" : "var(--accent-primary)" }}><span className="flex-1 min-w-0 break-words leading-snug">{toast.message}</span><button type="button" className="flex-shrink-0 rounded p-0.5" style={{ color: "var(--text-secondary)" }} aria-label="关闭通知" onClick={() => setToasts((current) => current.filter((item) => item.id !== toast.id))}>×</button></div>)}
            </div>
          )}
          {quickOpen && (
            <div data-react-quick-switcher="true" className="fixed inset-0 flex items-start justify-center pt-24" style={{ background: "rgba(0, 0, 0, 0.5)", zIndex: 1200 }} onMouseDown={(event) => { if (event.target === event.currentTarget) setQuickOpen(false); }}>
              <div className="rounded-lg shadow-2xl w-full max-w-lg mx-4 overflow-hidden" style={{ background: "var(--bg-primary)", border: "1px solid var(--border-primary)" }} onMouseDown={(event) => event.stopPropagation()}>
                <div className="p-3 border-b" style={{ borderColor: "var(--border-primary)" }}><input id="react-quick-switcher-input" value={quickQuery} onChange={(event) => setQuickQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && filteredNotes[0]) { void invokeWorkspace("loadNote", filteredNotes[0].path); setQuickOpen(false); } }} placeholder="搜索文档…" className="w-full px-3 py-2 rounded text-base outline-none" style={{ background: "var(--bg-secondary)", color: "var(--text-primary)", border: "1px solid var(--border-primary)" }} autoComplete="off" /> </div>
                <div className="max-h-80 overflow-y-auto" role="listbox" aria-label="文档结果">
                  {notesState === "loading" ? <div className="p-4 text-center text-sm" style={{ color: "var(--text-secondary)" }} role="status">正在读取文档…</div> : null}
                  {notesState !== "loading" && filteredNotes.length === 0 ? <div className="p-4 text-center text-sm" style={{ color: "var(--text-secondary)" }} role="status">没有匹配的文档</div> : null}
                  {filteredNotes.map((note) => <button type="button" key={String(note.path)} className="w-full px-4 py-3 text-left flex items-center gap-3" role="option" onClick={() => { void invokeWorkspace("loadNote", note.path); setQuickOpen(false); }}><span className="flex-1 min-w-0"><span className="block font-medium truncate" style={{ color: "var(--text-primary)" }}>{note.name || note.path}</span><span className="block text-xs truncate" style={{ color: "var(--text-secondary)" }}>{note.path}</span></span></button>)}
                </div>
                <div className="px-4 py-2 text-xs border-t" style={{ borderColor: "var(--border-primary)", color: "var(--text-secondary)", background: "var(--bg-secondary)" }}>↑↓ 选择 · Enter 打开 · Esc 关闭</div>
              </div>
            </div>
          )}
        </div>,
        quickSwitcherTarget,
      )}
      {devicePreferencesTarget ? createPortal(<DevicePreferences themes={themes} locales={locales} themeId={themeId} locale={locale} busy={busy} onTheme={(value) => void chooseTheme(value)} onLocale={(value) => void chooseLocale(value)} />, devicePreferencesTarget) : null}
    </>
  );
}
