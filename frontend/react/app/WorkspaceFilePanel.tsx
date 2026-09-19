import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createApiClient } from "../services/api-client";
import { createDocumentService } from "../services/document-service";
import { createProjectService } from "../services/project-service";
import { createStoryService } from "../services/story-service";
import type { NoteSummary, ProjectId, ProjectSummary } from "../services/service-types";
import { STORYIDE_EVENTS } from "../state/events";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace } from "./workspace-bridge";

type WorkspaceFilePanelProps = {
  initialSnapshot: WorkspaceSnapshot;
  onMounted?: () => void;
};

type FolderNode = {
  path: string;
  name: string;
  folders: FolderNode[];
  notes: NoteSummary[];
};

type NewEntryKind = "note" | "folder";
type NameModalKind = "note" | "folder" | "chapter";

const SYSTEM_NOTE_PATHS = new Set(["人物.md", "世界.md", "关系.md", "故事线.md"]);

const api = createApiClient();
const projectService = createProjectService(api);
const documentService = createDocumentService(api);
const storyService = createStoryService(api);

function displayName(path: string) {
  const name = path.split("/").pop() || path;
  return name.replace(/\.md$/i, "");
}

function normalizeEntryPath(value: string) {
  const normalized = value.trim().replaceAll("\\", "/").replace(/^\/+|\/+$/g, "");
  if (!normalized || normalized.startsWith(".") || normalized.split("/").some((part) => !part || part === "." || part === "..")) return null;
  return normalized;
}

function ensureFolder(root: FolderNode, path: string) {
  if (!path) return root;
  const parts = path.split("/");
  let current = root;
  const built: string[] = [];
  for (const part of parts) {
    built.push(part);
    const nextPath = built.join("/");
    let next = current.folders.find((folder) => folder.path === nextPath);
    if (!next) {
      next = { path: nextPath, name: part, folders: [], notes: [] };
      current.folders.push(next);
    }
    current = next;
  }
  return current;
}

function buildTree(notes: NoteSummary[], folders: string[]) {
  const root: FolderNode = { path: "", name: "", folders: [], notes: [] };
  folders.filter(Boolean).forEach((path) => ensureFolder(root, path));
  notes.forEach((note) => {
    const path = String(note.path || "");
    const parent = path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
    ensureFolder(root, parent).notes.push(note);
  });
  const sort = (folder: FolderNode) => {
    folder.folders.sort((left, right) => left.name.localeCompare(right.name, "zh-CN"));
    folder.notes.sort((left, right) => String(left.path).localeCompare(String(right.path), "zh-CN"));
    folder.folders.forEach(sort);
  };
  sort(root);
  return root;
}

function FolderIcon({ expanded }: { expanded: boolean }) {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H10l2 2h6.5A2.5 2.5 0 0 1 21 9.5v7A2.5 2.5 0 0 1 18.5 19h-13A2.5 2.5 0 0 1 3 16.5v-9Z" />
      {expanded ? <path d="m8 12 4 4 4-4" /> : <path d="m10 10 4 2-4 2" />}
    </svg>
  );
}

function NoteIcon({ media }: { media: boolean }) {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
      {media ? <><rect x="4" y="4" width="16" height="16" rx="2" /><circle cx="9" cy="9" r="1.5" /><path d="m20 15-4-4-7 7" /></> : <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v5h5M9 13h6M9 17h6" /></>}
    </svg>
  );
}

function NoteRow({ note, active, onOpen, onDragStart }: { note: NoteSummary; active: boolean; onOpen: () => void; onDragStart: (event: React.DragEvent) => void }) {
  const media = note.type && note.type !== "note";
  return (
    <button
      type="button"
      className="note-item w-full flex items-center gap-1.5 px-2 py-1.5 text-left text-xs rounded hover-accent"
      style={{ color: active ? "var(--on-accent, #fff)" : "var(--text-secondary)", background: active ? "var(--accent-primary)" : "transparent" }}
      data-path={String(note.path)}
      data-name={displayName(String(note.path))}
      data-type={note.type || "note"}
      aria-current={active ? "page" : undefined}
      title={String(note.path)}
      draggable
      onDragStart={onDragStart}
      onClick={onOpen}
    >
      <NoteIcon media={Boolean(media)} />
      <span className="truncate">{displayName(String(note.path))}</span>
    </button>
  );
}

function FolderBranch({
  folder,
  expanded,
  onToggle,
  onOpenNote,
  onOpenNewMenu,
  currentNote,
  onDragStart,
  onDrop,
}: {
  folder: FolderNode;
  expanded: Set<string>;
  onToggle: (path: string) => void;
  onOpenNote: (note: NoteSummary) => void;
  onOpenNewMenu: (folderPath: string | null) => void;
  currentNote: string;
  onDragStart: (event: React.DragEvent, path: string, kind: "note" | "folder") => void;
  onDrop: (event: React.DragEvent, path: string) => void;
}) {
  const isExpanded = expanded.has(folder.path);
  return (
    <li role="treeitem" aria-expanded={isExpanded}>
      <button
        type="button"
        className="folder-item hover-accent w-full flex items-center gap-1.5 px-2 py-1 text-sm text-left rounded"
        style={{ color: "var(--text-primary)" }}
        data-path={folder.path}
        data-name={folder.name}
        draggable
        onDragStart={(event) => onDragStart(event, folder.path, "folder")}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => onDrop(event, folder.path)}
        onClick={() => onToggle(folder.path)}
        aria-label={`${isExpanded ? "收起" : "展开"}文件夹 ${folder.name}`}
      >
        <span aria-hidden="true" style={{ color: "var(--text-tertiary)" }}><FolderIcon expanded={isExpanded} /></span>
        <span className="truncate font-medium">{folder.name}</span>
        {!folder.folders.length && !folder.notes.length ? <span className="text-xs" style={{ color: "var(--text-tertiary)" }}>（空）</span> : null}
        <span className="hover-buttons ml-auto flex gap-1" onClick={(event) => event.stopPropagation()}>
          <button type="button" className="rounded px-1.5 py-0.5 text-xs" style={{ color: "var(--text-secondary)", background: "var(--bg-tertiary)" }} onClick={() => onOpenNewMenu(folder.path)} aria-label={`在${folder.name}中新建`} title="在文件夹中新建">+</button>
        </span>
      </button>
      {isExpanded ? (
        <ul role="group" className="pl-3">
          {folder.folders.map((child) => (
            <FolderBranch key={child.path} folder={child} expanded={expanded} onToggle={onToggle} onOpenNote={onOpenNote} onOpenNewMenu={onOpenNewMenu} currentNote={currentNote} onDragStart={onDragStart} onDrop={onDrop} />
          ))}
          {folder.notes.map((note) => (
            <li key={String(note.path)} role="treeitem">
              <NoteRow note={note} active={currentNote === note.path} onOpen={() => onOpenNote(note)} onDragStart={(event) => onDragStart(event, String(note.path), "note")} />
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

export default function WorkspaceFilePanel({ initialSnapshot, onMounted }: WorkspaceFilePanelProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [projectId, setProjectId] = useState<ProjectId>(() => initialSnapshot.projectId || localStorage.getItem("storyProjectId") || "");
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [notes, setNotes] = useState<NoteSummary[]>([]);
  const [folders, setFolders] = useState<string[]>([]);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set([""]));
  const [status, setStatus] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [error, setError] = useState("");
  const [newEntryKind, setNewEntryKind] = useState<NewEntryKind | null>(null);
  const [newEntryPath, setNewEntryPath] = useState("");
  const [newEntryBusy, setNewEntryBusy] = useState(false);
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [newProjectId, setNewProjectId] = useState("");
  const [newProjectName, setNewProjectName] = useState("");
  const [newProjectBusy, setNewProjectBusy] = useState(false);
  const [newMenuOpen, setNewMenuOpen] = useState(false);
  const [newMenuFolder, setNewMenuFolder] = useState<string | null>(null);
  const [sortMode, setSortMode] = useState<"name" | "path">("name");
  const [nameModalKind, setNameModalKind] = useState<NameModalKind | null>(null);
  const [nameModalFolder, setNameModalFolder] = useState("");
  const [nameModalValue, setNameModalValue] = useState("");
  const [nameModalBusy, setNameModalBusy] = useState(false);
  const requestGeneration = useRef(0);
  const documentTreeRevision = useRef(initialSnapshot.documentTreeRevision);

  useLayoutEffect(() => {
    // The static host keeps this block as a mount-failure fallback. Once the
    // React file surface is committed, remove only the legacy story subsection
    // so the old hidden menu cannot retain a duplicate story action id.
    document.querySelectorAll<HTMLElement>('#story-new-story-actions:not([data-react-new-story-actions="true"])').forEach((node) => node.remove());
  }, []);

  const load = useCallback(async (targetProjectId: ProjectId) => {
    const normalized = String(targetProjectId || "").trim();
    const generation = ++requestGeneration.current;
    setStatus("loading");
    setError("");
    try {
      const catalog = await projectService.listProjects();
      if (generation !== requestGeneration.current) return;
      setProjects(catalog.projects || []);
      if (!normalized) {
        setNotes([]);
        setFolders([]);
        setStatus("ready");
        return;
      }
      const data = await projectService.listNotes(normalized);
      if (generation !== requestGeneration.current) return;
      setNotes(data.notes || []);
      setFolders(data.folders || []);
      setStatus("ready");
    } catch (loadError) {
      if (generation !== requestGeneration.current) return;
      setStatus("error");
      setError(loadError instanceof Error ? loadError.message : "工作区加载失败");
    }
  }, []);

  useEffect(() => {
    onMounted?.();
    void load(projectId);
  }, [load, onMounted]);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (!detail) return;
      setSnapshot(detail);
      if (detail.createNameModalOpen && !nameModalKind && detail.createNameModalKind) {
        setNameModalKind(detail.createNameModalKind);
        setNameModalFolder(detail.createNameModalTargetFolder);
        setNameModalValue(detail.createNameModalInput);
      }
      if (detail.projectId && detail.projectId !== projectId) {
        documentTreeRevision.current = detail.documentTreeRevision;
        setProjectId(detail.projectId);
        void load(detail.projectId);
      } else if (detail.projectId === projectId && detail.documentTreeRevision !== documentTreeRevision.current) {
        documentTreeRevision.current = detail.documentTreeRevision;
        void load(projectId);
      }
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, [load, nameModalKind, projectId]);

  useLayoutEffect(() => {
    if (!nameModalKind) return;
    document.getElementById("legacy-create-name-modal")?.remove();
  }, [nameModalKind]);

  useEffect(() => {
    if (!newMenuOpen) return undefined;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setNewMenuOpen(false);
    };
    const closeOnOutsideClick = (event: MouseEvent) => {
      const target = event.target;
      if (target instanceof Element && !target.closest("[data-react-new-menu], #global-new-button")) {
        setNewMenuOpen(false);
      }
    };
    window.addEventListener("keydown", closeOnEscape);
    window.addEventListener("mousedown", closeOnOutsideClick);
    return () => {
      window.removeEventListener("keydown", closeOnEscape);
      window.removeEventListener("mousedown", closeOnOutsideClick);
    };
  }, [newMenuOpen]);

  const tree = useMemo(() => buildTree(notes, folders), [notes, folders]);
  const activeProject = projects.find((project) => project.id === projectId);

  const selectProject = async (nextProjectId: string) => {
    if (!nextProjectId || nextProjectId === projectId) return;
    setProjectId(nextProjectId);
    localStorage.setItem("storyProjectId", nextProjectId);
    await Promise.resolve(invokeWorkspace("loadStoryProjects"));
    await Promise.resolve(invokeWorkspace("openStoryProject", nextProjectId));
    await load(nextProjectId);
  };

  const submitNewProject = async (event: React.FormEvent) => {
    event.preventDefault();
    const id = normalizeEntryPath(newProjectId);
    const name = newProjectName.trim();
    if (!id || !name) return;
    setNewProjectBusy(true);
    setError("");
    try {
      const project = await projectService.createProject({ project_id: id, name });
      await Promise.resolve(invokeWorkspace("loadStoryProjects"));
      await Promise.resolve(invokeWorkspace("openStoryProject", project.id));
      setNewProjectOpen(false);
      setNewProjectId("");
      setNewProjectName("");
      setProjectId(project.id);
      localStorage.setItem("storyProjectId", project.id);
      await load(project.id);
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : "项目创建失败");
    } finally {
      setNewProjectBusy(false);
    }
  };

  const submitNewEntry = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!projectId || !newEntryKind) return;
    const normalized = normalizeEntryPath(newEntryPath);
    if (!normalized) {
      setError("请输入有效的相对路径");
      return;
    }
    const path = newEntryKind === "note" && !/\.md$/i.test(normalized) ? `${normalized}.md` : normalized;
    setNewEntryBusy(true);
    setError("");
    try {
      if (newEntryKind === "note") await documentService.create(projectId, path);
      else await projectService.createFolder(projectId, path);
      setNewEntryKind(null);
      setNewEntryPath("");
      await load(projectId);
      if (newEntryKind === "note") await Promise.resolve(invokeWorkspace("loadNote", path));
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : "创建失败");
    } finally {
      setNewEntryBusy(false);
    }
  };

  const moveItem = async (event: React.DragEvent, targetFolder: string) => {
    event.preventDefault();
    const sourcePath = event.dataTransfer.getData("text/storyide-path");
    const kind = event.dataTransfer.getData("text/storyide-kind");
    if (!sourcePath || sourcePath === targetFolder || sourcePath.startsWith(`${targetFolder}/`)) return;
    const name = sourcePath.split("/").pop() || sourcePath;
    const destination = targetFolder ? `${targetFolder}/${name}` : name;
    try {
      if (kind === "folder") await projectService.moveFolder(projectId, sourcePath, destination);
      else await projectService.moveNote(projectId, sourcePath, destination);
      await load(projectId);
    } catch (moveError) {
      setError(moveError instanceof Error ? moveError.message : "移动失败");
    }
  };

  const beginDrag = (event: React.DragEvent, path: string, kind: "note" | "folder") => {
    event.dataTransfer.setData("text/storyide-path", path);
    event.dataTransfer.setData("text/storyide-kind", kind);
    event.dataTransfer.effectAllowed = "move";
  };

  const toggleFolder = (path: string) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  const expandAllFolders = () => setExpanded(new Set(["", ...folders]));
  const collapseAllFolders = () => setExpanded(new Set([""]));

  const openNewMenu = (folderPath: string | null = null) => {
    void invokeWorkspace("closeDropdown");
    setNewMenuFolder(folderPath);
    setNewMenuOpen(true);
  };

  const closeNewMenu = () => {
    setNewMenuOpen(false);
    setNewMenuFolder(null);
  };

  const inferredNewFolder = (explicitFolder: string | null) => {
    if (explicitFolder !== null) return explicitFolder;
    const current = String(snapshot.currentNote || "");
    return current.includes("/") ? current.slice(0, current.lastIndexOf("/")) : "";
  };

  const openNameModal = (kind: NameModalKind, explicitFolder: string | null = null) => {
    closeNewMenu();
    if (!projectId || (kind === "chapter" && !snapshot.storyProjectReady)) {
      void invokeWorkspace("openStoryProjectCreator", kind);
      return;
    }
    setNameModalKind(kind);
    setNameModalFolder(inferredNewFolder(explicitFolder));
    setNameModalValue("");
    setError("");
  };

  const closeNameModal = () => {
    setNameModalKind(null);
    setNameModalFolder("");
    setNameModalValue("");
  };

  const submitNameModal = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!nameModalKind || !projectId) return;
    const raw = nameModalValue.trim();
    const normalized = normalizeEntryPath(raw);
    if (!normalized || (nameModalFolder && normalized.includes("/"))) {
      setError(nameModalFolder ? "请输入当前文件夹中的名称" : "请输入有效的相对路径");
      return;
    }
    const path = nameModalKind === "folder"
      ? (nameModalFolder ? `${nameModalFolder}/${normalized}` : normalized)
      : (() => {
          const fileName = /\.md$/i.test(normalized) ? normalized : `${normalized}.md`;
          return nameModalFolder ? `${nameModalFolder}/${fileName}` : fileName;
        })();
    setNameModalBusy(true);
    setError("");
    try {
      if (nameModalKind === "chapter") {
        await storyService.createChapter(projectId, {
          note_path: path,
          title: normalized.replace(/\.md$/i, ""),
          status: "planned",
          content: "",
        });
        await Promise.resolve(invokeWorkspace("refreshStoryAuthorDocuments"));
        await Promise.resolve(invokeWorkspace("loadNote", path));
      } else if (nameModalKind === "note") {
        await documentService.create(projectId, path);
        await Promise.resolve(invokeWorkspace("loadNotes", { silent: true }));
        await Promise.resolve(invokeWorkspace("loadNote", path));
      } else {
        await projectService.createFolder(projectId, path);
        await Promise.resolve(invokeWorkspace("loadNotes", { silent: true }));
        await Promise.resolve(invokeWorkspace("goToHomepageFolder", path));
      }
      closeNameModal();
    } catch (createError) {
      setError(createError instanceof TypeError ? "创建结果未知，请刷新后确认文件状态。" : createError instanceof Error ? createError.message : "创建失败，请稍后重试。");
    } finally {
      setNameModalBusy(false);
    }
  };

  const runNewAction = (method: string, ...args: unknown[]) => {
    closeNewMenu();
    void invokeWorkspace(method, ...args);
  };

  return (
    <div id="react-file-panel" data-react-file-panel="true" className="sidebar-file-panel flex flex-col h-full" style={{ display: snapshot.activePanel === "files" ? "flex" : "none", position: "relative" }}>
      <div id="react-sidebar-files-header" className="sidebar-files-header sidebar-panel-header flex-shrink-0 justify-between">
        <span>文件</span>
        <div className="flex items-center gap-1">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setNewProjectOpen((open) => !open)} aria-expanded={newProjectOpen}>项目</button>
          <button type="button" className="btn btn-ghost btn-icon btn-sm" onClick={() => setNewEntryKind("folder")} aria-label="新建文件夹" title="新建文件夹">＋</button>
          <button id="global-new-button" type="button" className="btn btn-primary sidebar-new-button text-xs text-white" onClick={() => (newMenuOpen ? closeNewMenu() : openNewMenu())} aria-haspopup="menu" aria-expanded={newMenuOpen}>+ 新建</button>
        </div>
      </div>

      {newMenuOpen ? (
        <div data-react-new-menu="true" className="rounded-lg shadow-lg" role="menu" aria-label="新建" style={{ position: "absolute", top: "3.25rem", right: "0.5rem", zIndex: 1000, minWidth: "220px", background: "var(--bg-secondary)", border: "1px solid var(--border-primary)" }}>
          <div id="story-new-story-actions" data-react-new-story-actions="true" className="px-2 pb-2 mb-1" style={{ borderBottom: "1px solid var(--border-primary)" }}>
            <div className="px-2 pt-1 pb-2 text-[10px] font-semibold uppercase tracking-wide" style={{ color: "var(--text-tertiary)" }}>故事入口</div>
            <button type="button" role="menuitem" className="w-full px-2 py-2 text-sm text-left rounded" style={{ color: "var(--text-primary)" }} onClick={() => openNameModal("chapter", newMenuFolder)}>📖 新建章节</button>
            <button type="button" role="menuitem" className="w-full px-2 py-2 text-sm text-left rounded" style={{ color: "var(--text-primary)" }} onClick={() => runNewAction("openStoryProjectCreator")}>🌐 新建项目</button>
            <button type="button" role="menuitem" className="w-full px-2 py-2 text-sm text-left rounded" style={{ color: "var(--text-primary)" }} onClick={() => runNewAction("createNewDrawing")}>✏️ 新建绘图</button>
          </div>
          <div className="px-2 pt-1 pb-1 text-[10px] font-semibold uppercase tracking-wide" style={{ color: "var(--text-tertiary)" }}>文档入口</div>
          <button type="button" role="menuitem" className="w-full px-4 py-2.5 text-sm text-left" style={{ color: "var(--text-primary)" }} onClick={() => openNameModal("note", newMenuFolder)}>📝 新建文档</button>
          <button type="button" role="menuitem" className="w-full px-4 py-2.5 text-sm text-left" style={{ color: "var(--text-primary)" }} onClick={() => openNameModal("folder", newMenuFolder)}>📁 新建文件夹</button>
          <button type="button" role="menuitem" className="w-full px-4 py-2.5 text-sm text-left" style={{ color: "var(--text-primary)" }} onClick={() => runNewAction("openTemplateModal")}>📄 从模板新建</button>
        </div>
      ) : null}

      {nameModalKind ? (
        <div id="react-create-name-modal" data-react-name-modal="true" className="fixed inset-0 flex items-center justify-center" style={{ background: "rgba(0, 0, 0, 0.5)", zIndex: 1100 }} role="dialog" aria-modal="true" aria-labelledby="react-create-name-modal-title" onMouseDown={(event) => { if (event.target === event.currentTarget) closeNameModal(); }}>
          <form className="rounded-lg shadow-xl p-6 max-w-md w-full mx-4" style={{ background: "var(--bg-secondary)", color: "var(--text-primary)" }} onSubmit={(event) => void submitNameModal(event)}>
            <h2 id="react-create-name-modal-title" className="text-xl font-bold mb-2" style={{ color: "var(--text-primary)" }}>{nameModalKind === "chapter" ? "新建章节" : nameModalKind === "folder" ? "新建文件夹" : "新建文档"}</h2>
            <p className="text-sm mb-4" style={{ color: "var(--text-secondary)" }}>{nameModalFolder ? `将在 ${nameModalFolder} 中创建。` : "可以输入相对路径，正文和故事资料仍按当前项目隔离。"}</p>
            <label htmlFor="create-name-modal-input" className="block text-sm font-medium mb-2" style={{ color: "var(--text-secondary)" }}>{nameModalKind === "chapter" ? "章节标题" : nameModalKind === "folder" ? "文件夹名称" : "文档名称"}</label>
            <input id="create-name-modal-input" type="text" value={nameModalValue} onChange={(event) => setNameModalValue(event.target.value)} placeholder={nameModalKind === "chapter" ? "章节标题" : nameModalKind === "folder" ? "文件夹名称" : "文档名称"} className="w-full px-3 py-2 rounded border" style={{ background: "var(--bg-tertiary)", color: "var(--text-primary)", borderColor: "var(--border-primary)" }} autoFocus autoComplete="off" onKeyDown={(event) => { if (event.key === "Escape") { event.preventDefault(); closeNameModal(); } }} />
            {error ? <div className="mt-3 text-sm" style={{ color: "var(--error, #b91c1c)" }} role="alert">{error}</div> : null}
            <div className="flex gap-2 mt-4">
              <button type="submit" className="flex-1 px-4 py-2 rounded font-medium text-white" style={{ background: "var(--accent-primary)" }} disabled={nameModalBusy}>{nameModalBusy ? "创建中…" : "创建"}</button>
              <button type="button" className="flex-1 px-4 py-2 rounded font-medium" style={{ background: "var(--bg-tertiary)", color: "var(--text-primary)" }} onClick={closeNameModal}>取消</button>
            </div>
          </form>
        </div>
      ) : null}

      {newProjectOpen ? (
        <form className="p-2 space-y-2 border-b" style={{ borderColor: "var(--border-primary)" }} onSubmit={submitNewProject}>
          <label className="block text-xs" htmlFor="react-new-project-id">项目 ID</label>
          <input id="react-new-project-id" className="w-full rounded px-2 py-1.5 text-sm" value={newProjectId} onChange={(event) => setNewProjectId(event.target.value)} placeholder="my-story" required />
          <label className="block text-xs" htmlFor="react-new-project-name">项目名称</label>
          <input id="react-new-project-name" className="w-full rounded px-2 py-1.5 text-sm" value={newProjectName} onChange={(event) => setNewProjectName(event.target.value)} placeholder="我的故事" required />
          <button type="submit" className="btn btn-primary btn-sm text-white" disabled={newProjectBusy}>{newProjectBusy ? "创建中…" : "创建项目"}</button>
        </form>
      ) : null}

      {newEntryKind ? (
        <form className="p-2 space-y-2 border-b" style={{ borderColor: "var(--border-primary)" }} onSubmit={submitNewEntry}>
          <label className="block text-xs" htmlFor="react-new-entry-path">{newEntryKind === "note" ? "新建文档路径" : "新建文件夹路径"}</label>
          <input id="react-new-entry-path" className="w-full rounded px-2 py-1.5 text-sm" value={newEntryPath} onChange={(event) => setNewEntryPath(event.target.value)} placeholder={newEntryKind === "note" ? "章节/第一章.md" : "章节"} required />
          <div className="flex gap-1">
            <button type="submit" className="btn btn-primary btn-sm text-white" disabled={newEntryBusy}>{newEntryBusy ? "创建中…" : "创建"}</button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setNewEntryKind(null)}>取消</button>
          </div>
        </form>
      ) : null}

      <div className="sidebar-project-tree flex-1 overflow-y-auto custom-scrollbar p-2">
        <div className="sidebar-project-root mb-2">
          <div className="sidebar-project-root-header flex items-center gap-1 px-2 py-1.5">
            <label className="sr-only" htmlFor="react-project-switcher">当前项目</label>
            <select id="react-project-switcher" className="min-w-0 flex-1 rounded px-2 py-1 text-sm" value={projectId} onChange={(event) => void selectProject(event.target.value)} aria-label="当前项目">
              <option value="">选择项目</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.name || project.id}</option>)}
            </select>
            <span id="react-project-root-label" className="text-xs truncate" style={{ color: "var(--text-tertiary)" }}>{activeProject?.name || projectId || "未选择"}</span>
          </div>
        </div>

        <div id="react-sidebar-tree-toolbar" className="sidebar-tree-toolbar text-xs px-2 py-1 mb-2">
          <div className="sidebar-tree-toolbar-main flex items-center justify-between mb-1">
            <span style={{ color: "var(--text-tertiary)" }}>文件夹与文档</span>
            <div className="sidebar-tree-toolbar-actions flex gap-0.5">
              <button type="button" className="sidebar-tree-toolbar-action text-xs px-1.5 py-0.5 rounded" title="切换排序" aria-label="切换排序" style={{ opacity: 0.7 }} onClick={() => setSortMode((current) => current === "name" ? "path" : "name")}>{sortMode === "name" ? "↕" : "⇅"}</button>
              <button type="button" className="sidebar-tree-toolbar-action text-xs px-1.5 py-0.5 rounded" title="展开全部文件夹" aria-label="展开全部文件夹" style={{ opacity: 0.7 }} onClick={expandAllFolders}>📂</button>
              <button type="button" className="sidebar-tree-toolbar-action text-xs px-1.5 py-0.5 rounded" title="收起全部文件夹" aria-label="收起全部文件夹" style={{ opacity: 0.7 }} onClick={collapseAllFolders}>📁</button>
            </div>
          </div>
          <div
            id="react-sidebar-drag-zone"
            className="sidebar-drag-zone text-xs px-2 py-1 mb-2 rounded transition-all font-medium text-center"
            style={{ minHeight: "28px", lineHeight: "20px", display: "flex", alignItems: "center", justifyContent: "center", color: "var(--text-tertiary)", opacity: 0.8, border: "1px dashed var(--border-secondary)" }}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => void moveItem(event, "")}
          >
            拖到这里移动到项目根目录
          </div>
        </div>

        {status === "loading" ? <div role="status" aria-busy="true" className="p-3 text-xs" style={{ color: "var(--text-tertiary)" }}>正在加载文件…</div> : null}
        {status === "error" ? <div role="alert" className="p-3 text-xs" style={{ color: "var(--error)" }}>{error}</div> : null}
        {status === "ready" && !error && projectId && !notes.length && !folders.length ? <div role="status" className="p-3 text-xs" style={{ color: "var(--text-tertiary)" }}>还没有文件。使用“新建”开始写作。</div> : null}
        {status === "ready" && projectId ? (
          <ul role="tree" aria-label="项目文件">
            {tree.folders.map((folder) => <FolderBranch key={folder.path} folder={folder} expanded={expanded} onToggle={toggleFolder} onOpenNote={(note) => void Promise.resolve(invokeWorkspace("loadNote", note.path))} onOpenNewMenu={openNewMenu} currentNote={snapshot.currentNote} onDragStart={beginDrag} onDrop={(event, path) => void moveItem(event, path)} />)}
          </ul>
        ) : null}
        {status === "ready" && projectId ? (
          <div id="react-root-file-groups">
            <section data-story-files-group="system" aria-label="故事资料" className="story-files-group mb-2">
              <div className="px-2 py-1 text-xs font-semibold" style={{ color: "var(--text-tertiary)" }}>故事资料</div>
              {tree.notes.filter((note) => SYSTEM_NOTE_PATHS.has(String(note.path))).map((note) => <NoteRow key={String(note.path)} note={note} active={snapshot.currentNote === note.path} onOpen={() => void Promise.resolve(invokeWorkspace("loadNote", note.path))} onDragStart={(event) => beginDrag(event, String(note.path), "note")} />)}
            </section>
            <section data-story-files-group="user" aria-label="用户文件" className="story-files-group">
              {tree.notes.filter((note) => !SYSTEM_NOTE_PATHS.has(String(note.path))).map((note) => <NoteRow key={String(note.path)} note={note} active={snapshot.currentNote === note.path} onOpen={() => void Promise.resolve(invokeWorkspace("loadNote", note.path))} onDragStart={(event) => beginDrag(event, String(note.path), "note")} />)}
            </section>
          </div>
        ) : null}
        {error && status !== "error" ? <div role="alert" className="p-2 text-xs" style={{ color: "var(--error)" }}>{error}</div> : null}
      </div>
    </div>
  );
}
