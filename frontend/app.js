// StoryIDE Frontend Application

// Configuration constants
const CONFIG = {
    AUTOSAVE_DELAY: 1000,              // ms - Fallback only; runtime value lives on this.autosaveDelayMs (hydrated from /api/config). Used by autoSave() and _drawingScheduleAutosave().
    DEFAULT_THEME: 'light',            // Fallback only; runtime value lives on this.defaultTheme (hydrated from /api/config). Used by initTheme() when localStorage has no saved preference.
    UPLOAD_MAX_NOTE_MB: 10,            // MB - Fallback only; runtime value lives on this.uploadMaxNoteMb (hydrated from /api/config). Used by importMarkdownFile() to cap drag-drop .md imports.
    /** Must match drawingRedraw() fill and eraser stroke color (opaque “whiteboard”). */
    DRAWING_BACKGROUND: '#ffffff',
    /**
     * Drawing document size (intrinsic resolution). Pointer events, ops and the saved
     * PNG all live in this fixed space; the display canvas may render smaller.
     */
    DRAWING_DEFAULT_DOC_W: 1200,
    DRAWING_DEFAULT_DOC_H: 800,
    /** Hard bounds applied when (re)loading or creating a drawing. */
    DRAWING_MIN_DOC_DIM: 64,
    DRAWING_MAX_DOC_DIM: 4096,
    SEARCH_DEBOUNCE_DELAY: 500,        // ms - Delay before running note search while typing
    SEARCH_MIN_QUERY_LENGTH: 2,        // Shorter queries show the folder tree instead of searching
    SHARE_SLUG_MIN_LENGTH: 3,          // Mirrors SLUG_MIN_LENGTH in backend/share.py
    SHARE_SLUG_MAX_LENGTH: 64,         // Mirrors SLUG_MAX_LENGTH in backend/share.py
    SHARE_SLUG_WORDS: 4,               // Words pulled from a note when suggesting a link name
    SHARE_SLUG_CHECK_DEBOUNCE: 300,    // ms - Delay before asking the server whether a name is free
    SAVE_INDICATOR_DURATION: 2000,     // ms - How long to show "saved" indicator
    SCROLL_SYNC_DELAY: 50,             // ms - Delay to prevent scroll sync interference
    SCROLL_SYNC_MAX_RETRIES: 10,       // Maximum attempts to find editor/preview elements
    SCROLL_SYNC_RETRY_INTERVAL: 100,   // ms - Time between setupScrollSync retries
    MAX_UNDO_HISTORY: 50,              // Maximum number of undo steps to keep
    DEFAULT_SIDEBAR_WIDTH: 256,        // px - Default sidebar width (w-64 in Tailwind)
    TOAST_MAX_VISIBLE: 4,              // Max stacked toasts; oldest dropped when exceeded
    TOAST_DURATION_ERROR_MS: 7000,
    TOAST_DURATION_WARNING_MS: 5500,
    TOAST_DURATION_INFO_MS: 4500,
    TOAST_DURATION_SUCCESS_MS: 3500,
    AGENT_MAX_TURNS: 100,
    AGENT_MAX_EVENTS: 500,
    AGENT_TIMELINE_PAGE_SIZE: 200,
    AGENT_MAX_TIMELINE_PAGES: 8,
};

/** Heroicons outline "share" (same d= as shared-note icon in the file tree) */
const SHARE_ICON_PATH = 'M8.684 13.342C8.886 12.938 9 12.482 9 12c0-.482-.114-.938-.316-1.342m0 2.684a3 3 0 110-2.684m0 2.684l6.632 3.316m-6.632-6l6.632-3.316m0 0a3 3 0 105.367-2.684 3 3 0 00-5.367 2.684zm0 9.316a3 3 0 105.368 2.684 3 3 0 00-5.368-2.684z';

/**
 * Latin letters that Unicode decomposition cannot reduce to an ASCII base letter.
 * Accents come off "ó" and "ż" on their own, but "ł" and "ß" are indivisible, so
 * without this they read as punctuation: "żółty" would become "zo-ty".
 */
const SLUG_TRANSLITERATIONS = {
    'ł': 'l', 'ø': 'o', 'ß': 'ss', 'đ': 'd', 'ð': 'd', 'þ': 'th',
    'æ': 'ae', 'œ': 'oe', 'ħ': 'h', 'ı': 'i', 'ŧ': 't',
};
const SLUG_TRANSLITERATION_RE = new RegExp(`[${Object.keys(SLUG_TRANSLITERATIONS).join('')}]`, 'gi');

// localStorage settings configuration - centralized definition of all persisted settings
const LOCAL_SETTINGS = {
    // Boolean settings
    syntaxHighlightEnabled: { key: 'syntaxHighlightEnabled', type: 'boolean', default: false },
    storyEntityHighlightEnabled: { key: 'storyEntityHighlightEnabled', type: 'boolean', default: true },
    readableLineLength: { key: 'readableLineLength', type: 'boolean', default: true },
    favoritesExpanded: { key: 'favoritesExpanded', type: 'boolean', default: true },
    tagsExpanded: { key: 'tagsExpanded', type: 'boolean', default: false },
    hideUnderscoreFolders: { key: 'hideUnderscoreFolders', type: 'boolean', default: false },
    tabInsertsTab: { key: 'tabInsertsTab', type: 'boolean', default: false },
    sidebarPanelCollapsed: { key: 'sidebarPanelCollapsed', type: 'boolean', default: false },
    storyContextOpen: { key: 'storyContextOpen', type: 'boolean', default: false },
    storyTaskDockOpen: { key: 'storyTaskDockOpen', type: 'boolean', default: false },
    storyProjectId: { key: 'storyProjectId', type: 'string', default: '' },
    autoFillNoteTitle: { key: 'autoFillNoteTitle', type: 'boolean', default: false },
    // Landmark-anchored editor/preview scroll sync. Off by default: percentage sync
    // is cheaper and adequate for plain prose, while anchoring earns its cost on
    // notes with images, tables or code blocks.
    smartScrollSync: { key: 'smartScrollSync', type: 'boolean', default: false },
    // String settings
    sortMode: { key: 'sortMode', type: 'string', default: 'a-z' },
    newButtonAction: {
        key: 'newButtonAction', type: 'string', default: 'chooser',
        valid: ['chooser', 'chapter', 'project', 'note', 'folder', 'template', 'drawing']
    },
    lastUsedTemplate: { key: 'lastUsedTemplate', type: 'string', default: '' },
    // Number settings with validation
    sidebarWidth: { key: 'sidebarWidth', type: 'number', default: CONFIG.DEFAULT_SIDEBAR_WIDTH, min: 200, max: 600 },
    editorWidth: { key: 'editorWidth', type: 'number', default: 50, min: 20, max: 80 },
    // String settings with validation
    viewMode: { key: 'viewMode', type: 'string', default: 'split', valid: ['edit', 'split', 'preview'] },
    storyEntityHighlightKind: {
        key: 'storyEntityHighlightKind', type: 'string', default: 'all',
        valid: ['all', 'character', 'organization', 'faction', 'place', 'world', 'item', 'object', 'event', 'thread', 'world_rule', 'term', 'fact']
    },
    // JSON settings
    favorites: { key: 'noteFavorites', type: 'json', default: [] },
};

// Centralized error handling
const ErrorHandler = {
    /**
     * Handle errors consistently across the app
     * @param {string} operation - The operation that failed (e.g., "load notes", "save note")
     * @param {Error} error - The error object
     * @param {boolean} notify - Whether to show a toast (listens on storyide:toast)
     */
    handle(operation, error, notify = true) {
        console.error(`Failed to ${operation}:`, error);
        if (notify) {
            const message = `Failed to ${operation}. Please try again.`;
            window.dispatchEvent(new CustomEvent('storyide:toast', {
                detail: { message, type: 'error' }
            }));
        }
    }
};

/**
 * Centralized filename validation
 * Supports Unicode characters (international text) but blocks dangerous filesystem characters.
 * Does NOT silently modify filenames - validates and returns status.
 */
const FilenameValidator = {
    // Characters that are forbidden in filenames across Windows/macOS/Linux
    // Windows: \ / : * ? " < > |
    // macOS: / :
    // Linux: / \0
    // Common set to block (including control characters)
    FORBIDDEN_CHARS: /[\\/:*?"<>|\x00-\x1f]/,
    
    // For display purposes - human readable list
    FORBIDDEN_CHARS_DISPLAY: '\\ / : * ? " < > |',
    
    /**
     * Validate a filename (single segment, no path separators)
     * @param {string} name - The filename to validate
     * @returns {{ valid: boolean, error?: string, sanitized?: string }}
     */
    validateFilename(name) {
        if (!name || typeof name !== 'string') {
            return { valid: false, error: 'empty' };
        }
        
        const trimmed = name.trim();
        if (!trimmed) {
            return { valid: false, error: 'empty' };
        }
        
        // Check for forbidden characters
        if (this.FORBIDDEN_CHARS.test(trimmed)) {
            return { 
                valid: false, 
                error: 'forbidden_chars',
                forbiddenChars: this.FORBIDDEN_CHARS_DISPLAY
            };
        }
        
        // Check for reserved Windows names (case-insensitive)
        const reservedNames = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)/i;
        if (reservedNames.test(trimmed)) {
            return { valid: false, error: 'reserved_name' };
        }
        
        // Check for names starting/ending with dots or spaces (problematic on some systems)
        if (trimmed.startsWith('.') && trimmed.length === 1) {
            return { valid: false, error: 'invalid_dot' };
        }
        if (trimmed.endsWith('.') || trimmed.endsWith(' ')) {
            return { valid: false, error: 'trailing_dot_space' };
        }
        
        return { valid: true, sanitized: trimmed };
    },
    
    /**
     * Validate a path (may contain forward slashes for folder separators)
     * @param {string} path - The path to validate
     * @returns {{ valid: boolean, error?: string, sanitized?: string }}
     */
    validatePath(path) {
        if (!path || typeof path !== 'string') {
            return { valid: false, error: 'empty' };
        }
        
        const trimmed = path.trim();
        if (!trimmed) {
            return { valid: false, error: 'empty' };
        }
        
        // Split by forward slash and validate each segment
        const segments = trimmed.split('/').filter(s => s.length > 0);
        if (segments.length === 0) {
            return { valid: false, error: 'empty' };
        }
        
        for (const segment of segments) {
            const result = this.validateFilename(segment);
            if (!result.valid) {
                return result;
            }
        }
        
        // Rebuild path without empty segments
        return { valid: true, sanitized: segments.join('/') };
    }
};

/** Max leading spaces Shift+Tab removes per line when matching one “tab indent” vs \t inserts. */
const EDITOR_TAB_OUTDENT_MAX_SPACES = 4;

const MEDIA_FORMATS_DISPLAY = 'JPG, PNG, GIF, WebP, MP3, MP4, PDF, MD';

/** GFM task item as (everything up to `[`)(state). Literal spaces around the
 *  brackets, not \s, because that is what marked requires; the leading chain covers
 *  containers opened on the same line, e.g. `- > - [ ] x`, which marked does render.
 *  Missing a task marked renders is the one unsafe direction: see _scanTaskLines. */
const TASK_ITEM_RE = /^(\s*(?:(?:[-*+]|\d{1,9}[.)]) +|>\s*)*(?:[-*+]|\d{1,9}[.)]) +\[)([ xX])(?=\] )/;

function editorIndentRemoveLen(lineSegment) {
    if (!lineSegment || lineSegment.length === 0) return 0;
    if (lineSegment.charCodeAt(0) === 9 /* \t */) return 1;
    let i = 0;
    const max = Math.min(EDITOR_TAB_OUTDENT_MAX_SPACES, lineSegment.length);
    while (i < max && lineSegment[i] === ' ') i++;
    return i;
}

function editorOutdentChunk(chunk) {
    if (chunk.length === 0) return { newChunk: chunk, changed: false };
    const lines = chunk.split('\n');
    const newLines = lines.map((line) => {
        const n = editorIndentRemoveLen(line);
        return n > 0 ? line.slice(n) : line;
    });
    const newChunk = newLines.join('\n');
    return { newChunk, changed: newChunk !== chunk };
}

function editorRemovedBeforeInChunk(chunk, rel) {
    const target = Math.min(Math.max(rel, 0), chunk.length);
    let off = 0;
    let removed = 0;
    while (off < chunk.length && off < target) {
        const nl = chunk.indexOf('\n', off);
        const lineEnd = nl === -1 ? chunk.length : nl;
        const lineSlice = chunk.slice(off, lineEnd);
        const n = editorIndentRemoveLen(lineSlice);
        if (target >= lineEnd) {
            removed += n;
            if (nl === -1) break;
            off = lineEnd + 1;
        } else {
            const col = target - off;
            removed += Math.min(col, n);
            break;
        }
    }
    return removed;
}

function editorMapCaretAfterOutdent(chunk, newChunk, rel) {
    const r = Math.max(0, rel);
    if (r >= chunk.length) return newChunk.length;
    return r - editorRemovedBeforeInChunk(chunk, r);
}

/**
 * Shift+Tab outdent while “tab inserts tab” is enabled: remove one leading \t or up to 4 spaces per affected line.
 * @returns {{ changed: boolean, text: string, selStart: number, selEnd: number }}
 */
function applyEditorOutdent(text, selStart, selEnd) {
    const a = Math.min(selStart, selEnd);
    const b = Math.max(selStart, selEnd);
    const blockStart = text.lastIndexOf('\n', Math.max(0, a - 1)) + 1;
    const ref = b > a ? b - 1 : a;
    let blockEnd = text.indexOf('\n', ref);
    if (blockEnd === -1) blockEnd = text.length;

    const chunk = text.slice(blockStart, blockEnd);
    const { newChunk, changed } = editorOutdentChunk(chunk);
    if (!changed) {
        return { changed: false, text, selStart, selEnd };
    }

    const newText = text.slice(0, blockStart) + newChunk + text.slice(blockEnd);
    const anchorRel = a - blockStart;
    const focusRel = b - blockStart;
    const newA = blockStart + editorMapCaretAfterOutdent(chunk, newChunk, anchorRel);
    const newB = blockStart + editorMapCaretAfterOutdent(chunk, newChunk, focusRel);

    return {
        changed: true,
        text: newText,
        selStart: Math.min(newA, newB),
        selEnd: Math.max(newA, newB),
    };
}

function noteApp() {
    return {
        // App state
        appName: 'StoryIDE',
        appVersion: '0.0.0',
        authEnabled: false,
        demoMode: false,
        alreadyDonated: false,
        autosaveDelayMs: CONFIG.AUTOSAVE_DELAY,  // hydrated from /api/config in loadConfig()
        defaultTheme: CONFIG.DEFAULT_THEME,      // hydrated from /api/config in loadConfig()
        uploadMaxNoteMb: CONFIG.UPLOAD_MAX_NOTE_MB, // hydrated from /api/config in loadConfig()
        backendConfig: null,
        backendConfigError: '',
        backendPlugins: [],
        backendPluginsError: '',
        settingsBackendState: 'loading',
        settingsBackendError: '',
        settingsGlobalConfigLoading: false,
        settingsGlobalConfigError: '',
        settingsGlobalConfigRequestSeq: 0,
        appInitializing: true,
        _appReadyPromise: null,
        _appReadyResolve: null,
        // Optional public origin for share links; empty keeps window.location.origin.
        sharePublicOrigin: '',
        notes: [],

        // True while /api/notes is in flight. Drives the "Loading your vault…"
        // placeholder + the delayed overlay (notesLoadingShowOverlay).
        notesLoading: true,
        notesLoadingShowOverlay: false,
        _notesLoadingOverlayTimer: null,

        currentNote: '',
        currentNoteName: '',
        noteContent: '',
        viewMode: 'split', // 'edit', 'split', 'preview'
        searchQuery: '',
        
        // Graph state (separate overlay, doesn't affect viewMode)
        showGraph: false,
        graphInstance: null,
        graphLoaded: false,
        graphData: null,
        graphView: 'documents',
        graphQuery: '',
        graphTagFilter: '',
        graphRoot: '',
        graphFocusMode: 'network',
        graphSelectedNodeId: '',
        graphNodeBacklinks: [],
        graphNodeReferencesLoading: false,
        graphNodeReferencesError: '',
        graphError: '',
        searchResults: [],
        currentSearchHighlight: '', // Track current highlighted search term
        currentMatchIndex: 0, // Current match being viewed
        totalMatches: 0, // Total number of matches in the note
        isSaving: false,
        lastSaved: false,
        linkCopied: false,
        zenMode: false,
        // Hides only the .sidebar-panel content (files / search / tags / outline / etc.) while
        // keeping the icon rail visible — a lighter "focus mode" than zenMode. Persisted via
        // LOCAL_SETTINGS so it survives reload; hydrated by loadLocalSettings() at app init,
        // which is why the initial value here matches the LOCAL_SETTINGS default.
        sidebarPanelCollapsed: false,
        previousViewMode: 'split',
        favorites: [],
        favoritesSet: new Set(), // For O(1) lookups
        favoritesExpanded: true,
        saveTimeout: null,
        // Rule Markdown is saved continuously, but its structured Story import
        // waits for an explicit save or editor blur. This prevents IME/copy
        // drafts such as “gu → 顾yuan → 顾源” becoming separate entities.
        storyRuleSyncPending: false,
        storyRuleCompositionActive: false,
        storyRuleSyncPromise: null,
        
        // Note lookup maps for O(1) wikilink resolution (built on loadNotes)
        _noteLookup: {
            byPath: new Map(),           // path -> true
            byPathLower: new Map(),      // path.toLowerCase() -> true
            byName: new Map(),           // name (without .md) -> true  
            byNameLower: new Map(),      // name.toLowerCase() -> true
            byEndPath: new Map(),        // '/filename' and '/filename.md' -> true
        },
        
        // Media lookup map for O(1) media wikilink resolution (built on loadNotes)
        // Maps media filename (case-insensitive) -> full path
        _mediaLookup: new Map(),
        
        // Preview rendering debounce
        _previewDebounceTimeout: null,
        _lastRenderedContent: '',
        _lastRenderedNote: '',
        _cachedRenderedHTML: '',
        _mathDebounceTimeout: null,
        _mermaidDebounceTimeout: null,
        
        // Theme state
        currentTheme: 'light',
        availableThemes: [],
        
        // Locale/i18n state
        currentLocale: localStorage.getItem('locale') || ((navigator.language || '').toLowerCase().startsWith('zh') ? 'zh-CN' : 'en-US'),
        availableLocales: [],
        // Translations loaded from backend (preloaded before Alpine init via window.__preloadedTranslations)
        translations: window.__preloadedTranslations || {},
        fallbackTranslations: window.__fallbackTranslations || {},
        
        // Syntax highlighting
        syntaxHighlightEnabled: false,
        // Entity mentions are a separate display-only decoration layer. It is
        // intentionally enabled by default and does not change the Markdown
        // source or create StoryLinks.
        storyEntityHighlightEnabled: true,
        storyEntityHighlightKind: 'all',
        syntaxHighlightTimeout: null,
        
        // Readable line length (preview max-width)
        readableLineLength: true,
        
        // Hide underscore-prefixed folders (_attachments, _templates) from sidebar
        // Read synchronously to prevent flash on initial render
        hideUnderscoreFolders: localStorage.getItem('hideUnderscoreFolders') === 'true',

        // Tab key inserts tab character instead of changing focus
        tabInsertsTab: localStorage.getItem('tabInsertsTab') === 'true',

        // Note sorting mode (a-z, z-a, newest, oldest, largest, smallest)
        sortMode: localStorage.getItem('sortMode') || 'a-z',

        // Icon rail / panel state
        activePanel: 'files', // document panels plus story-world/entities/relations/threads/rag/graph
        
        // Folder state
        folderTree: [],
        allFolders: [],
        expandedFolders: new Set(),
        // A project is shown as the single visible root of the Files panel;
        // note paths remain relative to that root for API compatibility.
        projectRoot: null,
        projectRootExpanded: true,
        dragOverFolder: null,  // Track which folder is being hovered during drag
        
        // Tags state
        allTags: {},
        selectedTags: [],
        tagsExpanded: false,
        tagReloadTimeout: null, // For debouncing tag reloads
        noteTagDraft: '',
        noteTagBusy: false,

        // Search state
        searchDebounceTimeout: null,
        isSearching: false,
        
        // Outline (TOC) state
        outline: [], // [{level: 1, text: 'Heading', slug: 'heading'}, ...]

        // Backlinks state
        backlinks: [], // [{path: 'note.md', name: 'Note', references: [{line_number: 5, context: '...', type: 'wikilink'}]}]

        // Scroll sync state
        isScrolling: false,
        
        // Unified drag state for notes, folders, and media
        draggedItem: null,  // { path: string, type: 'note' | 'folder' | 'image' | 'audio' | 'video' | 'document' }
        dropTarget: null,   // 'editor' | 'folder' | null
        externalDragActive: false,  // true while OS files (not sidebar items) are being dragged over the editor
        
        // Undo/Redo history
        undoHistory: [],
        redoHistory: [],
        maxHistorySize: CONFIG.MAX_UNDO_HISTORY,
        isUndoRedo: false,
        hasPendingHistoryChanges: false,

        // Per-note editor scroll position, keyed by note path. Captured when leaving a note in
        // loadNote() and restored when returning to the same note in the same session. Stays
        // in memory only — cleared on page reload, intentionally (matches typical editor UX).
        noteScrollPositions: {},
        
        // Stats plugin state
        statsPluginEnabled: false,
        noteStats: null,
        statsExpanded: false,
        
        // Note metadata (frontmatter) state
        noteMetadata: null,
        metadataExpanded: false,
        _lastFrontmatter: null, // Cache to avoid re-parsing unchanged frontmatter
        
        // Sidebar resize state
        sidebarWidth: CONFIG.DEFAULT_SIDEBAR_WIDTH,
        isResizing: false,
        
        // Mobile sidebar state
        mobileSidebarOpen: false,

        // StoryIDE context rail state.  This stays additive to the document
        // shell so the existing editor remains the center of the workspace.
        storyContextOpen: false,
        // Agent v2 state. The conversation is a normal author-facing surface;
        // the model can request registered tools, but the browser never routes
        // tool names or function arguments directly.
        agentOpen: false,
        agentSession: null,
        agentSessions: [],
        agentSessionChoice: '',
        // Agent memory belongs to the selected project and is intentionally
        // kept outside the session object.  A new conversation must not
        // clear the shared working/fact memory for the project Agent.
        agentMemory: { project_id: '', agent: null, short_term: null, memories: [], candidates: [] },
        agentMemoryBusy: false,
        agentTimeline: { session: null, turns: [], events: [], last_sequence: 0 },
        agentDraft: '',
        agentBusy: false,
        agentClock: Date.now(),
        _agentClockTimer: null,
        agentError: '',
        agentExpandedActivities: {},
        agentCollapsedTurns: {},
        agentMessagesPinnedToLatest: true,
        agentOperations: {},
        agentStreamAbort: null,
        agentStreamTurnId: '',
        agentStreamSessionId: '',
        agentStreamProjectId: '',
        agentStreamStatus: 'idle',
        agentStreamRetryCount: 0,
        _agentStreamGeneration: 0,
        agentSessionBusy: false,
        agentSessionSwitchBusy: false,
        agentAuthorizationMode: 'ask',
        agentPendingAnswer: '',
        agentPendingAnswers: {},
        agentInteractionOutcomes: {},
        _agentOptimisticTurns: [],
        _agentStreamPromise: null,
        _agentSessionPromise: null,
        _agentSessionAbort: null,
        _agentProjectGeneration: 0,
        _agentRequestSeq: 0,
        // Chapter-scoped context belongs to the editor surface. Keep it
        // separate from the global fallback rail so opening the story map
        // cannot accidentally reopen an editor drawer on return.
        storyEditorContextOpen: false,
        storyTaskDockOpen: false,
        storyTaskDockMode: 'summary',
        storyBottomDetailMode: 'tasks',
        storyWorkspaceOpen: false,
        _storyWorkspaceOpenAfterInit: false,
        // Story capabilities are separate left-sidebar panels. The right
        // context rail and the central Story workspace remain secondary
        // surfaces that panels can open when a larger view is useful.
        storySidebarPanel: '',
        pendingStorySidebarPanel: '',
        storySidebarBusy: false,
        storySidebarError: '',
        storyLoading: false,
        storyError: '',
        // A story project is deliberately empty until the author creates or
        // selects one. The legacy `default` id remains an API compatibility
        // value, not a visible first-run project.
        storyProjectId: '',
        storyProject: { id: '', name: '', description: '' },
        storyProjectDraft: { name: '', description: '' },
        storyProjects: [],
        storyUnclaimedProjects: [],
        storyDefaultProjectId: 'default',
        storyProjectDeleteBusy: false,
        storyDeleteBusyId: '',
        storyNewProjectDraft: { project_id: '', name: '', description: '' },
        storyProjectClaimId: '',
        // New chapters are Markdown files in the active file-tree context;
        // the visible project root is the fallback when no folder is active.
        storyWorkspaceView: 'overview',
        storyPendingCreateAction: '',
        pendingProjectAction: '',
        projectWorkspaceLoading: false,
        projectWorkspaceError: '',
        _projectWorkspaceRequestSeq: 0,
        storyToolView: 'jobs',
        storyModelSettings: { scope: 'global', provider: 'offline', base_url: '', model: '', timeout_seconds: 30, reasoning_effort: 'none', effective_reasoning_effort: 'none', reasoning_effort_options: [{ value: 'none' }], has_api_key: false, status: 'offline', provider_credentials: {} },
        storyModelDraft: { provider: 'offline', base_url: '', model: '', api_key: '', clear_api_key: false, timeout_seconds: 30, reasoning_effort: 'none', context_window_override: '', _provider: 'offline', _model: '' },
        storyAgenticRagSettings: { scope: 'global', role: 'agentic_rag', enabled: false, provider: 'offline', base_url: '', model: '', timeout_seconds: 15, context_window: null, max_output_tokens: null, context_window_source: '', has_api_key: false, provider_credentials: {}, status: 'offline', max_rounds: 2 },
        storyAgenticRagDraft: { enabled: false, provider: 'offline', base_url: '', model: '', api_key: '', clear_api_key: false, timeout_seconds: 15, context_window: '', max_output_tokens: '', context_window_source: '', context_window_override: '', _provider: 'offline', _model: '' },
        storyAgenticRagModels: {},
        storyAgenticRagMetadata: {},
        storyAgenticRagModelsBusy: false,
        storyAgenticRagModelsStatus: '',
        storyAgenticRagModelsRequestSeq: 0,
        storyAgenticRagBusy: false,
        storyEmbeddingSettings: { scope: 'global', provider: 'builtin-local', base_url: '', model: 'storyide-local-hash-384', timeout_seconds: 30, has_api_key: false, status: 'ready', runtime: 'builtin', dimensions: 384 },
        storyEmbeddingDraft: { provider: 'builtin-local', base_url: '', model: 'storyide-local-hash-384', api_key: '', clear_api_key: false, timeout_seconds: 30 },
        storyRerankerSettings: { scope: 'global', provider: 'builtin-local', base_url: '', model: 'storyide-local-reranker-v1', timeout_seconds: 30, has_api_key: false, status: 'ready', runtime: 'builtin' },
        storyRerankerDraft: { provider: 'builtin-local', base_url: '', model: 'storyide-local-reranker-v1', api_key: '', clear_api_key: false, timeout_seconds: 30 },
        storyModelTestDraft: { task: 'direction', prompt: '', output_mode: 'json', fake_response: '{"status":"preview"}' },
        storyModelTestResult: null,
        storyModelBusy: false,
        storyModelAvailableModels: {},
        storyModelMetadata: {},
        storyModelModelsBusy: false,
        storyModelModelsStatus: '',
        storyModelModelsRequestSeq: 0,
        storyEmbeddingBusy: false,
        storyRerankerBusy: false,
        storyRagSettings: {
            scope: 'global',
            enabled: true,
            max_results: 20,
            include_story_data: true,
            retrieval_mode: 'hybrid',
            index_scope: 'project_notes',
            cjk_support: true,
            weights: { lexical: 0.45, dense: 0.35, graph: 0.2 }
        },
        storyRagDraft: { enabled: true, max_results: 20, include_story_data: true, retrieval_mode: 'hybrid', lexical_weight: 0.45, dense_weight: 0.35, graph_weight: 0.2 },
        storyRagQuery: '',
        storyRagResults: [],
        storyRagStatus: '',
        storyRagBusy: false,
        storyJobs: [],
        storyJobsFilter: '',
        storySelectedJobId: '',
        storySelectedJob: null,
        storyJobEvents: [],
        storyJobDraft: { task: 'story.direction', prompt: '', output_mode: 'json', idempotency_key: '' },
        storyJobBusyId: '',
        storyAudits: [],
        storyActiveAudit: null,
        storyAuditDraft: { chapter_id: '', chapter_revision_id: '', run_rules: true },
        storyWaiverDraft: { finding_id: '', reason: '', scope: 'chapter' },
        storyReviewCommitDraft: { message: '', idempotency_key: '', selected_proposal_ids: [] },
        storyReviewCommitResult: null,
        storyReviewBusy: false,
        storyBackupDraft: { path: '' },
        storyBackupResult: null,
        storyRestoreDraft: { path: '', target_name: '' },
        storyRestoreResult: null,
        storyBackupBusy: false,
        storyFacts: [],
        storyThreads: [],
        storyRuleDocuments: { project_id: '', format_version: 1, documents: {}, summary: {} },
        storyRuleLoading: false,
        storyGraph: { nodes: [], edges: [] },
        storyUnifiedGraph: { project_id: '', view: 'unified', nodes: [], edges: [] },
        storyUnifiedGraphLoading: false,
        storyUnifiedGraphError: '',
        storyContextDraft: {
            scene: 'chapter_generation',
            chapter_id: '',
            query: '',
            tag_filters: '',
            source_ids: '',
            max_chars: 12000,
            scope: 'pov'
        },
        storyContextBundle: null,
        storyContextBusy: false,
        storySearchQuery: '',
        storySearchResults: [],
        storyDataDraft: { subject_entity_id: '', predicate: '', object_entity_id: '', object_value: '', notes: '' },
        storyThreadDraft: { title: '', summary: '', status: 'open' },
        storyDataBusy: false,
        storyChapters: [],
        storyCurrentChapterId: '',
        storyChapterDraft: { note_path: '', title: '', status: 'planned' },
        storyWorkflow: {
            kind: 'direction',
            instruction: '',
            busy: false,
            error: '',
            deliveryPreview: null,
            deliveries: [],
            deliveryFormat: 'markdown',
            deliveryTitle: ''
        },
        _storyChapterSyncPromise: null,
        storySemanticAnalysis: null,
        storySemanticLoading: false,
        storySemanticError: '',
        storySemanticRefreshTimeout: null,
        storyFocusedEntityId: '',
        storyRefactorDraft: { entity_id: '', replacement: '' },
        storyRefactorPreview: null,
        storyRefactorBusy: false,
        storySemanticFoundReferences: [],
        storySemanticReferenceLoading: false,
        storyEntities: [],
        storyEntityQuery: '',
        storyShowHiddenEntities: false,
        storyRelationships: [],
        storyRelationTypes: [],
        storyProposals: [],
        storyDiagnostics: [],
        storyCommits: [],
        storyHistoryOpen: false,
        storyCommitDiff: null,
        storyCommitMessage: '',
        storySelectedEntityId: '',
        storyEntityEditorDraft: { kind: 'character', name: '', aliases: '', summary: '', status: 'active', expected_updated_at: '' },
        storyEntityDraft: { kind: 'character', name: '', summary: '' },
        storyRelationshipDraft: {
            source_entity_id: '',
            target_entity_id: '',
            relation_type: '',
            status: 'active',
            valid_from: '',
            valid_to: '',
            visibility: 'public',
            source: 'author',
            confidence: 'confirmed',
            revision_id: 'initial',
            evidence_source: '',
            evidence_locator: '',
            evidence_revision_id: '',
            evidence_text: ''
        },
        storyRelationshipEditingId: '',
        
        // Split view resize state
        editorWidth: 50, // percentage
        isResizingSplit: false,
        
        // Dropdown state
        showNewDropdown: false,
        dropdownTargetFolder: null, // Folder context for "New" dropdown ('' = root, null = not set)
        dropdownPosition: { top: 0, left: 0 }, // Position for contextual dropdown
        
        // Template state
        showTemplateModal: false,
        availableTemplates: [],
        selectedTemplate: '',
        newTemplateNoteName: '',
        newButtonAction: 'chooser',
        autoFillNoteTitle: false,
        smartScrollSync: false,
        lastUsedTemplate: '',
        
        // New note / folder name modal (replaces window.prompt)
        showCreateNameModal: false,
        createNameModalKind: 'note',
        createNameModalTargetFolder: '',
        createNameModalInput: '',
        
        // Rename folder modal (replaces window.prompt)
        showRenameFolderModal: false,
        renameFolderPath: '',
        renameFolderOldName: '',
        renameFolderInput: '',
        
        // Generic confirm dialog (replaces window.confirm)
        showConfirmModal: false,
        confirmModalTitle: '',
        confirmModalMessage: '',
        confirmModalDanger: true,
        confirmModalConfirmLabel: '',
        confirmModalCancelLabel: '',
        _confirmModalResolve: null,
        
        // Share state
        showShareModal: false,
        shareInfo: null,
        shareLoading: false,
        showShareQR: false,
        shareLinkCopied: false,
        shareUseRandomLink: true,   // Off hands the link name to the user
        shareSlug: '',              // Just the last URL segment, without /share/
        shareSlugState: '',         // '' while unknown, 'ok', or a rejection reason code
        _shareSlugCheckTid: null,
        _shareResetTid: null,
        _sharedNotePaths: new Set(),  // O(1) lookup for shared note indicators
        _sharedNotePathsList: [], // sorted paths, mirrors Set for reactive sidebar panel
        
        // Quick Switcher state (Ctrl+Alt+P)
        showQuickSwitcher: false,
        quickSwitcherQuery: '',
        quickSwitcherIndex: 0,
        quickSwitcherResults: [],
        
        // Non-blocking notifications (replaces window.alert)
        toasts: [],
        _toastIdSeq: 0,
        
        // Homepage state
        selectedHomepageFolder: '',
        _homepageCache: {
            folderPath: null,
            notes: null,
            folders: null,
            breadcrumb: null
        },
        
        // Homepage constants
        HOMEPAGE_MAX_NOTES: 50,
        
        // Computed-like helpers for homepage (cached for performance)
        homepageNotes() {
            // Return cached result if folder hasn't changed
            if (this._homepageCache.folderPath === this.selectedHomepageFolder && this._homepageCache.notes) {
                return this._homepageCache.notes;
            }
            
            if (!this.folderTree || typeof this.folderTree !== 'object') {
                return [];
            }
            
            const folderNode = this.getFolderNode(this.selectedHomepageFolder || '');
            const result = (folderNode && Array.isArray(folderNode.notes)) ? folderNode.notes : [];
            
            // Cache the result
            this._homepageCache.notes = result;
            this._homepageCache.folderPath = this.selectedHomepageFolder;
            
            return result;
        },
        
        homepageFolders() {
            // Return cached result if folder hasn't changed
            if (this._homepageCache.folderPath === this.selectedHomepageFolder && this._homepageCache.folders) {
                return this._homepageCache.folders;
            }
            
            if (!this.folderTree || typeof this.folderTree !== 'object') {
                return [];
            }
            
            // Get child folders
            let childFolders = [];
            if (!this.selectedHomepageFolder) {
                // Root level: all top-level folders
                childFolders = Object.entries(this.folderTree)
                    .filter(([key]) => key !== '__root__')
                    .map(([, folder]) => folder);
            } else {
                // Inside a folder: get its children
                const parentFolder = this.getFolderNode(this.selectedHomepageFolder);
                if (parentFolder && parentFolder.children) {
                    childFolders = Object.values(parentFolder.children);
                }
            }
            
            // Map to simplified structure (note count already cached in folder node)
            const result = childFolders
                .map(folder => ({
                    name: folder.name,
                    path: folder.path,
                    noteCount: folder.noteCount || 0  // Use pre-calculated count
                }))
                .sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
            
            // Cache the result
            this._homepageCache.folders = result;
            this._homepageCache.folderPath = this.selectedHomepageFolder;
            
            return result;
        },
        
        homepageBreadcrumb() {
            // Return cached result if folder hasn't changed
            if (this._homepageCache.folderPath === this.selectedHomepageFolder && this._homepageCache.breadcrumb) {
                return this._homepageCache.breadcrumb;
            }
            
            const breadcrumb = [{ name: this.t('homepage.title'), path: '' }];
            
            if (this.selectedHomepageFolder) {
                const parts = this.selectedHomepageFolder.split('/').filter(Boolean);
                let currentPath = '';
                
                parts.forEach(part => {
                    currentPath = currentPath ? `${currentPath}/${part}` : part;
                    breadcrumb.push({ name: part, path: currentPath });
                });
            }
            
            // Cache the result
            this._homepageCache.breadcrumb = breadcrumb;
            this._homepageCache.folderPath = this.selectedHomepageFolder;
            
            return breadcrumb;
        },
        
        // Helper: Format file size nicely
        formatSize(bytes) {
            if (!bytes) return '0 B';
            const k = 1024;
            const sizes = ['B', 'KB', 'MB', 'GB'];
            const i = Math.floor(Math.log(bytes) / Math.log(k));
            return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
        },
        
        // Helper: Format date using current locale
        formatDate(dateStr) {
            if (!dateStr) return '';
            const date = new Date(dateStr);
            if (isNaN(date.getTime())) return '';
            return date.toLocaleDateString(this.currentLocale, { 
                year: 'numeric', 
                month: 'short', 
                day: 'numeric' 
            });
        },
        
        getFolderNode(folderPath = '') {
            if (!this.folderTree || typeof this.folderTree !== 'object') {
                return null;
            }
            
            if (!folderPath) {
                return this.folderTree['__root__'] || { name: '', path: '', children: {}, notes: [], noteCount: 0 };
            }
            
            const parts = folderPath.split('/').filter(Boolean);
            let currentLevel = this.folderTree;
            let node = null;
            
            for (const part of parts) {
                if (!currentLevel[part]) {
                    return null;
                }
                node = currentLevel[part];
                currentLevel = node.children || {};
            }
            
            return node;
        },
        
        // Check if app is empty (no notes and no folders)
        get isAppEmpty() {
            const notesArray = Array.isArray(this.notes) ? this.notes : [];
            const foldersArray = Array.isArray(this.allFolders) ? this.allFolders : [];
            return notesArray.length === 0 && foldersArray.length === 0;
        }, 
        
        // Mermaid state cache
        lastMermaidTheme: null,
        
        // Media viewer state
        currentMedia: '',  // Path to current media file (kept as 'currentMedia' for compatibility)
        currentMediaType: 'image',  // 'image', 'audio', 'video', 'document', 'drawing'
        
        // Drawing canvas (drawing-*.png only) — ops are session-only until Save flattens to PNG.
        // Coordinates in drawingOps[] are stored in DOCUMENT space (drawingDocW × drawingDocH),
        // not display CSS pixels, so resizing the editor pane never moves strokes and exported
        // PNGs are byte-deterministic regardless of screen size or device pixel ratio.
        drawingTool: 'freehand',
        drawingColor: '#1a1a1a',
        drawingLineWidth: 4,
        drawingOps: [],
        /**
         * Intrinsic drawing dimensions (document px). Overwritten per-drawing by
         * createNewDrawing() or initDrawingViewer(); edit CONFIG to change the default.
         */
        drawingDocW: CONFIG.DRAWING_DEFAULT_DOC_W,
        drawingDocH: CONFIG.DRAWING_DEFAULT_DOC_H,
        drawingRedoStack: [],
        drawingDraft: null,
        drawingIsPointerDown: false,
        // Text tool — pending input state. The HTML overlay <input> binds to drawingTextValue
        // while drawingTextActive is true; on commit a 'text' op is pushed to drawingOps.
        drawingTextActive: false,
        drawingTextDocX: 0,         // commit position in DOC space
        drawingTextDocY: 0,
        drawingTextCssX: 0,         // overlay <input> position in CSS pixels (canvas-relative)
        drawingTextCssY: 0,
        drawingTextValue: '',
        drawingTextDocFontSize: 24, // font size in DOC pixels (auto-scales to display)
        /** True after the PNG from disk has been decoded into _drawingBaseImage; false after Clear. */
        drawingHasRasterFromFile: false,
        /** Prevents overlapping drawingSave() runs (Ctrl+S + autosave + fast retries). */
        _drawingSaveInFlight: false,
        /** If true, run drawingSave again after the current one finishes (coalesce). */
        _drawingSaveQueued: false,
        _drawingAutosaveTimeout: null,
        
        // DOM element cache (to avoid repeated querySelector calls)
        _domCache: {
            editor: null,
            previewContainer: null,
            previewContent: null
        },
        _storyGetInFlight: {},
        
        // Initialize app
        async init() {
            // Prevent double initialization (Alpine.js may call x-init twice in some cases)
            if (window.__noteapp_initialized) return;
            window.__noteapp_initialized = true;
            this._agentClockTimer = window.setInterval(() => {
                if (this.agentOpen && this.agentHasActiveTurn()) {
                    this.agentClock = Date.now();
                }
            }, 1000);
            
            // Store global reference for native event handlers in x-html content
            window.$root = this;
            document.documentElement.lang = this.currentLocale.split('-')[0];
            window.addEventListener('storyide:language-ready', () => {
                if (this.storyCurrentChapterId) this.refreshStorySemantics();
            }, { once: true });
            
            // Keyboard ownership for context drawers and drag operations.
            document.addEventListener('keydown', (e) => {
                if (e.key === 'Escape' && this.storyEditorContextOpen) {
                    this.closeStoryEditorContext();
                    return;
                }
                if (e.key === 'Escape' && this.storyContextOpen) {
                    this.closeStoryContext();
                    return;
                }
                if (e.key === 'Escape' && this.draggedItem) {
                    this.cancelDrag();
                }
            });
            
            await this.loadConfig();
            this.loadLocalSettings();
            await this.loadStoryProjects();
            if (this.storyProjectReady()) {
                await this.loadStoryState();
                await this.refreshProjectWorkspace({ preserveUrl: true });
            } else {
                this.clearProjectDocumentState();
            }
            await this.loadThemes();
            await this.initTheme();
            await this.loadAvailableLocales();
            // Note: Translations are preloaded synchronously before Alpine init (see index.html)
            // loadLocale() is only called when user changes language from settings
            await this.checkStatsPlugin();
            // Parse URL and load specific note if provided
            this.loadItemFromURL();
            
            // Set initial homepage state ONLY if we're actually on the homepage
            if (window.location.pathname === '/') {
                window.history.replaceState({ homepageFolder: '' }, '', '/');
                document.title = this.appName;
            }
            
            // Listen for browser back/forward navigation
            window.addEventListener('popstate', (e) => {
                if (e.state && e.state.notePath) {
                    // Navigating to a note
                    const searchQuery = e.state.searchQuery || '';
                    this.loadNote(e.state.notePath, false, searchQuery); // false = don't update history
                    
                    // Update search box and trigger search if needed
                    if (searchQuery) {
                        this.searchQuery = searchQuery;
                        this.searchNotes();
                    } else {
                        this.searchQuery = '';
                        this.searchResults = [];
                        this.clearSearchHighlights();
                    }
                } else if (e.state && e.state.mediaPath) {
                    // Navigating to a media file
                    this.viewMedia(e.state.mediaPath, null, false);
                } else {
                    // Navigating back to homepage
                    this.currentNote = '';
                    this.noteContent = '';
                    this.currentNoteName = '';
                    this.outline = [];
                    this.backlinks = [];
                    this.shareInfo = null; // Reset share info
                    document.title = this.appName;
                    
                    // Restore homepage folder state if it was saved
                    if (e.state && e.state.homepageFolder !== undefined) {
                        this.selectedHomepageFolder = e.state.homepageFolder || '';
                    } else {
                        // No folder state in history, go to root
                        this.selectedHomepageFolder = '';
                    }
                    
                    // Invalidate cache to force recalculation
                    this._homepageCache = {
                        folderPath: null,
                        notes: null,
                        folders: null,
                        breadcrumb: null
                    };
                    
                    // Clear search
                    this.searchQuery = '';
                    this.searchResults = [];
                    this.clearSearchHighlights();
                }
            });
            
            // Cache DOM references after initial render
            this.$nextTick(() => {
                this.refreshDOMCache();
            });
            
            // Setup mobile view mode handler
            this.setupMobileViewMode();
            
            // Watch view mode changes and auto-save
            this.$watch('viewMode', (newValue) => {
                this.saveViewMode();
                // Re-apply the saved scroll position to whichever pane just became visible.
                // x-show toggles display:none/block; an overflow:auto element resets its
                // scrollTop on that transition, so the previously-hidden pane lands at 0
                // unless we explicitly restore. $nextTick waits for Alpine to flush the
                // x-show change, the rAF then waits for layout so scrollHeight is valid.
                this.$nextTick(() => {
                    requestAnimationFrame(() => {
                        this._restoreNoteScroll();
                    });
                });
            });
            
            // Watch for changes in note content to re-apply search highlights
            this.$watch('noteContent', () => {
                if (this.currentSearchHighlight) {
                    // Re-apply highlights after content changes (with small delay for render)
                    this.$nextTick(() => {
                        setTimeout(() => {
                            // Don't focus editor during content changes (false)
                            this.highlightSearchTerm(this.currentSearchHighlight, false);
                        }, 50);
                    });
                }
            });
            
            // Watch tags panel expanded state and save to localStorage
            this.$watch('tagsExpanded', () => {
                this.saveTagsExpanded();
            });
            
            // Watch favorites expanded state and save to localStorage
            this.$watch('favoritesExpanded', () => {
                this.saveFavoritesExpanded();
            });

            
            // Setup keyboard shortcuts (only once to prevent double triggers)
            if (!window.__noteapp_shortcuts_initialized) {
                window.__noteapp_shortcuts_initialized = true;
                window.addEventListener('keydown', (e) => {
                    // Use e.key (not e.code) for letter keys to support non-QWERTY keyboard layouts
                    
                    // Ctrl/Cmd + S to save (drawing saves PNG; notes save markdown)
                    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                        if (this.currentMedia && this.currentMediaType === 'drawing') {
                            e.preventDefault();
                            this.drawingSave();
                        } else {
                            e.preventDefault();
                            this.saveNote({ syncStoryRules: true });
                        }
                    }
                    
                    // Ctrl/Cmd + Alt + P for Quick Switcher
                    if ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === 'p') {
                        e.preventDefault();
                        this.openQuickSwitcher();
                        return;
                    }
                    
                    // Ctrl/Cmd + Alt/Option + N for new note
                    if ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === 'n') {
                        e.preventDefault();
                        this.createNote();
                    }
                    
                    // Ctrl/Cmd + Alt/Option + F for new folder
                    if ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === 'f') {
                        e.preventDefault();
                        this.createFolder();
                    }
                    
                    // Ctrl/Cmd + Z for undo (drawing vs note editor)
                    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z') {
                        if (this.currentMedia && this.currentMediaType === 'drawing') {
                            e.preventDefault();
                            this.drawingUndo();
                        } else {
                            e.preventDefault();
                            this.undo();
                        }
                    }
                    
                    // Ctrl/Cmd + Y OR Ctrl/Cmd+Shift+Z for redo
                    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
                        if (this.currentMedia && this.currentMediaType === 'drawing') {
                            e.preventDefault();
                            this.drawingRedo();
                        } else {
                            e.preventDefault();
                            this.redo();
                        }
                    }
                    if ((e.ctrlKey || e.metaKey) && e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z') {
                        if (this.currentMedia && this.currentMediaType === 'drawing') {
                            e.preventDefault();
                            this.drawingRedo();
                        } else {
                            e.preventDefault();
                            this.redo();
                        }
                    }
                    
                    // F3 for next search match
                    if (e.code === 'F3' && !e.shiftKey) {
                        e.preventDefault();
                        this.nextMatch();
                    }
                    
                    // Shift + F3 for previous search match
                    if (e.code === 'F3' && e.shiftKey) {
                        e.preventDefault();
                        this.previousMatch();
                    }
                    
                    // Ctrl/Cmd + Alt/Option + Z to toggle Zen mode.
                    // Global (fires regardless of focus) so users can enter/exit Zen without
                    // first clicking into the editor. Requires an open note; noop otherwise.
                    if ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === 'z') {
                        if (this.currentNote) {
                            e.preventDefault();
                            this.toggleZenMode();
                        }
                    }
                    
                    // View-mode shortcuts (global — fire regardless of focus):
                    //   Ctrl/Cmd + Alt/Option + 1  → Edit
                    //   Ctrl/Cmd + Alt/Option + 2  → Split  (falls back to Edit on mobile)
                    //   Ctrl/Cmd + Alt/Option + 3  → Preview
                    //   Ctrl/Cmd + Alt/Option + V  → Cycle Edit → Split → Preview → Edit
                    // Skipped when no note is open, in Zen mode (edit-only), or while the graph
                    // overlay is showing. Uses e.code for digits so the physical top-row keys
                    // fire on AZERTY/QWERTZ layouts (where 1/2/3 need Shift) and to bypass
                    // Mac's Option+digit dead-key composer (Option+1 = ¡, etc.).
                    if ((e.ctrlKey || e.metaKey) && e.altKey && !e.shiftKey
                        && this.currentNote && !this.zenMode && !this.showGraph) {
                        const isMobile = window.innerWidth <= 768;
                        let targetMode = null;
                        if (e.code === 'Digit1') {
                            targetMode = 'edit';
                        } else if (e.code === 'Digit2') {
                            targetMode = isMobile ? 'edit' : 'split';
                        } else if (e.code === 'Digit3') {
                            targetMode = 'preview';
                        } else if (e.key.toLowerCase() === 'v') {
                            if (isMobile) {
                                targetMode = this.viewMode === 'edit' ? 'preview' : 'edit';
                            } else {
                                const order = ['edit', 'split', 'preview'];
                                const currentIdx = order.indexOf(this.viewMode);
                                targetMode = order[(currentIdx + 1) % order.length];
                            }
                        }
                        if (targetMode !== null) {
                            e.preventDefault();
                            this.viewMode = targetMode;
                        }
                    }
                    
                    // Only apply markdown shortcuts when editor is focused and a note is open
                    const isEditorFocused = document.activeElement?.id === 'note-editor';
                    if (isEditorFocused && this.currentNote) {
                        // Ctrl/Cmd + B for bold
                        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
                            e.preventDefault();
                            this.wrapSelection('**', '**', 'bold text');
                        }
                        
                        // Ctrl/Cmd + I for italic
                        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'i') {
                            e.preventDefault();
                            this.wrapSelection('*', '*', 'italic text');
                        }
                        
                        // Ctrl/Cmd + K for link
                        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
                            e.preventDefault();
                            this.insertLink();
                        }
                        
                        // Ctrl/Cmd + Alt/Option + T for table
                        if ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === 't') {
                            e.preventDefault();
                            this.insertTable();
                        }
                    }
                    
                    // Escape to exit Zen mode (works anywhere)
                    if (e.key === 'Escape' && this.zenMode) {
                        e.preventDefault();
                        this.toggleZenMode();
                    }
                });
            }
            
            // Note: setupScrollSync() is called when a note is loaded (see loadNote())
            
            // Listen for system theme changes
            if (window.matchMedia) {
                window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (e) => {
                    if (this.currentTheme === 'system') {
                        this.applyTheme('system');
                    }
                });
            }
            
            // Listen for fullscreen changes (to sync zen mode state)
            document.addEventListener('fullscreenchange', () => {
                if (!document.fullscreenElement && this.zenMode) {
                    // User exited fullscreen manually, exit zen mode too
                    this.zenMode = false;
                    this.viewMode = this.previousViewMode;
                }
            });
            
            // Toasts from ErrorHandler and code paths without Alpine `this`
            if (!window.__noteapp_toast_listener) {
                window.__noteapp_toast_listener = true;
                window.addEventListener('storyide:toast', (e) => {
                    const d = e.detail || {};
                    if (typeof d.message !== 'string' || !d.message) return;
                    if (d.source === 'noteapp') return;
                    if (window.__storyideReactGlobalInteractionsReady === true) return;
                    this.toast(d.message, {
                        type: d.type || 'error',
                        durationMs: d.durationMs
                    });
                });
            }
            this.appInitializing = false;
            if (this._appReadyResolve) {
                const resolve = this._appReadyResolve;
                this._appReadyResolve = null;
                resolve();
            }
            window.dispatchEvent(new Event('storyide:app-ready'));
            if (this.pendingStorySidebarPanel && this.storyProjectReady()) {
                this.resumePendingStorySidebarPanel().catch(() => {});
            }
            if (this._storyWorkspaceOpenAfterInit) {
                this._storyWorkspaceOpenAfterInit = false;
                if (this.storyProjectReady()) {
                    this.storyWorkspaceView = 'overview';
                    this.openStoryWorkspace();
                } else {
                    this.openStoryProjectCreator();
                }
            }
        },
        
        // Load app configuration
        async loadConfig() {
            this.settingsBackendState = 'loading';
            this.settingsBackendError = '';
            try {
                const response = await fetch('/api/config');
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                const config = await response.json();
                this.backendConfig = config;
                this.backendConfigError = '';
                this.appName = config.name;
                this.appVersion = config.version || '0.0.0';
                this.authEnabled = config.authentication?.enabled || false;
                this.demoMode = config.demoMode || false;
                this.alreadyDonated = config.alreadyDonated || false;
                // Server already clamps autosaveDelayMs to a sane range; we just sanity-check the type.
                if (Number.isFinite(config.autosaveDelayMs) && config.autosaveDelayMs > 0) {
                    this.autosaveDelayMs = config.autosaveDelayMs;
                }
                if (typeof config.defaultTheme === 'string' && config.defaultTheme) {
                    this.defaultTheme = config.defaultTheme;
                }
                if (Number.isFinite(config.uploadMaxNoteMb) && config.uploadMaxNoteMb > 0) {
                    this.uploadMaxNoteMb = config.uploadMaxNoteMb;
                }
                if (typeof config.sharePublicOrigin === 'string' && config.sharePublicOrigin) {
                    this.sharePublicOrigin = config.sharePublicOrigin;
                }
                this.storyDefaultProjectId = config.story?.projectId || 'default';
                this.settingsBackendState = 'ready';
                return true;
            } catch (error) {
                this.backendConfig = null;
                this.backendConfigError = error.message || 'config unavailable';
                this.settingsBackendState = 'error';
                this.settingsBackendError = this.backendConfigError;
                console.error('Failed to load config:', error);
                return false;
            }
        },

        async retrySettingsBackend() {
            this.settingsBackendState = 'loading';
            this.settingsBackendError = '';
            const [configReady, pluginsReady] = await Promise.all([
                this.loadConfig(),
                this.checkStatsPlugin()
            ]);
            await Promise.all([this.loadThemes(), this.loadAvailableLocales()]);
            if (configReady && pluginsReady) {
                this.settingsBackendState = 'ready';
                this.settingsBackendError = '';
            } else {
                this.settingsBackendState = 'error';
                this.settingsBackendError = this.backendConfigError
                    || this.backendPluginsError
                    || this.t('settings.backend_unavailable');
            }
        },

        settingsBackendValue(value, suffix = '') {
            if (value === undefined || value === null || value === '' || !this.backendConfig) {
                return this.t('settings.status_unknown');
            }
            return `${value}${suffix}`;
        },

        settingsBackendBoolean(value) {
            if (typeof value !== 'boolean' || !this.backendConfig) {
                return this.t('settings.status_unknown');
            }
            return value ? this.t('settings.status_enabled') : this.t('settings.status_disabled');
        },

        settingsPluginSummary() {
            if (!this.backendConfig || this.backendPluginsError) return this.t('settings.status_unknown');
            const enabled = this.backendPlugins.filter(plugin => plugin.enabled).length;
            return this.t('settings.plugins_summary', { enabled, total: this.backendPlugins.length });
        },

        settingsFieldChanged(stored, draft, field) {
            return String(stored?.[field] ?? '') !== String(draft?.[field] ?? '');
        },

        settingsModelDraftDirty() {
            const fields = ['provider', 'base_url', 'model', 'timeout_seconds', 'reasoning_effort'];
            return fields.some(field => this.settingsFieldChanged(this.storyModelSettings, this.storyModelDraft, field))
                || Boolean(this.storyModelDraft?.api_key?.trim())
                || Boolean(this.storyModelDraft?.clear_api_key);
        },

        settingsEmbeddingDraftDirty() {
            const fields = ['provider', 'base_url', 'model', 'timeout_seconds'];
            return fields.some(field => this.settingsFieldChanged(this.storyEmbeddingSettings, this.storyEmbeddingDraft, field))
                || Boolean(this.storyEmbeddingDraft?.api_key?.trim())
                || Boolean(this.storyEmbeddingDraft?.clear_api_key);
        },

        settingsRagDraftDirty() {
            return ['enabled', 'max_results', 'include_story_data']
                .some(field => this.settingsFieldChanged(this.storyRagSettings, this.storyRagDraft, field));
        },

        settingsAgenticRagDraftDirty() {
            const fields = ['enabled', 'provider', 'base_url', 'model', 'timeout_seconds', 'context_window', 'max_output_tokens'];
            return fields.some(field => this.settingsFieldChanged(this.storyAgenticRagSettings, this.storyAgenticRagDraft, field))
                || Boolean(this.storyAgenticRagDraft?.context_window_override?.trim())
                || Boolean(this.storyAgenticRagDraft?.api_key?.trim())
                || Boolean(this.storyAgenticRagDraft?.clear_api_key);
        },

        settingsHasUnsavedChanges() {
            return this.settingsModelDraftDirty()
                || this.settingsEmbeddingDraftDirty()
                || this.settingsRagDraftDirty()
                || this.settingsAgenticRagDraftDirty();
        },

        // Keep long, single-page workspaces oriented. The value is UI-only;
        // it does not persist or alter settings, and the next explicit click
        // always becomes the source of truth for the highlighted section.
        settingsActiveSection: 'settings-workspace-card',
        storyWorkspaceActiveSection: 'story-continue-writing',

        scrollSettingsTo(sectionId) {
            const target = document.getElementById(sectionId);
            if (!target) return;
            this.settingsActiveSection = sectionId;
            // Keep the active marker and the destination in lockstep. The
            // long settings canvas is navigational UI, so a deterministic
            // jump is clearer than a smooth-scroll race with the scroll
            // observer that also tracks manual browsing.
            target.scrollIntoView({ behavior: 'auto', block: 'start' });
        },

        scrollStoryWorkspaceTo(sectionId) {
            const target = document.getElementById(sectionId);
            if (!target) return;
            // Story Commit history is nested below the canonical boundary;
            // keep the parent navigation item active while the disclosure is
            // opened and brought into view.
            this.storyWorkspaceActiveSection = sectionId === 'story-story-control'
                ? 'story-canon-boundary'
                : sectionId;
            target.scrollIntoView({ behavior: 'auto', block: 'start' });
        },

        workspaceSectionAtScroll(container, ids, preferredId = '') {
            if (!container || !Array.isArray(ids)) return '';
            const sections = ids
                .map(id => document.getElementById(id))
                .filter(Boolean);
            if (!sections.length) return '';
            if (container.scrollTop + container.clientHeight >= container.scrollHeight - 4) {
                return sections[sections.length - 1].id;
            }
            // Section headings keep a small scroll margin for the sticky
            // navigator. Use a shallow reading line so the next section does
            // not become active while the current one is still dominant.
            const anchor = container.getBoundingClientRect().top + Math.min(88, container.clientHeight * 0.16);
            const preferred = sections.find(section => section.id === preferredId);
            if (preferred) {
                const preferredTop = preferred.getBoundingClientRect().top;
                if (preferredTop >= container.getBoundingClientRect().top - 24 && preferredTop <= anchor + 1) {
                    return preferred.id;
                }
            }
            const current = sections.filter(section => section.getBoundingClientRect().top <= anchor + 1).pop();
            return current?.id || sections[0].id;
        },

        updateSettingsActiveSection(container) {
            const id = this.workspaceSectionAtScroll(container, [
                'settings-workspace-card',
                'settings-ai-api',
                'settings-agentic-rag',
                'settings-rag',
                'settings-device-preferences',
                'settings-creation-preferences',
                'settings-backend-status',
            ], this.settingsActiveSection);
            if (id) this.settingsActiveSection = id;
        },

        updateStoryWorkspaceActiveSection(container) {
            const id = this.workspaceSectionAtScroll(container, [
                'story-continue-writing',
                'story-chapters',
                'story-settings-section',
                'story-relationships-section',
                'story-canon-boundary',
                'story-deterministic-checks',
                'story-story-control',
            ], this.storyWorkspaceActiveSection);
            if (id && id !== 'story-story-control') this.storyWorkspaceActiveSection = id;
            // Story Commit is intentionally reached through the canonical
            // boundary action; keep its disclosure state as the source of
            // truth instead of adding a seventh nav item.
            if (id === 'story-story-control') this.storyWorkspaceActiveSection = 'story-canon-boundary';
        },

        // ==================== STORY CONTEXT ====================

        storyLabel(key, params = {}) {
            return this.t(`story.${key}`, params);
        },

        storyProjectReady() {
            return Boolean(
                this.storyProjectId
                && this.storyProject
                && this.storyProject.id === this.storyProjectId
                && this.storyProjects.some(project => project.id === this.storyProjectId)
            );
        },

        resetStoryProjectState() {
            this.resetAgentSessionForProject('');
            this.clearProjectDocumentState();
            this.storyProjectId = '';
            this.storyProject = { id: '', name: '', description: '' };
            this.storyProjectDraft = { name: '', description: '' };
            this.storyProjectClaimId = '';
            this.storyCurrentChapterId = '';
            this.storyEditorContextOpen = false;
            this.storyTaskDockMode = 'summary';
            this.storyBottomDetailMode = 'tasks';
            this.storyTaskDockOpen = false;
            this.storySelectedEntityId = '';
            this.storyFocusedEntityId = '';
            this.storyChapters = [];
            this.storyWorkflow = {
                kind: 'direction',
                instruction: '',
                busy: false,
                error: '',
                deliveryPreview: null,
                deliveries: [],
                deliveryFormat: 'markdown',
                deliveryTitle: ''
            };
            this.storyEntities = [];
            this.storyShowHiddenEntities = false;
            this.storyRelationships = [];
            this.storyRelationTypes = [];
            this.storyProposals = [];
            this.storyDiagnostics = [];
            this.storyCommits = [];
            this.storyCommitDiff = null;
            this.storySemanticAnalysis = null;
            this.storySemanticError = '';
            this.storySemanticFoundReferences = [];
            this.storyModelTestResult = null;
            this.storyRagQuery = '';
            this.storyRagResults = [];
            this.storyRagStatus = '';
            this.storyJobs = [];
            this.storySelectedJobId = '';
            this.storySelectedJob = null;
            this.storyJobEvents = [];
            this.storyAudits = [];
            this.storyActiveAudit = null;
            this.storyReviewCommitResult = null;
            this.storyBackupResult = null;
            this.storyRestoreResult = null;
            this.storyFacts = [];
            this.storyThreads = [];
            this.storyRuleDocuments = { project_id: '', format_version: 1, documents: {}, summary: {} };
            this.storyRuleLoading = false;
            this.storyGraph = { nodes: [], edges: [] };
            this.storyUnifiedGraph = { project_id: '', view: 'unified', nodes: [], edges: [] };
            this.storyUnifiedGraphError = '';
            this.storyContextBundle = null;
            this.storySearchResults = [];
            this.pendingStorySidebarPanel = '';
            this.storySidebarError = '';
        },

        /**
         * Clear every document-shaped value before a project is changed or
         * when the catalog has no project. This is deliberately separate from
         * resetStoryProjectState(): the story rail and the document workspace
         * are different surfaces, but they share the same project boundary.
         */
        clearProjectDocumentState({ preserveUrl = false } = {}) {
            this.notes = [];
            this.buildNoteLookupMaps();
            this.allFolders = [];
            this.folderTree = [];
            this.expandedFolders = new Set();
            this.projectRoot = null;
            this.projectRootExpanded = true;
            this.allTags = {};
            this.selectedTags = [];
            this.availableTemplates = [];
            this.selectedTemplate = '';
            this._sharedNotePaths = new Set();
            this._sharedNotePathsList = [];
            this.noteStats = null;
            this.statsExpanded = false;
            this.showGraph = false;
            this.graphData = null;
            this.graphError = '';
            this.showTemplateModal = false;
            this.showCreateNameModal = false;
            this.createNameModalInput = '';
            this.showRenameFolderModal = false;
            this.renameFolderPath = '';
            this.renameFolderOldName = '';
            this.renameFolderInput = '';
            this.confirmModalCancel();
            this.closeShareModal();
            this.searchQuery = '';
            this.searchResults = [];
            this.backlinks = [];
            this.outline = [];
            this.selectedHomepageFolder = '';
            this._homepageCache = { folderPath: null, notes: null, folders: null, breadcrumb: null };
            this.noteScrollPositions = {};
            this.projectWorkspaceError = '';
            this.notesLoading = false;
            this.notesLoadingShowOverlay = false;
            this.clearCurrentDocumentForStoryProject({ updateUrl: !preserveUrl });
        },

        clearCurrentDocumentForStoryProject({ updateUrl = true } = {}) {
            if (this.currentMediaType === 'drawing' && this._drawingCancelAutosave) {
                this._drawingCancelAutosave();
            }
            this.currentNote = '';
            this.currentNoteName = '';
            this.noteContent = '';
            this.closeMediaViewer();
            this.storyCurrentChapterId = '';
            this.storyFocusedEntityId = '';
            this.storySemanticAnalysis = null;
            this.noteMetadata = null;
            this._lastFrontmatter = null;
            this.outline = [];
            this.backlinks = [];
            this.undoHistory = [];
            this.redoHistory = [];
            this.hasPendingHistoryChanges = false;
            if (updateUrl && window.location.pathname !== '/') {
                window.history.replaceState({ homepageFolder: '' }, '', '/');
            }
            document.title = this.appName;
        },

        storyKindLabel(kind) {
            const value = this.storyLabel(`kind_${kind}`);
            return value === `story.kind_${kind}` ? kind : value;
        },

        storyStatusLabel(status) {
            const value = this.storyLabel(`status_${status}`);
            return value === `story.status_${status}` ? status : value;
        },

        storyModelStatusLabel(status) {
            const key = `model_status_${String(status || 'unknown').replaceAll('-', '_')}`;
            const value = this.storyLabel(key);
            return value === `story.${key}` ? this.t('settings.status_unknown') : value;
        },

        storyModelProviderLabel(provider) {
            const key = `provider_${String(provider || 'unknown').replaceAll('-', '_')}`;
            const value = this.storyLabel(key);
            return value === `story.${key}` ? this.t('settings.status_unknown') : value;
        },

        storyModelProviderDefaults() {
            return {
                offline: { base_url: '', model: '' },
                fake: { base_url: '', model: '' },
                'openai-compatible': { base_url: '', model: '' },
                openai: { base_url: 'https://api.openai.com/v1', model: 'gpt-5-mini' },
                deepseek: { base_url: 'https://api.deepseek.com', model: 'deepseek-v4-flash' },
                glm: { base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-5.2' },
                'opencode-go': { base_url: 'https://opencode.ai/zen/go/v1', model: 'deepseek-v4-flash' },
                'command-code': { base_url: 'https://api.commandcode.ai/provider/v1', model: 'deepseek/deepseek-v4-flash' },
                minimax: { base_url: 'https://api.minimax.io/v1', model: 'MiniMax-M2.7' },
                grok: { base_url: 'https://api.x.ai/v1', model: 'grok-4.6' },
            };
        },

        normalizeStoryModelDraft() {
            const draft = this.storyModelDraft || {};
            const provider = String(draft.provider || 'offline');
            const defaults = this.storyModelProviderDefaults()[provider];
            if (!defaults) return;
            const previousProvider = draft._provider || 'offline';
            if (provider !== previousProvider) {
                // Provider changes start a new provider draft.  Carrying the
                // old model/key across providers can send a valid credential
                // to the wrong endpoint and makes the UI report stale state.
                draft.base_url = defaults.base_url;
                draft.model = defaults.model;
                draft.api_key = '';
                draft.clear_api_key = false;
                draft.context_window_override = '';
                const providerProfile = this.storyModelSettings?.provider_credentials?.[provider] || {};
                draft.reasoning_effort = String(providerProfile.reasoning_effort || 'none').trim().toLowerCase();
                draft._provider = provider;
                draft._model = defaults.model;
            }
        },

        storyModelProviderCredentialState(provider = this.storyModelDraft?.provider) {
            const name = String(provider || '').trim().toLowerCase();
            const states = this.storyModelSettings?.provider_credentials || {};
            if (states[name]) return states[name];
            if (name === String(this.storyModelSettings?.provider || '').trim().toLowerCase()) {
                return {
                    has_api_key: Boolean(this.storyModelSettings?.has_api_key),
                    secret_storage: this.storyModelSettings?.secret_storage || 'none',
                };
            }
            return { has_api_key: false, secret_storage: 'none' };
        },

        storyModelApiKeyPlaceholder() {
            return this.storyModelProviderCredentialState().has_api_key
                ? this.t('story.api_key_set')
                : this.t('story.api_key');
        },

        storyModelProviderNote() {
            const provider = this.storyModelDraft?.provider;
            if (provider === 'opencode-go') {
                return this.storyLabel('provider_opencode_go_note');
            }
            if (provider === 'command-code') {
                return this.storyLabel('provider_command_code_note');
            }
            return this.storyLabel('provider_endpoint_note');
        },

        storyModelCatalog() {
            return {
                openai: ['gpt-5-mini', 'gpt-5'],
                deepseek: ['deepseek-v4-flash', 'deepseek-v4-pro'],
                glm: ['glm-5.2', 'glm-4.7'],
                'opencode-go': ['deepseek-v4-flash', 'kimi-k2.5', 'glm-5', 'minimax-m2.5'],
                'command-code': ['deepseek/deepseek-v4-flash'],
                minimax: ['MiniMax-M2.7', 'MiniMax-M2.5'],
                grok: ['grok-4.6', 'grok-4.1-fast'],
            };
        },

        storyModelUsesModelSelect() {
            return Object.prototype.hasOwnProperty.call(
                this.storyModelCatalog(),
                String(this.storyModelDraft?.provider || ''),
            );
        },

        storyModelOptions() {
            const provider = String(this.storyModelDraft?.provider || '');
            const current = String(this.storyModelDraft?.model || '').trim();
            const catalog = this.storyModelCatalog()[provider] || [];
            const remote = Array.isArray(this.storyModelAvailableModels?.[provider])
                ? this.storyModelAvailableModels[provider]
                : [];
            const values = [...catalog, ...remote].filter(Boolean).filter((value, index, list) => list.indexOf(value) === index);
            if (current && !values.includes(current)) values.unshift(current);
            return values.map(value => ({
                value,
                label: value === current && !catalog.includes(value) && !remote.includes(value)
                    ? value + '（当前配置）'
                    : value,
            }));
        },

        storyModelReasoningValues(provider = this.storyModelDraft?.provider, model = this.storyModelDraft?.model) {
            const providerName = String(provider || '').trim().toLowerCase();
            const modelName = String(model || '').trim().toLowerCase().split('/').pop();
            if (providerName === 'offline' || providerName === 'fake') return ['none'];
            if (providerName === 'opencode-go') {
                const isDeepSeek = (modelName.startsWith('deepseek-v') && !modelName.startsWith('deepseek-v3'))
                    || ['deepseek-reasoner', 'deepseek-flash'].includes(modelName);
                if (isDeepSeek) return ['none', 'low', 'medium', 'high', 'max'];
                if (modelName.startsWith('kimi-k2')) return ['none', 'low', 'medium', 'high'];
                if (modelName === 'glm-5' || ['glm-5.2', 'glm-5-2', 'glm-5p2'].some(token => modelName.includes(token))) {
                    return ['none', 'high', 'max'];
                }
                return ['none'];
            }
            if (providerName === 'openai' && modelName.startsWith('gpt-5')) {
                return ['none', 'minimal', 'low', 'medium', 'high'];
            }
            if (['openai', 'openai-compatible', 'deepseek', 'glm', 'minimax', 'grok'].includes(providerName)) {
                return ['none', 'low', 'medium', 'high'];
            }
            return ['none'];
        },

        storyModelReasoningOptions() {
            const provider = String(this.storyModelDraft?.provider || '').trim().toLowerCase();
            const model = String(this.storyModelDraft?.model || '').trim();
            const savedProvider = String(this.storyModelSettings?.provider || '').trim().toLowerCase();
            const savedModel = String(this.storyModelSettings?.model || '').trim();
            let values = this.storyModelReasoningValues(provider, model);
            if (provider === savedProvider && model === savedModel && Array.isArray(this.storyModelSettings?.reasoning_effort_options)) {
                const serverValues = this.storyModelSettings.reasoning_effort_options
                    .map(option => String(option?.value || '').trim().toLowerCase())
                    .filter(Boolean);
                if (serverValues.length) values = serverValues;
            }
            const current = String(this.storyModelDraft?.reasoning_effort || 'none').trim().toLowerCase();
            if (current && !values.includes(current)) values = [current, ...values];
            return values.map(value => ({
                value,
                label: this.storyModelReasoningLabel(value),
            }));
        },

        storyModelReasoningLabel(value) {
            const normalized = String(value || 'none').trim().toLowerCase();
            const key = `model_reasoning_${normalized.replaceAll('-', '_')}`;
            const translated = this.storyLabel(key);
            return translated === `story.${key}` ? normalized : translated;
        },

        storyModelReasoningEffective(provider, model, requested) {
            const normalized = String(requested || 'none').trim().toLowerCase();
            if (normalized === 'none') return 'none';
            const options = this.storyModelReasoningValues(provider, model);
            if (options.includes(normalized)) return normalized;
            const ladder = ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'];
            const requestedIndex = ladder.indexOf(normalized);
            const candidates = options.filter(value => value !== 'none' && ladder.includes(value));
            if (requestedIndex < 0 || !candidates.length) return 'none';
            const weaker = candidates.filter(value => ladder.indexOf(value) < requestedIndex);
            return weaker.length ? weaker[weaker.length - 1] : candidates[0];
        },

        storyModelReasoningFallbackLabel() {
            const provider = String(this.storyModelDraft?.provider || '').trim().toLowerCase();
            const model = String(this.storyModelDraft?.model || '').trim();
            const requested = String(this.storyModelDraft?.reasoning_effort || 'none').trim().toLowerCase();
            const savedProvider = String(this.storyModelSettings?.provider || '').trim().toLowerCase();
            const savedModel = String(this.storyModelSettings?.model || '').trim();
            const effective = provider === savedProvider && model === savedModel
                ? String(this.storyModelSettings?.effective_reasoning_effort || '').trim().toLowerCase()
                : this.storyModelReasoningEffective(provider, model, requested);
            if (effective && effective !== requested) {
                return this.storyLabel('model_reasoning_fallback', {
                    requested: this.storyModelReasoningLabel(requested),
                    effective: this.storyModelReasoningLabel(effective),
                });
            }
            if (provider === savedProvider && model === savedModel && this.storyModelSettings?.reasoning_effort_fallback) {
                return this.storyModelSettings.reasoning_effort_fallback;
            }
            return this.storyLabel('model_reasoning_hint');
        },

        storyModelProviderMetadataLoaded(provider = this.storyModelDraft?.provider) {
            const name = String(provider || '').trim().toLowerCase();
            return Object.prototype.hasOwnProperty.call(this.storyModelMetadata || {}, name)
                || Object.prototype.hasOwnProperty.call(this.storyModelAvailableModels || {}, name);
        },

        async handleStoryModelProviderChange() {
            this.normalizeStoryModelDraft();
            this.storyModelModelsStatus = '';
            this.storyError = '';
            // Provider changes select a new default model and immediately ask
            // that provider for its model capabilities, including context
            // limits when the provider exposes them.
            return this.refreshStoryModels();
        },

        async handleStoryModelSelectionChange() {
            const provider = String(this.storyModelDraft?.provider || '').trim().toLowerCase();
            const selectedModel = String(this.storyModelDraft?.model || '').trim();
            if (this.storyModelDraft?._model && this.storyModelDraft._model !== selectedModel) {
                this.storyModelDraft.context_window_override = '';
            }
            this.storyModelDraft._model = selectedModel;
            const reasoningValues = this.storyModelReasoningValues(provider, selectedModel);
            if (!reasoningValues.includes(String(this.storyModelDraft?.reasoning_effort || 'none').trim().toLowerCase())) {
                this.storyModelDraft.reasoning_effort = reasoningValues[0] || 'none';
            }
            if (provider === 'offline' || provider === 'fake') return;
            if (this.storyModelContextWindow()) return;
            // A provider catalog already fetched for this selection is
            // authoritative even when it explicitly lacks a context limit.
            // Avoid hitting the provider once per model dropdown change.
            if (this.storyModelModelsBusy || this.storyModelProviderMetadataLoaded(provider)) return;
            return this.refreshStoryModels();
        },

        async refreshStoryModels() {
            const requestSeq = ++this.storyModelModelsRequestSeq;
            const draft = {
                ...(this.storyModelDraft || {}),
                provider: String(this.storyModelDraft?.provider || '').trim().toLowerCase(),
                base_url: String(this.storyModelDraft?.base_url || '').trim(),
                model: String(this.storyModelDraft?.model || '').trim(),
                api_key: String(this.storyModelDraft?.api_key || '').trim(),
                timeout_seconds: Number(this.storyModelDraft?.timeout_seconds) || 30,
            };
            this.storyModelModelsBusy = true;
            this.storyModelModelsStatus = this.storyLabel('models_refreshing');
            try {
                const result = await this.globalStoryRequest('model-settings/models', {
                    method: 'POST',
                    body: JSON.stringify({
                        provider: draft.provider,
                        base_url: draft.base_url,
                        model: draft.model,
                        api_key: draft.api_key || undefined,
                        timeout_seconds: draft.timeout_seconds,
                    }),
                });
                if (requestSeq !== this.storyModelModelsRequestSeq) return result;
                const provider = String(result?.provider || draft.provider || '');
                this.storyModelAvailableModels = {
                    ...(this.storyModelAvailableModels || {}),
                    [provider]: Array.isArray(result?.models) ? result.models : [],
                };
                this.storyModelMetadata = {
                    ...(this.storyModelMetadata || {}),
                    [provider]: result?.model_metadata || {},
                };
                this.storyModelModelsStatus = result?.source === 'remote'
                    ? this.storyLabel('models_loaded', { count: result.models.length })
                    : result?.source === 'models-dev'
                        ? this.storyLabel('models_registry_loaded', { count: result.models.length })
                    : this.storyLabel('models_builtin');
                this.storyError = '';
            } catch (error) {
                if (requestSeq === this.storyModelModelsRequestSeq) {
                    this.storyModelModelsStatus = this.storyLabel('models_fetch_failed');
                    this.storyError = error.message || this.storyLabel('error_test_provider');
                }
            } finally {
                if (requestSeq === this.storyModelModelsRequestSeq) {
                    this.storyModelModelsBusy = false;
                }
            }
        },

        storyAgenticRagProviderDefaults() {
            return this.storyModelProviderDefaults();
        },

        normalizeStoryAgenticRagDraft() {
            const draft = this.storyAgenticRagDraft || {};
            const provider = String(draft.provider || 'offline').trim().toLowerCase();
            const defaults = this.storyAgenticRagProviderDefaults()[provider];
            if (!defaults) return;
            const previousProvider = draft._provider || 'offline';
            if (provider !== previousProvider) {
                draft.base_url = defaults.base_url;
                draft.model = defaults.model;
                draft.api_key = '';
                draft.clear_api_key = false;
                draft.context_window = '';
                draft.max_output_tokens = '';
                draft.context_window_source = '';
                draft.context_window_override = '';
                draft._provider = provider;
                draft._model = defaults.model;
            }
            if (provider === 'offline') {
                draft.base_url = '';
                draft.model = '';
                draft.context_window = '';
                draft.max_output_tokens = '';
                draft.context_window_source = '';
                draft.context_window_override = '';
            }
        },

        storyAgenticRagModelOptions() {
            const provider = String(this.storyAgenticRagDraft?.provider || '').trim().toLowerCase();
            const current = String(this.storyAgenticRagDraft?.model || '').trim();
            const catalog = this.storyModelCatalog()[provider] || [];
            const remote = Array.isArray(this.storyAgenticRagModels?.[provider])
                ? this.storyAgenticRagModels[provider]
                : [];
            const values = [...catalog, ...remote].filter(Boolean).filter((value, index, list) => list.indexOf(value) === index);
            if (current && !values.includes(current)) values.unshift(current);
            return values.map(value => ({
                value,
                label: value === current && !catalog.includes(value) && !remote.includes(value)
                    ? value + '（当前配置）'
                    : value,
            }));
        },

        storyAgenticRagUsesModelSelect() {
            return Object.prototype.hasOwnProperty.call(
                this.storyModelCatalog(),
                String(this.storyAgenticRagDraft?.provider || ''),
            );
        },

        storyAgenticRagApiKeyPlaceholder() {
            const provider = String(this.storyAgenticRagDraft?.provider || '').trim().toLowerCase();
            const credential = this.storyAgenticRagSettings?.provider_credentials?.[provider];
            const hasKey = credential ? Boolean(credential.has_api_key) : (
                provider === String(this.storyAgenticRagSettings?.provider || '').trim().toLowerCase()
                    && Boolean(this.storyAgenticRagSettings?.has_api_key)
            );
            return hasKey
                ? this.storyLabel('agentic_rag_api_key_set')
                : this.storyLabel('agentic_rag_api_key');
        },

        async refreshStoryAgenticRagModels() {
            const requestSeq = ++this.storyAgenticRagModelsRequestSeq;
            const draft = {
                ...(this.storyAgenticRagDraft || {}),
                provider: String(this.storyAgenticRagDraft?.provider || '').trim().toLowerCase(),
                base_url: String(this.storyAgenticRagDraft?.base_url || '').trim(),
                model: String(this.storyAgenticRagDraft?.model || '').trim(),
                api_key: String(this.storyAgenticRagDraft?.api_key || '').trim(),
                timeout_seconds: Number(this.storyAgenticRagDraft?.timeout_seconds) || 15,
            };
            if (!draft.provider || draft.provider === 'offline' || draft.provider === 'fake') {
                this.storyAgenticRagModelsStatus = this.storyLabel('agentic_rag_models_builtin');
                return;
            }
            this.storyAgenticRagModelsBusy = true;
            this.storyAgenticRagModelsStatus = this.storyLabel('agentic_rag_models_refreshing');
            try {
                const result = await this.globalStoryRequest('agentic-rag-settings/models', {
                    method: 'POST',
                    body: JSON.stringify({
                        provider: draft.provider,
                        base_url: draft.base_url,
                        model: draft.model,
                        api_key: draft.api_key || undefined,
                        timeout_seconds: draft.timeout_seconds,
                    }),
                });
                if (requestSeq !== this.storyAgenticRagModelsRequestSeq) return result;
                const provider = String(result?.provider || draft.provider);
                this.storyAgenticRagModels = {
                    ...(this.storyAgenticRagModels || {}),
                    [provider]: Array.isArray(result?.models) ? result.models : [],
                };
                this.storyAgenticRagMetadata = {
                    ...(this.storyAgenticRagMetadata || {}),
                    [provider]: result?.model_metadata || {},
                };
                const selected = result?.model_metadata?.[provider === draft.provider ? draft.model : ''];
                if (selected?.context_window && provider === draft.provider && draft.model === this.storyAgenticRagDraft?.model) {
                    this.storyAgenticRagDraft.context_window = String(selected.context_window);
                    this.storyAgenticRagDraft.max_output_tokens = selected.max_output_tokens ? String(selected.max_output_tokens) : '';
                    this.storyAgenticRagDraft.context_window_source = selected.context_window_source || selected.metadata_source || 'provider';
                }
                this.storyAgenticRagModelsStatus = result?.source === 'remote'
                    ? this.storyLabel('agentic_rag_models_loaded', { count: result.models.length })
                    : result?.source === 'models-dev'
                        ? this.storyLabel('agentic_rag_models_registry_loaded', { count: result.models.length })
                        : this.storyLabel('agentic_rag_models_builtin');
                this.storyError = '';
                return result;
            } catch (error) {
                if (requestSeq === this.storyAgenticRagModelsRequestSeq) {
                    this.storyAgenticRagModelsStatus = this.storyLabel('agentic_rag_models_fetch_failed');
                    this.storyError = error.message || this.storyLabel('error_test_provider');
                }
            } finally {
                if (requestSeq === this.storyAgenticRagModelsRequestSeq) {
                    this.storyAgenticRagModelsBusy = false;
                }
            }
        },

        storyAgenticRagContextMetadata() {
            const provider = String(this.storyAgenticRagDraft?.provider || '').trim().toLowerCase();
            const model = String(this.storyAgenticRagDraft?.model || '').trim();
            const storedProvider = String(this.storyAgenticRagSettings?.provider || '').trim().toLowerCase();
            const storedModel = String(this.storyAgenticRagSettings?.model || '').trim();
            const manual = String(this.storyAgenticRagDraft?.context_window_override || '').trim();
            if (manual && Number(manual) > 0) {
                return {
                    context_window: Number(manual),
                    max_output_tokens: Number(this.storyAgenticRagDraft?.max_output_tokens) || undefined,
                    context_window_source: 'manual',
                };
            }
            const metadata = this.storyAgenticRagMetadata?.[provider]?.[model];
            if (Number(metadata?.context_window) > 0) return metadata;
            if (provider === storedProvider && model === storedModel && Number(this.storyAgenticRagSettings?.context_window) > 0) {
                return {
                    context_window: Number(this.storyAgenticRagSettings.context_window),
                    max_output_tokens: Number(this.storyAgenticRagSettings?.max_output_tokens) || undefined,
                    context_window_source: this.storyAgenticRagSettings.context_window_source || 'provider',
                };
            }
            return null;
        },

        storyAgenticRagContextLabel() {
            const metadata = this.storyAgenticRagContextMetadata();
            const value = Number(metadata?.context_window);
            if (!Number.isFinite(value) || value <= 0) return this.storyLabel('agentic_rag_context_unknown');
            const formatted = value >= 1000 ? Math.round(value / 1000) + 'K' : String(value);
            return this.storyLabel('agentic_rag_context_window', {
                value: formatted,
                source: this.storyModelContextSourceLabel(metadata?.context_window_source),
            });
        },

        async handleStoryAgenticRagProviderChange() {
            this.normalizeStoryAgenticRagDraft();
            this.storyAgenticRagModelsStatus = '';
            this.storyError = '';
            return this.refreshStoryAgenticRagModels();
        },

        async handleStoryAgenticRagModelChange() {
            const selectedModel = String(this.storyAgenticRagDraft?.model || '').trim();
            if (this.storyAgenticRagDraft?._model && this.storyAgenticRagDraft._model !== selectedModel) {
                this.storyAgenticRagDraft.context_window = '';
                this.storyAgenticRagDraft.max_output_tokens = '';
                this.storyAgenticRagDraft.context_window_source = '';
                this.storyAgenticRagDraft.context_window_override = '';
            }
            this.storyAgenticRagDraft._model = selectedModel;
            const provider = String(this.storyAgenticRagDraft?.provider || '').trim().toLowerCase();
            if (provider === 'offline' || provider === 'fake') return;
            if (this.storyAgenticRagModelsBusy) return;
            const metadata = this.storyAgenticRagMetadata?.[provider]?.[selectedModel];
            if (metadata?.context_window) {
                this.storyAgenticRagDraft.context_window = String(metadata.context_window);
                this.storyAgenticRagDraft.max_output_tokens = metadata.max_output_tokens ? String(metadata.max_output_tokens) : '';
                this.storyAgenticRagDraft.context_window_source = metadata.context_window_source || metadata.metadata_source || 'provider';
                return;
            }
            return this.refreshStoryAgenticRagModels();
        },

        storyModelContextMetadata() {
            const provider = String(this.storyModelDraft?.provider || '');
            const model = String(this.storyModelDraft?.model || '').trim();
            const savedProvider = String(this.storyModelSettings?.provider || '').trim().toLowerCase();
            const savedModel = String(this.storyModelSettings?.model || '').trim();
            if (
                provider === savedProvider
                && model === savedModel
                && this.storyModelSettings?.context_window_source === 'manual'
                && Number(this.storyModelSettings?.context_window) > 0
            ) {
                return {
                    context_window: Number(this.storyModelSettings.context_window),
                    max_output_tokens: Number(this.storyModelSettings?.max_output_tokens) || undefined,
                    context_window_source: 'manual',
                };
            }
            const metadata = this.storyModelMetadata?.[provider]?.[model];
            if (Number(metadata?.context_window) > 0) return metadata;
            if (provider === savedProvider && model === savedModel) {
                // The catalog is process-local, while the selected model's
                // learned limit is persisted in global settings. This keeps
                // the value visible after a reload or process restart.
                const value = Number(this.storyModelSettings?.context_window);
                if (Number.isFinite(value) && value > 0) {
                    return {
                        context_window: value,
                        max_output_tokens: Number(this.storyModelSettings?.max_output_tokens) || undefined,
                        context_window_source: this.storyModelSettings?.context_window_source || 'provider',
                    };
                }
            }
            return null;
        },

        storyModelContextWindow() {
            const value = Number(this.storyModelContextMetadata()?.context_window);
            return Number.isFinite(value) && value > 0 ? value : null;
        },

        storyModelContextSourceLabel(source) {
            const normalized = String(source || '').trim().toLowerCase();
            const key = {
                provider: 'model_context_source_provider',
                'models.dev': 'model_context_source_models_dev',
                mixed: 'model_context_source_mixed',
                manual: 'model_context_source_manual',
            }[normalized];
            return key ? this.storyLabel(key) : this.t('settings.status_unknown');
        },

        storyModelContextValueLabel() {
            const value = this.storyModelContextWindow();
            if (!value) return this.t('settings.status_unknown');
            return (value >= 1000 ? Math.round(value / 1000) + 'K' : String(value)) + ' tokens';
        },

        storyModelContextLabel() {
            const value = this.storyModelContextWindow();
            if (this.storyModelModelsBusy && !value) return this.storyLabel('models_refreshing');
            if (!value) return this.storyLabel('model_context_unknown');
            const formatted = value >= 1000
                ? Math.round(value / 1000) + 'K'
                : String(value);
            return this.storyLabel('model_context_window', {
                value: formatted,
                source: this.storyModelContextSourceLabel(this.storyModelContextMetadata()?.context_window_source),
            });
        },

        storyModelEffectiveContextBudget() {
            const metadata = this.storyModelContextMetadata() || {};
            const contextWindow = Number(metadata.context_window);
            if (!Number.isFinite(contextWindow) || contextWindow <= 0) return null;
            if (Number(metadata.effective_input_tokens) > 0 && Number(metadata.effective_output_tokens) > 0) {
                return {
                    input_tokens: Number(metadata.effective_input_tokens),
                    output_tokens: Number(metadata.effective_output_tokens),
                    input_chars: Number(metadata.effective_input_chars) || null,
                };
            }
            // Keep the pre-save catalog view consistent with the server's
            // context_token_budget() envelope.
            const maxOutput = Number(metadata.max_output_tokens) > 0 ? Number(metadata.max_output_tokens) : null;
            let output = Math.min(8192, Math.max(256, Math.floor(contextWindow / 5)));
            if (maxOutput) output = Math.min(output, Math.max(256, maxOutput));
            output = contextWindow > 1024
                ? Math.min(output, Math.max(256, contextWindow - 1024))
                : Math.max(256, Math.floor(contextWindow / 4));
            const overhead = Math.min(4096, Math.max(0, contextWindow - output - 1024));
            const input = Math.max(1024, contextWindow - output - overhead);
            return {
                input_tokens: input,
                output_tokens: output,
                input_chars: Math.max(8000, Math.min(480000, input * 3)),
            };
        },

        storyModelEffectiveContextLabel() {
            const budget = this.storyModelEffectiveContextBudget();
            if (!budget) return this.t('settings.status_unknown');
            const format = value => value >= 1000 ? Math.round(value / 1000) + 'K' : String(value);
            return this.storyLabel('model_effective_context', {
                input: format(budget.input_tokens),
                output: format(budget.output_tokens),
            });
        },

        storyRagModeLabel(mode) {
            const key = `rag_mode_${String(mode || 'unknown').replaceAll('-', '_')}`;
            const value = this.storyLabel(key);
            return value === `story.${key}` ? this.t('settings.status_unknown') : value;
        },

        storyRagScopeLabel(scope) {
            const key = `rag_scope_${String(scope || 'unknown').replaceAll('-', '_')}`;
            const value = this.storyLabel(key);
            return value === `story.${key}` ? this.t('settings.status_unknown') : value;
        },

        storyRagStatusLabel(status) {
            const key = `rag_status_${String(status || 'unknown').replaceAll('-', '_')}`;
            const value = this.storyLabel(key);
            return value === `story.${key}` ? this.t('settings.status_unknown') : value;
        },

        storyRelationStatusLabel(status) {
            const value = this.storyLabel(`relation_status_${status}`);
            return value === `story.relation_status_${status}` ? status : value;
        },

        storyVisibilityLabel(visibility) {
            const value = this.storyLabel(`visibility_${String(visibility).replace('-', '_')}`);
            return value === `story.visibility_${String(visibility).replace('-', '_')}` ? visibility : value;
        },

        storySourceLabel(source) {
            const value = this.storyLabel(`source_${String(source).replaceAll('-', '_')}`);
            return value === `story.source_${String(source).replaceAll('-', '_')}` ? source : value;
        },

        storyConfidenceLabel(confidence) {
            const value = this.storyLabel(`confidence_${confidence}`);
            return value === `story.confidence_${confidence}` ? confidence : value;
        },

        storyRelationTypeLabel(relationTypeId) {
            const value = this.storyLabel(`relation_${relationTypeId}`);
            if (value !== `story.relation_${relationTypeId}`) return value;
            return this.storyRelationTypes.find(item => item.id === relationTypeId)?.label || relationTypeId;
        },

        storyRuleRelationLabel(value) {
            const raw = String(value || '').trim();
            if (!raw) return '';
            const direct = this.storyRelationTypeLabel(raw);
            if (direct !== raw) return direct;
            const definition = this.storyRelationTypes.find(item => [
                item.id,
                item.label,
            ].some(candidate => String(candidate || '').trim().toLowerCase() === raw.toLowerCase()));
            return definition ? this.storyRelationTypeLabel(definition.id) : raw;
        },

        storyDiagnosticLabel(code) {
            const value = this.storyLabel(`diagnostic_${code}`);
            return value === `story.diagnostic_${code}` ? code : value;
        },

        storyDiagnosticSeverityLabel(severity) {
            const key = `story.severity_${severity}`;
            const value = this.t(key);
            return value === key ? severity : value;
        },

        storyDiagnosticMessage(diagnostic) {
            if (!diagnostic) return '';
            const key = `story.diagnostic_${diagnostic.code}_message`;
            const value = this.t(key);
            return value === key ? (diagnostic.message || '') : value;
        },

        storyRelationshipMeta(relationship) {
            if (!relationship) return '';
            return [
                this.storyRelationStatusLabel(relationship.status),
                this.storyVisibilityLabel(relationship.visibility),
                this.storyConfidenceLabel(relationship.confidence),
                relationship.revision_id
            ].filter(Boolean).join(' · ');
        },

        storyRelationshipTimeline(relationship) {
            if (!relationship) return '';
            return [
                this.storyRelationStatusLabel(relationship.status),
                relationship.valid_from && `${this.storyLabel('valid_from')}: ${relationship.valid_from}`,
                relationship.valid_to && `${this.storyLabel('valid_to')}: ${relationship.valid_to}`
            ].filter(Boolean).join(' · ');
        },

        storyRelationshipSourceMeta(relationship) {
            if (!relationship) return '';
            return [
                this.storySourceLabel(relationship.source),
                this.storyConfidenceLabel(relationship.confidence),
                relationship.revision_id
            ].filter(Boolean).join(' · ');
        },

        async storyRequest(path, options = {}) {
            const [resource, query = ''] = path.split('?');
            const projectScoped = !resource.startsWith('projects');
            if (projectScoped && !this.storyProjectId) {
                throw new Error(this.storyLabel('project_required'));
            }
            const projectQuery = projectScoped && this.storyProjectId
                ? `${query ? '&' : '?'}project_id=${encodeURIComponent(this.storyProjectId)}`
                : '';
            const request = async () => {
                const response = await fetch(`/api/story/${path}${projectQuery}`, {
                    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
                    ...options
                });
                let payload = null;
                try {
                    payload = await response.json();
                } catch (_) {
                    payload = null;
                }
                if (!response.ok) {
                    const detail = payload?.detail;
                    throw new Error(typeof detail === 'object' ? (detail.message || detail.code || `Story request failed (${response.status})`) : (detail || `Story request failed (${response.status})`));
                }
                return payload;
            };
            const method = String(options.method || 'GET').toUpperCase();
            if (method !== 'GET') return request();
            const key = `${this.storyProjectId}|${resource}?${query}`;
            if (this._storyGetInFlight[key]) return this._storyGetInFlight[key];
            const promise = request().finally(() => {
                delete this._storyGetInFlight[key];
            });
            this._storyGetInFlight[key] = promise;
            return promise;
        },

        async globalStoryRequest(path, options = {}) {
            const response = await fetch(`/api/story/${path}`, {
                headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
                ...options
            });
            let payload = null;
            try {
                payload = await response.json();
            } catch (_) {
                payload = null;
            }
            if (!response.ok) {
                const detail = payload?.detail;
                throw new Error(typeof detail === 'object' ? (detail.message || detail.code || `Story request failed (${response.status})`) : (detail || `Story request failed (${response.status})`));
            }
            return payload;
        },

        projectApiUrl(path, projectId = this.storyProjectId) {
            if (!projectId) throw new Error(this.storyLabel('project_required'));
            if (/(?:^|[?&])project_id=/.test(path)) return path;
            return `${path}${path.includes('?') ? '&' : '?'}project_id=${encodeURIComponent(projectId)}`;
        },

        projectSessionIsActive(projectId, requestSeq = null) {
            return this.storyProjectReady()
                && this.storyProjectId === projectId
                && (requestSeq === null || requestSeq === this._projectWorkspaceRequestSeq);
        },

        /**
         * Load all document resources for one project. Every request captures
         * the project id so a late response from a previous project cannot
         * repopulate the current workspace.
         */
        async refreshProjectWorkspace({ preserveUrl = false } = {}) {
            const projectId = this.storyProjectId;
            const requestSeq = ++this._projectWorkspaceRequestSeq;
            this.projectWorkspaceError = '';

            if (!this.storyProjectReady()) {
                this.clearProjectDocumentState({ preserveUrl });
                this.projectWorkspaceLoading = false;
                return false;
            }

            this.projectWorkspaceLoading = true;
            this.clearProjectDocumentState({ preserveUrl });
            try {
                const [notesLoaded, templatesLoaded, sharedLoaded] = await Promise.all([
                    this.loadNotes({ silent: true, projectId, requestSeq }),
                    this.loadTemplates({ projectId, requestSeq }),
                    this.loadSharedNotePaths({ projectId, requestSeq })
                ]);
                await this.checkStatsPlugin();
                if (!this.projectSessionIsActive(projectId, requestSeq)) return false;
                if (![notesLoaded, templatesLoaded, sharedLoaded].every(Boolean)) {
                    this.projectWorkspaceError = this.t('settings.workspace_load_error');
                    return false;
                }
                return true;
            } catch (error) {
                if (this.projectSessionIsActive(projectId, requestSeq)) {
                    this.projectWorkspaceError = error.message || this.t('settings.workspace_load_error');
                }
                return false;
            } finally {
                if (requestSeq === this._projectWorkspaceRequestSeq) {
                    this.projectWorkspaceLoading = false;
                }
            }
        },

        async loadStoryProjects() {
            const requestSeq = (this._storyProjectsLoadSeq || 0) + 1;
            this._storyProjectsLoadSeq = requestSeq;
            try {
                const result = await this.storyRequest('projects');
                if (requestSeq !== this._storyProjectsLoadSeq) return;
                this.storyProjects = result?.projects || [];
                this.storyUnclaimedProjects = result?.unclaimed_projects || [];
                const storedProjectId = localStorage.getItem('storyProjectId') || '';
                const preferredProjectId = storedProjectId || this.storyDefaultProjectId || '';
                const selected = this.storyProjects.find(project => project.id === preferredProjectId)
                    || this.storyProjects[0]
                    || null;
                if (!selected) {
                    this.resetStoryProjectState();
                    localStorage.removeItem('storyProjectId');
                    return;
                }
                this.storyProjectId = selected.id;
                this.storyProject = selected;
                this.storyProjectDraft = {
                    name: selected.name || '',
                    description: selected.description || ''
                };
                localStorage.setItem('storyProjectId', selected.id);
            } catch (error) {
                if (requestSeq !== this._storyProjectsLoadSeq) return;
                this.resetStoryProjectState();
                this.storyError = error.message || this.storyLabel('error_load_projects');
                console.error('Failed to load story projects:', error);
            }
        },

        mergeStoryProposals(...responses) {
            const byId = new Map();
            responses.flatMap(response => Array.isArray(response?.proposals) ? response.proposals : []).forEach(proposal => {
                if (proposal?.id) byId.set(proposal.id, proposal);
            });
            return [...byId.values()].sort((left, right) => {
                const leftTime = String(left?.updated_at || left?.created_at || '');
                const rightTime = String(right?.updated_at || right?.created_at || '');
                return rightTime.localeCompare(leftTime) || String(right?.id || '').localeCompare(String(left?.id || ''));
            });
        },

        async loadStoryState(notify = false) {
            if (!this.storyProjectReady()) {
                this.resetStoryProjectState();
                return;
            }
            this.storyLoading = true;
            this.storyError = '';
            try {
            const [project, chapters, entities, relationTypes, relationships, proposals, stagedProposals, diagnostics, commits, rules] = await Promise.all([
                this.storyRequest('project'),
                this.storyRequest('chapters'),
                this.storyRequest('entities'),
                this.storyRequest('relation-types'),
                this.storyRequest('relationships'),
                this.storyRequest('proposals?status=pending'),
                this.storyRequest('proposals?status=accepted'),
                this.storyRequest('diagnostics'),
                this.storyRequest('commits'),
                this.storyRequest('rules')
            ]);
                this.storyProject = project;
                this.storyProjectDraft = {
                    name: project?.name || '',
                    description: project?.description || ''
                };
                this.storyChapters = chapters?.chapters || [];
                this.syncStoryChapterToCurrentNote();
                this.storyEntities = entities?.entities || [];
                this.storyRelationTypes = relationTypes?.relation_types || [];
            this.storyRelationships = relationships?.relationships || [];
            this.storyProposals = this.mergeStoryProposals(proposals, stagedProposals);
            this.storyDiagnostics = diagnostics?.diagnostics || [];
            this.storyCommits = commits?.commits || [];
            this.storyRuleDocuments = rules || { project_id: this.storyProjectId, format_version: 1, documents: {}, summary: {} };
            this.storyCommitDiff = null;
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_load_context');
                if (notify) this.toast(this.storyError, { type: 'error' });
                console.error('Failed to load story context:', error);
            } finally {
                this.storyLoading = false;
            }
        },

        async loadStoryRules() {
            if (!this.storyProjectReady()) {
                this.storyRuleDocuments = { project_id: '', format_version: 1, documents: {}, summary: {} };
                return null;
            }
            this.storyRuleLoading = true;
            try {
                const result = await this.storyRequest('rules');
                this.storyRuleDocuments = result || {
                    project_id: this.storyProjectId,
                    format_version: 1,
                    documents: {},
                    summary: {}
                };
                return this.storyRuleDocuments;
            } catch (error) {
                this.storySidebarError = error.message || this.storyLabel('error_load_rules');
                return null;
            } finally {
                this.storyRuleLoading = false;
            }
        },

        async refreshStoryAuthorDocuments() {
            if (!this.storyProjectReady()) return;
            // Story creation is persisted by the backend first. Refresh both
            // views so the author can immediately see the generated Markdown
            // in the Files panel and the parsed entry in the Story panel.
            await Promise.allSettled([
                this.loadNotes({ silent: true }),
                this.loadStoryRules()
            ]);
        },

        async openStoryProject(projectId) {
            if (!projectId) return;
            const selected = this.storyProjects.find(project => project.id === projectId);
            if (!selected) {
                this.storyError = this.storyLabel('error_load_projects');
                return;
            }
            if (projectId === this.storyProjectId && this.storyProjectReady()) {
                if (this.pendingStorySidebarPanel) await this.resumePendingStorySidebarPanel();
                if (this.pendingProjectAction) await this.resumePendingProjectAction();
                return;
            }
            const pendingAction = this.storyPendingCreateAction;
            const pendingProjectAction = this.pendingProjectAction;
            const pendingSidebarPanel = this.pendingStorySidebarPanel;
            this.resetAgentSessionForProject(projectId);
            this.storyProjectId = projectId;
            localStorage.setItem('storyProjectId', projectId);
            this.storyProject = selected;
            this.storyShowHiddenEntities = false;
            this.storySelectedEntityId = '';
            this.storyFocusedEntityId = '';
            this.storyCurrentChapterId = '';
            this.storyChapterDraft = { note_path: '', title: '', status: 'planned' };
            this.storyWorkflow = {
                kind: 'direction',
                instruction: '',
                busy: false,
                error: '',
                deliveryPreview: null,
                deliveries: [],
                deliveryFormat: 'markdown',
                deliveryTitle: ''
            };
            this.storySemanticAnalysis = null;
            this.storySemanticError = '';
            this.storySemanticFoundReferences = [];
            this.storyModelTestResult = null;
            this.storyRagResults = [];
            this.storyJobs = [];
            this.storySelectedJobId = '';
            this.storySelectedJob = null;
            this.storyJobEvents = [];
            this.storyAudits = [];
            this.storyActiveAudit = null;
            this.storyReviewCommitResult = null;
            this.storyBackupResult = null;
            this.storyRestoreResult = null;
            this.storyFacts = [];
            this.storyThreads = [];
            this.storyGraph = { nodes: [], edges: [] };
            this.storyUnifiedGraph = { project_id: '', view: 'unified', nodes: [], edges: [] };
            this.storyUnifiedGraphError = '';
            this.storyContextBundle = null;
            this.storySearchResults = [];
            this.cancelEditingStoryRelationship();
            this.clearProjectDocumentState();
            await this.loadStoryState(true);
            await this.refreshProjectWorkspace();
            this.storyWorkspaceView = 'overview';
            this.storyPendingCreateAction = '';
            if (pendingAction === 'chapter') await this.createChapterNote();
            if (pendingSidebarPanel) {
                this.pendingStorySidebarPanel = '';
                await this.openStorySidebarPanel(pendingSidebarPanel);
            }
            if (pendingProjectAction) await this.resumePendingProjectAction(pendingProjectAction);
        },

        async createStoryProject() {
            if (this.storyProjectClaimId) {
                return this.claimStoryProject();
            }
            const draft = this.storyNewProjectDraft;
            if (!draft.project_id.trim() || !draft.name.trim()) {
                this.storyError = this.storyLabel('required_project_id_name');
                return;
            }
            try {
                const pendingAction = this.storyPendingCreateAction;
                const pendingProjectAction = this.pendingProjectAction;
                const pendingSidebarPanel = this.pendingStorySidebarPanel;
                const project = await this.storyRequest('projects', {
                    method: 'POST',
                    body: JSON.stringify({
                        project_id: draft.project_id.trim(),
                        name: draft.name.trim(),
                        description: draft.description.trim()
                    })
                });
                this.storyProjects = [...this.storyProjects, project]
                    .sort((a, b) => a.name.localeCompare(b.name));
                this.storyNewProjectDraft = { project_id: '', name: '', description: '' };
                this.resetAgentSessionForProject(project.id);
                this.storyProjectId = project.id;
                this.storyProject = project;
                this.storyShowHiddenEntities = false;
                localStorage.setItem('storyProjectId', project.id);
                this.clearProjectDocumentState();
                await this.loadStoryState();
                await this.refreshProjectWorkspace();
                this.storyWorkspaceView = 'overview';
                this.storyPendingCreateAction = '';
                this.pendingProjectAction = '';
                this.pendingStorySidebarPanel = '';
                this.storyError = '';
                this.toast(this.storyLabel('project_created'), { type: 'success' });
                if (pendingAction === 'chapter') await this.createChapterNote();
                if (pendingSidebarPanel) await this.openStorySidebarPanel(pendingSidebarPanel);
                if (pendingProjectAction) await this.resumePendingProjectAction(pendingProjectAction);
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_create_project');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        toggleStoryContext() {
            this.storyContextOpen = !this.storyContextOpen;
            localStorage.setItem('storyContextOpen', String(this.storyContextOpen));
            if (this.storyContextOpen && window.innerWidth <= 768 && this.mobileSidebarOpen) {
                this.mobileSidebarOpen = false;
            }
        },

        storyEditorHasChapter() {
            return Boolean(this.currentNote && this.storyCurrentChapter());
        },

        toggleStoryEditorContext() {
            if (!this.storyEditorHasChapter()) {
                this.toggleStoryContext();
                return;
            }
            this.storyEditorContextOpen = !this.storyEditorContextOpen;
            if (this.storyEditorContextOpen) {
                this.storyContextOpen = false;
                this.setLocalPreference('storyContextOpen', false);
            }
        },

        closeStoryEditorContext() {
            this.storyEditorContextOpen = false;
        },

        closeStoryContext() {
            this.storyContextOpen = false;
            localStorage.setItem('storyContextOpen', 'false');
        },

        openStoryProjectCreator(pendingAction = '') {
            this.closeDropdown();
            this.storyProjectClaimId = '';
            this.storyNewProjectDraft = { project_id: '', name: '', description: '' };
            if (!pendingAction) this.pendingProjectAction = '';
            if (pendingAction === 'chapter') {
                this.storyPendingCreateAction = pendingAction;
            } else if (['note', 'folder', 'template', 'drawing'].includes(pendingAction)) {
                this.pendingProjectAction = pendingAction;
            }
            this.storyWorkspaceView = 'project-setup';
            this.storyWorkspaceOpen = true;
            this.storyContextOpen = true;
        },

        openStoryProjectClaimCreator(projectId) {
            const unclaimed = this.storyUnclaimedProjects.find(project => project.id === projectId);
            if (!unclaimed) return;
            this.closeDropdown();
            this.storyProjectClaimId = projectId;
            this.storyNewProjectDraft = { project_id: projectId, name: '', description: '' };
            this.storyWorkspaceView = 'project-setup';
            this.storyWorkspaceOpen = true;
            this.storyContextOpen = true;
        },

        async claimStoryProject() {
            const claimId = this.storyProjectClaimId;
            const draft = this.storyNewProjectDraft;
            if (!claimId || !draft.name.trim()) {
                this.storyError = this.storyLabel('required_project_name');
                return;
            }
            try {
                const project = await this.storyRequest(`projects/${encodeURIComponent(claimId)}/claim`, {
                    method: 'POST',
                    body: JSON.stringify({
                        name: draft.name.trim(),
                        description: draft.description.trim()
                    })
                });
                this.storyProjects = [...this.storyProjects, project]
                    .sort((a, b) => a.name.localeCompare(b.name));
                this.storyUnclaimedProjects = this.storyUnclaimedProjects
                    .filter(item => item.id !== claimId);
                this.storyProjectClaimId = '';
                this.storyNewProjectDraft = { project_id: '', name: '', description: '' };
                await this.openStoryProject(project.id);
                this.toast(this.storyLabel('project_claimed'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_claim_project');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        requireProjectForDocumentAction(action = '') {
            if (this.storyProjectReady()) return true;
            this.openStoryProjectCreator(action);
            this.toast(this.storyLabel('project_required'), { type: 'warning' });
            return false;
        },

        async resumePendingProjectAction(action = this.pendingProjectAction) {
            this.pendingProjectAction = '';
            switch (action) {
                case 'note':
                    return this.createNote();
                case 'folder':
                    return this.createFolder();
                case 'template':
                    return this.openTemplateModal();
                case 'drawing':
                    return this.createNewDrawing();
                case 'chapter':
                    return this.createChapterNote();
                default:
                    return undefined;
            }
        },

        storySidebarPanelName(module) {
            return `story-${module}`;
        },

        storyEntryDocument(module) {
            return {
                world: '世界.md',
                entities: '人物.md',
                relations: '关系.md',
                threads: '故事线.md'
            }[module] || '';
        },

        storyRuleModuleForPath(path) {
            return ['world', 'entities', 'relations', 'threads']
                .find(module => this.storyEntryDocument(module) === path) || '';
        },

        storyRuleDocument(module) {
            return this.storyRuleDocuments?.documents?.[module] || {
                module,
                path: this.storyEntryDocument(module),
                exists: false,
                valid: true,
                status: 'missing',
                entries: [],
                rules: [],
                entry_count: 0,
                errors: [],
                warnings: []
            };
        },

        storyRuleEntries(module) {
            const document = this.storyRuleDocument(module);
            return Array.isArray(document.entries) ? document.entries : [];
        },

        storyRuleCount(module) {
            return Number(this.storyRuleDocument(module).entry_count || this.storyRuleEntries(module).length || 0);
        },

        storyRuleStatusLabel(module) {
            const document = this.storyRuleDocument(module);
            if (this.storyRuleLoading) return this.t('common.loading');
            if (document.status === 'invalid') return this.storyLabel('rule_document_invalid');
            if (!document.exists) return this.storyLabel('rule_document_missing');
            if (document.status === 'empty' || this.storyRuleCount(module) === 0) {
                return this.storyLabel('rule_document_empty');
            }
            return this.storyLabel('rule_document_ready');
        },

        storyRuleStatusStyle(module) {
            const document = this.storyRuleDocument(module);
            if (this.storyRuleLoading || !document.exists) {
                return 'color: var(--text-tertiary);';
            }
            if (document.status === 'invalid') {
                return 'color: var(--error, #b91c1c);';
            }
            if (document.status === 'empty' || this.storyRuleCount(module) === 0) {
                return 'color: var(--warning, #b45309);';
            }
            return 'color: var(--success, #15803d);';
        },

        async ensureStoryEntry(module) {
            if (!this.storyProjectReady()) {
                throw new Error(this.storyLabel('project_required'));
            }
            return this.storyRequest('scaffold', {
                method: 'POST',
                body: JSON.stringify({ module })
            });
        },

        async openStoryEntryDocument(module) {
            const path = this.storyEntryDocument(module);
            if (!path) return false;
            if (!this.storyProjectReady()) {
                this.pendingStorySidebarPanel = module;
                if (this.appInitializing) return false;
                this.openStoryProjectCreator();
                return false;
            }
            this.storySidebarBusy = true;
            this.storySidebarError = '';
            try {
                const result = await this.ensureStoryEntry(module);
                await this.loadNotes({ silent: true });
                await this.loadNote(result.path || path);
                await this.loadStoryRules();
                return true;
            } catch (error) {
                this.storySidebarError = error.message || this.storyLabel('error_story_entry');
                this.toast(this.storySidebarError, { type: 'error' });
                return false;
            } finally {
                this.storySidebarBusy = false;
            }
        },

        async openStorySidebarPanel(module) {
            const allowed = ['world', 'entities', 'relations', 'threads', 'rag', 'graph'];
            if (!allowed.includes(module)) return false;
            const panelName = this.storySidebarPanelName(module);
            this.storySidebarPanel = module;
            this.storySidebarError = '';
            this.storyWorkspaceOpen = false;
            this.storyContextOpen = false;
            if (this.activePanel !== panelName || this.sidebarPanelCollapsed) {
                this.openSidebarPanel(panelName);
            } else {
                this.activePanel = panelName;
            }
            if (!this.storyProjectReady()) {
                this.pendingStorySidebarPanel = module;
                this.openStoryProjectCreator();
                return false;
            }
            if (this.storyEntryDocument(module)) {
                const opened = await this.openStoryEntryDocument(module);
                if (opened && ['entities', 'relations', 'threads'].includes(module)) {
                    await this.loadStoryData();
                }
                return opened;
            }
            if (module === 'rag') {
                try {
                    await this.loadStoryRagSettings();
                } catch (error) {
                    this.storySidebarError = error.message || this.storyLabel('error_load_tools');
                }
            }
            if (module === 'graph') {
                await this.loadStoryKnowledgeGraph('unified');
            }
            return true;
        },

        async resumePendingStorySidebarPanel() {
            const module = this.pendingStorySidebarPanel;
            if (!module) return false;
            this.pendingStorySidebarPanel = '';
            return this.openStorySidebarPanel(module);
        },

        focusStoryChapterCreator() {
            this.storyWorkspaceView = 'overview';
            this.storyWorkspaceOpen = true;
            this.storyContextOpen = true;
            this.$nextTick(() => {
                const section = document.getElementById('story-chapters');
                if (section) section.scrollIntoView({ block: 'start', behavior: 'smooth' });
                const title = document.getElementById('story-chapter-title');
                if (title) title.focus();
            });
        },

        focusStoryRelationshipCreator() {
            this.storyWorkspaceView = 'overview';
            this.storyWorkspaceOpen = true;
            this.storyContextOpen = true;
            this.setLocalPreference('storyContextOpen', true);
            this.$nextTick(() => {
                const section = document.getElementById('story-context-relationships');
                if (section) {
                    section.open = true;
                    section.scrollIntoView({ block: 'start', behavior: 'smooth' });
                }
                const firstField = section?.querySelector('story-entity-picker input, select, button');
                if (firstField) firstField.focus();
            });
        },

        openStoryChapterCreator() {
            // Keep old callers compatible while using the single Files-panel
            // chapter flow. A chapter is a Markdown document plus its Story
            // metadata, never a second editor surface.
            return this.createChapterNote();
        },

        // Chapters are Markdown documents in the current project's visible
        // file tree. Reuse the active folder context so a folder-level + menu
        // creates the chapter beside the author's other documents; when there
        // is no folder context, the project root remains the fallback.
        createChapterNote() {
            if (!this.storyProjectReady()) {
                this.openStoryProjectCreator('chapter');
                return false;
            }
            return this.openCreateNameModal('chapter', this.inferredNewItemTargetFolder());
        },

        storyTaskDockCount() {
            const activeJobs = this.storyJobs.filter(job => ['queued', 'running', 'failed', 'outcome_unknown'].includes(job.status)).length;
            return this.storyProposals.length + this.storyDiagnostics.length + activeJobs;
        },

        storyTaskDockStatsItems() {
            const stats = this.noteStats;
            if (!stats) return [];
            const items = [
                { key: 'words', label: this.t('stats.words'), value: stats.words.toLocaleString() },
                { key: 'characters', label: this.t('stats.characters'), value: stats.characters.toLocaleString() },
                { key: 'reading-time', label: this.t('stats.reading_time_label'), value: this.t('stats.reading_time', { minutes: stats.reading_time_minutes }) },
                { key: 'lines', label: this.t('stats.lines'), value: stats.lines.toLocaleString() },
                { key: 'sentences', label: this.t('stats.sentences'), value: stats.sentences.toLocaleString() },
                { key: 'lists', label: this.t('stats.lists'), value: stats.list_items.toLocaleString() },
                { key: 'tables', label: this.t('stats.tables'), value: stats.tables.toLocaleString() },
            ];
            if (stats.links > 0) {
                items.push({
                    key: 'links',
                    label: this.t('stats.links', { count: '' }).trim(),
                    value: `${stats.links} (${stats.internal_links} ${this.t('stats.internal')})`,
                });
            }
            if (stats.headings?.total > 0) {
                items.push({
                    key: 'headings',
                    label: this.t('stats.headings'),
                    value: `${stats.headings.total} ${this.t('stats.heading_levels', { h1: stats.headings.h1, h2: stats.headings.h2 })}`,
                });
            }
            if (stats.code_blocks > 0) {
                items.push({ key: 'code-blocks', label: this.t('stats.code_blocks'), value: stats.code_blocks.toLocaleString() });
            }
            if (stats.tasks?.total > 0) {
                items.push({
                    key: 'tasks',
                    label: this.t('stats.tasks'),
                    value: `${stats.tasks.completed}/${stats.tasks.total} ${this.t('stats.task_progress', {
                        completed: stats.tasks.completed,
                        total: stats.tasks.total,
                        rate: stats.tasks.completion_rate,
                    })}`,
                });
            }
            if (stats.images > 0) {
                items.push({ key: 'images', label: this.t('stats.images'), value: stats.images.toLocaleString() });
            }
            return items;
        },

        storyTaskDockHeadline() {
            const chapter = this.storyCurrentChapter();
            if (!chapter) return this.storyLabel('task_dock_project_hint');
            const agentLabel = this.storyAgentWorkspaceLabel();
            if (agentLabel) return agentLabel;
            return this.storyLabel('task_dock_chapter_hint', { title: chapter.title });
        },

        storyEditorDirty() {
            if (!this.currentNote) return false;
            const lastRevision = this.undoHistory[this.undoHistory.length - 1];
            return Boolean(
                this.hasPendingHistoryChanges
                || (lastRevision && lastRevision.content !== this.noteContent)
            );
        },

        toggleStoryTaskDock(mode = null) {
            if (mode) this.storyTaskDockMode = mode;
            this.storyTaskDockOpen = !this.storyTaskDockOpen;
            this.persistStoryTaskDock();
        },

        toggleStoryBottomStatus() {
            const nextOpen = !(this.storyTaskDockOpen || this.statsExpanded);
            this.storyTaskDockMode = 'summary';
            this.storyTaskDockOpen = nextOpen;
            this.statsExpanded = nextOpen && Boolean(this.statsPluginEnabled && this.currentNote && this.noteStats);
            this.persistStoryTaskDock();
        },

        openStoryTaskDock(mode = 'summary') {
            this.storyTaskDockMode = 'summary';
            this.storyTaskDockOpen = true;
            this.persistStoryTaskDock();
        },

        persistStoryTaskDock() {
            localStorage.setItem('storyTaskDockOpen', String(this.storyTaskDockOpen));
        },

        openStoryWorkspace() {
            if (!this.storyProjectReady()) {
                if (this.appInitializing) {
                    this._storyWorkspaceOpenAfterInit = true;
                    return;
                }
                this.openStoryProjectCreator();
                return;
            }
            // The Settings-style shell is shared with the story overview, but
            // only one main workspace may be active at a time. The resource
            // rail remains visible while the story canvas expands like Settings.
            this.activePanel = 'files';
            this.storyEditorContextOpen = false;
            this.storyWorkspaceView = 'overview';
            this.storyWorkspaceOpen = true;
            this.storyContextOpen = false;
            this.storyTaskDockOpen = false;
        },

        agentProjectId() {
            return this.storyProjectId || 'default';
        },

        waitForAppReady() {
            if (!this.appInitializing) return Promise.resolve();
            if (!this._appReadyPromise) {
                this._appReadyPromise = new Promise(resolve => {
                    this._appReadyResolve = resolve;
                });
            }
            return this._appReadyPromise;
        },

        stopAgentStream(status = 'idle') {
            this._agentStreamGeneration += 1;
            if (this.agentStreamAbort) this.agentStreamAbort.abort();
            this.agentStreamAbort = null;
            this.agentStreamTurnId = '';
            this.agentStreamSessionId = '';
            this.agentStreamProjectId = '';
            this.agentStreamRetryCount = 0;
            this.agentStreamStatus = status;
            this._agentStreamPromise = null;
        },

        resetAgentSessionForProject(projectId) {
            const nextProjectId = String(projectId || '');
            const activeProject = this.agentSession?.project_id || this.agentStreamProjectId || '';
            const currentProject = this.storyProjectId || '';
            if (!nextProjectId && !activeProject && !currentProject && !this.agentSession && !this._agentSessionPromise) return;
            if (nextProjectId && currentProject === nextProjectId && (!activeProject || activeProject === nextProjectId)) return;
            this._agentProjectGeneration += 1;
            if (this._agentSessionAbort) this._agentSessionAbort.abort();
            this._agentSessionAbort = null;
            this.stopAgentStream();
            this.agentSession = null;
            this.agentSessions = [];
            this.agentSessionChoice = '';
            this.agentMemory = { project_id: nextProjectId, agent: null, short_term: null, memories: [], candidates: [] };
            this.agentMemoryBusy = false;
            this.agentAuthorizationMode = 'ask';
            this._agentOptimisticTurns = [];
            this.agentExpandedActivities = {};
            this.agentCollapsedTurns = {};
            this.agentMessagesPinnedToLatest = true;
            this.agentOperations = {};
            this.agentTimeline = { session: null, turns: [], events: [], last_sequence: 0 };
            this.agentPendingAnswer = '';
            this.agentPendingAnswers = {};
            this.agentInteractionOutcomes = {};
            this.agentBusy = false;
            this.agentSessionBusy = false;
            this.agentSessionSwitchBusy = false;
            this._agentSessionPromise = null;
            this.agentError = '';
        },

        agentSessionStorageKey(projectId = this.agentProjectId()) {
            return `storyide.agent.v2.session.${projectId}`;
        },

        agentContextPayload() {
            let selection = '';
            try {
                selection = String(window.getSelection?.()?.toString?.() || '').trim().slice(0, 4000);
            } catch (_) {
                selection = '';
            }
            const chapter = typeof this.storyCurrentChapter === 'function' ? this.storyCurrentChapter() : null;
            return {
                note_path: this.currentNote || null,
                note_name: this.currentNoteName || null,
                chapter_id: this.storyCurrentChapterId || chapter?.id || null,
                chapter_title: chapter?.title || this.currentNoteName || null,
                selection: selection || null,
                entity_context: this.storyAgentEntityContext(),
            };
        },

        agentCurrentChapterId() {
            const context = this.agentContextPayload();
            return context.chapter_id || null;
        },

        async agentRequest(path, options = {}, requestedProjectId = this.agentProjectId()) {
            const projectId = requestedProjectId || this.agentProjectId();
            const separator = path.includes('?') ? '&' : '?';
            const url = `/api/agent/${path}${separator}project_id=${encodeURIComponent(projectId)}`;
            const request = {
                headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
                ...options,
            };
            if (request.body && typeof request.body !== 'string') {
                request.body = JSON.stringify(request.body);
            }
            const response = await fetch(url, request);
            let payload = null;
            try {
                payload = await response.json();
            } catch (_) {
                payload = null;
            }
            if (!response.ok) {
                const detail = payload?.detail;
                const error = new Error(typeof detail === 'object'
                    ? (detail.message || detail.code || `Agent request failed (${response.status})`)
                    : (detail || `Agent request failed (${response.status})`));
                error.status = response.status;
                error.code = typeof detail === 'object' ? detail.code : undefined;
                throw error;
            }
            return payload;
        },

        agentMergeTimeline(payload) {
            const projectId = this.agentProjectId();
            const incomingProjectId = payload?.session?.project_id || '';
            if (incomingProjectId && incomingProjectId !== projectId) return this.agentTimeline;
            if (this.agentSession?.project_id && this.agentSession.project_id !== projectId) {
                return this.agentTimeline;
            }
            const serverTurns = Array.isArray(payload?.turns) ? payload.turns : [];
            const serverRequestIds = new Set(serverTurns.map(turn => turn.request_id).filter(Boolean));
            const optimistic = this._agentOptimisticTurns.filter(turn => !serverRequestIds.has(turn.request_id));
            const turnMap = new Map();
            for (const turn of this.agentTimeline?.turns || []) {
                if (turn?.id) turnMap.set(turn.id, turn);
            }
            for (const turn of serverTurns) {
                if (!turn?.id) continue;
                const previous = turnMap.get(turn.id);
                const incomingPending = turn.pending_interaction;
                const previousPending = previous?.pending_interaction;
                const incomingItems = Array.isArray(incomingPending?.items) ? incomingPending.items : [];
                const previousItems = Array.isArray(previousPending?.items) ? previousPending.items : [];
                const pendingInteraction = incomingPending
                    && previousPending
                    && incomingItems.length === 0
                    && previousItems.length > 0
                    ? { ...incomingPending, items: previousItems }
                    : incomingPending;
                turnMap.set(turn.id, {
                    ...previous,
                    ...turn,
                    pending_interaction: pendingInteraction,
                });
            }
            for (const turn of optimistic) {
                if (turn?.id) turnMap.set(turn.id, turn);
            }
            const eventMap = new Map();
            for (const event of this.agentTimeline?.events || []) {
                if (event?.sequence) eventMap.set(Number(event.sequence), event);
            }
            for (const event of payload?.events || []) {
                if (event?.sequence) eventMap.set(Number(event.sequence), event);
            }
            // Older successful turns could be finalized with an empty
            // assistant_text even though the completion event already
            // carried the answer.  Project that durable event back into the
            // view so a reload does not hide a response that was produced.
            const hydratedTurns = [...turnMap.values()].map(turn => {
                if (String(turn?.assistant_text || '').trim()) return turn;
                const completion = [...eventMap.values()]
                    .filter(event => event?.turn_id === turn?.id && event?.type === 'assistant_message_completed')
                    .sort((a, b) => Number(a.sequence) - Number(b.sequence))
                    .at(-1);
                const answer = String(completion?.payload?.text || '');
                return answer ? { ...turn, assistant_text: answer } : turn;
            });
            const turns = hydratedTurns
                .sort((a, b) => String(a.created_at || a.id || '').localeCompare(String(b.created_at || b.id || '')))
                .slice(-CONFIG.AGENT_MAX_TURNS);
            const events = [...eventMap.values()]
                .sort((a, b) => Number(a.sequence) - Number(b.sequence))
                .slice(-CONFIG.AGENT_MAX_EVENTS);
            this.agentTimeline = {
                session: payload?.session || this.agentSession || null,
                turns,
                events,
                last_sequence: Math.max(
                    Number(this.agentTimeline?.last_sequence || 0),
                    Number(payload?.last_sequence || 0),
                    Number(events.at(-1)?.sequence || 0),
                ),
                has_more: Boolean(payload?.has_more),
                next_cursor: Number(payload?.next_cursor || payload?.last_sequence || 0),
            };
            this.agentSession = this.agentTimeline.session || this.agentSession;
            this.agentSessionChoice = this.agentSession?.id || '';
            if (this.agentSession?.authorization_mode) {
                this.agentAuthorizationMode = this.agentSession.authorization_mode;
            }
            if (this.agentSession?.id) {
                const hasSession = this.agentSessions.some(item => item.id === this.agentSession.id);
                this.agentSessions = hasSession
                    ? this.agentSessions.map(item => item.id === this.agentSession.id ? this.agentSession : item)
                    : [...this.agentSessions, this.agentSession];
            }
            this.$nextTick?.(() => this.agentScrollToEnd());
            return this.agentTimeline;
        },

        agentSessionLabel(session) {
            if (!session?.id) return this.storyLabel('agent_session_unknown');
            const title = String(session.title || '').trim();
            if (title) return title.slice(0, 48);
            const chapter = String(session.chapter_id || '').trim();
            if (chapter) return `${chapter} · ${String(session.id).slice(-6)}`;
            return `${this.storyLabel('agent_session')} · ${String(session.id).slice(-8)}`;
        },

        agentSessionOptions() {
            const options = [...(this.agentSessions || [])];
            if (this.agentSession?.id && !options.some(item => item.id === this.agentSession.id)) {
                options.unshift(this.agentSession);
            }
            return options;
        },

        async loadAgentSessions(options = {}) {
            const projectId = options.projectId || this.agentProjectId();
            const generation = options.generation ?? this._agentProjectGeneration;
            if (projectId !== this.agentProjectId() || generation !== this._agentProjectGeneration) return [];
            const payload = await this.agentRequest('sessions', {}, projectId);
            if (projectId !== this.agentProjectId() || generation !== this._agentProjectGeneration) return [];
            this.agentSessions = Array.isArray(payload?.sessions) ? payload.sessions : [];
            if (this.agentSession?.id) {
                const hasSession = this.agentSessions.some(item => item.id === this.agentSession.id);
                this.agentSessions = hasSession
                    ? this.agentSessions.map(item => item.id === this.agentSession.id ? this.agentSession : item)
                    : [this.agentSession, ...this.agentSessions];
            }
            return this.agentSessions;
        },

        async loadAgentMemory(options = {}) {
            const projectId = options.projectId || this.agentProjectId();
            const generation = options.generation ?? this._agentProjectGeneration;
            if (projectId !== this.agentProjectId() || generation !== this._agentProjectGeneration) return null;
            this.agentMemoryBusy = true;
            try {
                const payload = await this.agentRequest('memory?limit=8', {}, projectId);
                if (projectId !== this.agentProjectId() || generation !== this._agentProjectGeneration) return null;
                this.agentMemory = {
                    project_id: payload?.project_id || projectId,
                    agent: payload?.agent || null,
                    short_term: payload?.short_term || null,
                    memories: Array.isArray(payload?.memories) ? payload.memories : [],
                    candidates: Array.isArray(payload?.candidates) ? payload.candidates : [],
                };
                return this.agentMemory;
            } catch (_) {
                if (projectId === this.agentProjectId() && generation === this._agentProjectGeneration) {
                    this.agentMemory = { project_id: projectId, agent: null, short_term: null, memories: [], candidates: [] };
                }
                return null;
            } finally {
                if (projectId === this.agentProjectId() && generation === this._agentProjectGeneration) {
                    this.agentMemoryBusy = false;
                }
            }
        },

        agentMemoryStatusLabel() {
            const payload = this.agentMemory || {};
            if (this.agentMemoryBusy && !payload.agent) return this.storyLabel('agent_memory_loading');
            if (!payload.agent) return this.storyLabel('agent_memory_unavailable');
            const shortTerm = payload.short_term?.status === 'empty'
                ? this.storyLabel('agent_memory_empty')
                : this.storyLabel('agent_memory_ready');
            const identity = String(payload.agent.name || '').trim().slice(0, 48);
            const identityLabel = identity ? ` · ${identity}` : '';
            const longTermCount = Array.isArray(payload.memories) ? payload.memories.length : 0;
            const candidateCount = Array.isArray(payload.candidates) ? payload.candidates.length : 0;
            const longTerm = this.storyLabel('agent_memory_long_term_count', { count: longTermCount });
            const candidates = candidateCount
                ? ` · ${this.storyLabel('agent_memory_candidate_count', { count: candidateCount })}`
                : '';
            return `${this.storyLabel('agent_memory_label')}${identityLabel} · ${shortTerm} · ${longTerm}${candidates}`;
        },

        agentProposalIsCanonMutation(proposal) {
            return new Set([
                'entity_create', 'entity_update', 'entity_delete',
                'relationship_create', 'relationship_update', 'relationship_delete',
                'fact_create', 'fact_update', 'fact_delete',
                'thread_create', 'thread_update', 'thread_delete',
            ]).has(String(proposal?.kind || '').trim());
        },

        agentProposalActionLabel(proposal) {
            if (proposal?.status === 'accepted' && this.agentProposalIsCanonMutation(proposal)) {
                return this.storyLabel('agent_review_apply_confirmed');
            }
            return this.agentProposalIsCanonMutation(proposal)
                ? this.storyLabel('agent_review_confirm_and_apply')
                : this.storyLabel('keep_candidate');
        },

        agentProposalStatusLabel(proposal) {
            return proposal?.status === 'accepted' && this.agentProposalIsCanonMutation(proposal)
                ? this.storyLabel('agent_review_confirmed_status')
                : proposal?.status === 'accepted'
                    ? this.storyLabel('agent_review_staged_status')
                : this.storyLabel('agent_review_pending_status');
        },

        agentProposalSummary(proposal) {
            const payload = proposal?.payload && typeof proposal.payload === 'object'
                ? proposal.payload
                : {};
            const primary = [
                proposal?.commit_message,
                payload.summary,
                payload.description,
                payload.title,
                payload.replacement,
                payload.object_value,
                payload.notes,
            ].map(value => String(value || '').trim()).find(Boolean);
            const parts = [payload.name, payload.action]
                .map(value => String(value || '').trim())
                .filter(Boolean);
            const summary = primary || parts.join(' · ');
            const beforeName = String(proposal?.before?.name || '').trim();
            const afterName = String(proposal?.after?.name || '').trim();
            const fallback = [payload.action, beforeName && afterName ? `${beforeName} → ${afterName}` : (afterName || beforeName)]
                .filter(Boolean)
                .join(' · ');
            return (summary || fallback || String(proposal?.kind || this.storyLabel('agent_review_proposal'))).slice(0, 240);
        },

        agentProposalMeta(proposal) {
            return [
                proposal?.source_revision && `${this.storyLabel('agent_review_revision')} ${proposal.source_revision}`,
                proposal?.created_at,
            ].filter(Boolean).join(' · ');
        },

        async loadAgentTimeline(after = 0, options = {}) {
            const sessionId = options.sessionId || this.agentSession?.id;
            const projectId = options.projectId || this.agentProjectId();
            const generation = options.generation ?? this._agentProjectGeneration;
            if (!sessionId || projectId !== this.agentProjectId() || generation !== this._agentProjectGeneration) return null;
            let cursor = Math.max(0, Number(after) || 0);
            let payload = await this.agentRequest(
                `sessions/${encodeURIComponent(sessionId)}?after=${cursor}&limit=${CONFIG.AGENT_TIMELINE_PAGE_SIZE}`,
                {},
                projectId,
            );
            if (this.agentProjectId() !== projectId || generation !== this._agentProjectGeneration || this.agentSession?.id && this.agentSession.id !== sessionId) return null;
            let merged = this.agentMergeTimeline(payload);
            let pages = 1;
            while (
                payload?.has_more
                && pages < CONFIG.AGENT_MAX_TIMELINE_PAGES
                && Number(payload?.next_cursor || 0) > cursor
            ) {
                cursor = Number(payload.next_cursor);
                payload = await this.agentRequest(
                    `sessions/${encodeURIComponent(sessionId)}?after=${cursor}&limit=${CONFIG.AGENT_TIMELINE_PAGE_SIZE}`,
                    {},
                    projectId,
                );
                if (this.agentProjectId() !== projectId || generation !== this._agentProjectGeneration || this.agentSession?.id && this.agentSession.id !== sessionId) return null;
                merged = this.agentMergeTimeline(payload);
                pages += 1;
            }
            return merged;
        },

        async ensureAgentSession({ fresh = false } = {}) {
            if (this.agentSessionBusy && this._agentSessionPromise) return this._agentSessionPromise;
            const projectId = this.agentProjectId();
            if (this.agentSession?.project_id && this.agentSession.project_id !== projectId) {
                this.resetAgentSessionForProject(projectId);
            }
            const generation = this._agentProjectGeneration;
            const isCurrent = () => this._agentProjectGeneration === generation && this.agentProjectId() === projectId;
            this.agentSessionBusy = true;
            const controller = new AbortController();
            this._agentSessionAbort = controller;
            const task = (async () => {
                if (fresh) {
                    if (!isCurrent()) return null;
                    this.stopAgentStream();
                    localStorage.removeItem(this.agentSessionStorageKey(projectId));
                    this.agentSession = null;
                    this.agentSessionChoice = '';
                    this._agentOptimisticTurns = [];
                    this.agentExpandedActivities = {};
                    this.agentCollapsedTurns = {};
                    this.agentMessagesPinnedToLatest = true;
                    this.agentOperations = {};
                    this.agentTimeline = { session: null, turns: [], events: [], last_sequence: 0 };
                }
                if (!isCurrent()) return null;
                const storedId = localStorage.getItem(this.agentSessionStorageKey(projectId));
                if (!fresh && storedId && !this.agentSession) {
                    try {
                        const payload = await this.agentRequest(`sessions/${encodeURIComponent(storedId)}`, { signal: controller.signal }, projectId);
                        if (!isCurrent()) return null;
                        if (payload?.session?.id === storedId && payload?.session?.project_id === projectId) {
                            this.agentSession = payload.session;
                            this.agentTimeline = { session: payload.session, turns: [], events: [], last_sequence: 0 };
                            this.agentMergeTimeline({ session: payload.session, turns: [], events: [], last_sequence: 0 });
                            await this.loadAgentTimeline(0, { sessionId: storedId, projectId, generation });
                        }
                    } catch (_) {
                        if (!isCurrent()) return null;
                        localStorage.removeItem(this.agentSessionStorageKey(projectId));
                    }
                }
                if (!isCurrent()) return null;
                if (!fresh && !this.agentSession) {
                    const sessions = await this.loadAgentSessions({ projectId, generation });
                    if (!isCurrent()) return null;
                    const existing = sessions[0] || null;
                    if (existing?.id) {
                        localStorage.setItem(this.agentSessionStorageKey(projectId), existing.id);
                        const payload = await this.agentRequest(`sessions/${encodeURIComponent(existing.id)}`, { signal: controller.signal }, projectId);
                        if (!isCurrent()) return null;
                        if (payload?.session?.project_id === projectId) {
                            this.agentSession = payload.session;
                            this.agentTimeline = { session: payload.session, turns: [], events: [], last_sequence: 0 };
                            this.agentMergeTimeline({ session: payload.session, turns: [], events: [], last_sequence: 0 });
                            await this.loadAgentTimeline(0, { sessionId: existing.id, projectId, generation });
                        }
                    }
                }
                if (!isCurrent()) return null;
                if (!this.agentSession) {
                    const created = await this.agentRequest('sessions', {
                        method: 'POST',
                        signal: controller.signal,
                        body: {
                            chapter_id: this.agentCurrentChapterId(),
                            context: this.agentContextPayload(),
                            title: this.currentNoteName || this.storyCurrentChapter()?.title || '',
                            authorization_mode: this.agentAuthorizationMode || 'ask',
                        },
                    }, projectId);
                    if (!isCurrent() || created?.project_id !== projectId) return null;
                    this.agentSession = created;
                    localStorage.setItem(this.agentSessionStorageKey(projectId), created.id);
                    this.agentMergeTimeline({ session: created, turns: [], events: [], last_sequence: 0 });
                }
                if (!isCurrent()) return null;
                if (!this.agentSessions.length) await this.loadAgentSessions({ projectId, generation });
                if (!isCurrent()) return null;
                return this.agentSession;
            })();
            this._agentSessionPromise = task;
            try {
                return await task;
            } finally {
                if (this._agentSessionPromise === task) {
                    this._agentSessionPromise = null;
                    this.agentSessionBusy = false;
                    this._agentSessionAbort = null;
                }
            }
        },

        agentAuthorizationModeHint() {
            const hints = {
                ask: this.storyLabel('agent_authorization_ask_hint'),
                auto: this.storyLabel('agent_authorization_auto_hint'),
                full: this.storyLabel('agent_authorization_full_hint'),
            };
            return hints[this.agentAuthorizationMode] || hints.ask;
        },

        async changeAgentAuthorizationMode(mode) {
            const next = ['ask', 'auto', 'full'].includes(String(mode || '')) ? String(mode) : 'ask';
            if (!this.agentSession?.id) return;
            // x-model updates agentAuthorizationMode before Alpine dispatches
            // this handler. Compare with the persisted session value instead
            // of the already-updated local value, otherwise every real change
            // returns early and the PATCH is never sent.
            const persisted = ['ask', 'auto', 'full'].includes(String(this.agentSession.authorization_mode || ''))
                ? this.agentSession.authorization_mode
                : 'ask';
            const previous = persisted;
            if (next === previous) {
                this.agentAuthorizationMode = previous;
                return;
            }
            this.agentAuthorizationMode = next;
            try {
                const updated = await this.agentRequest(
                    `sessions/${encodeURIComponent(this.agentSession.id)}/authorization`,
                    { method: 'PATCH', body: { authorization_mode: next } },
                );
                this.agentSession = { ...this.agentSession, ...updated, authorization_mode: next };
                this.agentTimeline = { ...this.agentTimeline, session: this.agentSession };
                this.agentSessions = (this.agentSessions || []).map(item => item.id === this.agentSession.id
                    ? { ...item, authorization_mode: next }
                    : item);
            } catch (error) {
                this.agentAuthorizationMode = previous;
                this.agentError = error.message || this.storyLabel('agent_authorization_change_failed');
            }
        },

        async openAgentPanel() {
            this.agentOpen = true;
            this.agentClock = Date.now();
            this.agentError = '';
            try {
                // The Agent is reachable while the shell is still booting, but
                // its project-scoped session must not resolve against the
                // temporary compatibility project before the catalog and
                // workspace boundary are ready. Waiting on the existing app
                // readiness promise prevents an initial session timeline from
                // being discarded by the late project initialization pass.
                await this.waitForAppReady();
                await this.ensureAgentSession();
                // The panel is reachable from every workspace, including a
                // fresh page that has not opened Settings yet. Load the
                // redacted provider snapshot so its status line is truthful.
                try {
                    await this.loadStoryModelSettings();
                } catch (_) {
                    // A settings read must not make an otherwise recoverable
                    // Agent session unavailable; keep the safe offline label.
                }
                await this.loadAgentMemory({ generation: this._agentProjectGeneration });
                const active = this.agentActiveTurn();
                if (active && active.status !== 'waiting_user' && !String(active.id || '').startsWith('local_')) {
                    this.consumeAgentStream(active.id, this.agentTimeline.last_sequence);
                }
            } catch (error) {
                this.agentError = error.message || this.storyLabel('agent_load_failed');
            }
            this.$nextTick?.(() => document.getElementById('agent-input')?.focus());
        },

        closeAgentPanel() {
            this.agentOpen = false;
            this.stopAgentStream();
            this.$nextTick?.(() => document.getElementById('agent-toggle')?.focus());
        },

        async newAgentSession() {
            if (this.agentBusy || this.agentHasActiveTurn()) return;
            try {
                this.stopAgentStream();
                await this.ensureAgentSession({ fresh: true });
                this.agentDraft = '';
                this.agentError = '';
            } catch (error) {
                this.agentError = error.message || this.storyLabel('agent_load_failed');
            }
        },

        async switchAgentSession(sessionId) {
            const targetId = String(sessionId || '').trim();
            if (!targetId || targetId === this.agentSession?.id || this.agentBusy || this.agentHasActiveTurn() || this.agentSessionSwitchBusy) return;
            const projectId = this.agentProjectId();
            const generation = this._agentProjectGeneration;
            this.agentSessionSwitchBusy = true;
            this.agentSessionBusy = true;
            this.stopAgentStream();
            try {
                const payload = await this.agentRequest(`sessions/${encodeURIComponent(targetId)}`, {}, projectId);
                if (generation !== this._agentProjectGeneration || projectId !== this.agentProjectId()) return;
                if (payload?.session?.id !== targetId || payload?.session?.project_id !== projectId) throw new Error(this.storyLabel('agent_load_failed'));
                this.agentSession = payload.session;
                localStorage.setItem(this.agentSessionStorageKey(projectId), targetId);
                this._agentOptimisticTurns = [];
                this.agentExpandedActivities = {};
                this.agentCollapsedTurns = {};
                this.agentMessagesPinnedToLatest = true;
                this.agentOperations = {};
                this.agentTimeline = { session: null, turns: [], events: [], last_sequence: 0 };
                this.agentMergeTimeline({ session: payload.session, turns: [], events: [], last_sequence: 0 });
                await this.loadAgentTimeline(0, { sessionId: targetId, projectId, generation });
                this.agentError = '';
                const active = this.agentActiveTurn();
                if (active && active.status !== 'waiting_user' && !String(active.id || '').startsWith('local_')) {
                    this.consumeAgentStream(active.id, this.agentTimeline.last_sequence);
                }
            } catch (error) {
                if (generation !== this._agentProjectGeneration || projectId !== this.agentProjectId()) return;
                this.agentSessionChoice = this.agentSession?.id || '';
                this.agentError = error.message || this.storyLabel('agent_load_failed');
            } finally {
                if (generation === this._agentProjectGeneration) {
                    this.agentSessionBusy = false;
                    this.agentSessionSwitchBusy = false;
                }
            }
        },

        agentTurnsForRender() {
            return Array.isArray(this.agentTimeline?.turns) ? this.agentTimeline.turns : [];
        },

        agentActiveTurn() {
            return [...this.agentTurnsForRender()].reverse().find(turn => (
                ['submitting', 'queued', 'running', 'waiting_user'].includes(turn.status)
            )) || null;
        },

        agentHasActiveTurn() {
            return Boolean(this.agentActiveTurn());
        },

        agentWorkspaceState() {
            const active = this.agentActiveTurn();
            if (active) {
                const pendingKind = String(active.pending_interaction?.kind || '').toLowerCase();
                if (active.status === 'waiting_user' && pendingKind === 'approval') {
                    return { status: 'waiting_approval', turn: active };
                }
                if (active.status === 'waiting_user') {
                    return { status: 'waiting_answer', turn: active };
                }
                return { status: 'running', turn: active };
            }
            const terminal = [...this.agentTurnsForRender()].reverse().find(turn => (
                ['succeeded', 'failed', 'canceled', 'expired', 'outcome_unknown'].includes(turn.status)
            ));
            if (terminal) return { status: terminal.status, turn: terminal };
            return { status: 'idle', turn: null };
        },

        storyAgentWorkspaceLabel(state = this.agentWorkspaceState()) {
            const key = {
                running: 'task_dock_agent_running',
                waiting_approval: 'task_dock_agent_waiting_approval',
                waiting_answer: 'task_dock_agent_waiting_answer',
                succeeded: 'task_dock_agent_succeeded',
                failed: 'task_dock_agent_failed',
                canceled: 'task_dock_agent_canceled',
                expired: 'task_dock_agent_expired',
                outcome_unknown: 'task_dock_agent_outcome_unknown',
            }[String(state?.status || '')];
            return key ? this.storyLabel(key) : '';
        },

        agentPanelStatusLabel(state = this.agentWorkspaceState()) {
            return this.storyAgentWorkspaceLabel(state) || this.storyLabel('agent_status_ready');
        },

        storyEditorWorkspaceStatus() {
            const state = this.agentWorkspaceState();
            const agentLabel = this.storyAgentWorkspaceLabel(state);
            if (agentLabel) return agentLabel;
            const chapter = this.storyCurrentChapter();
            return chapter?.status ? this.t('story.chapter_status_' + chapter.status) : '';
        },

        storyEditorWorkspaceHint() {
            const state = this.agentWorkspaceState();
            const agentLabel = this.storyAgentWorkspaceLabel(state);
            if (agentLabel) return agentLabel;
            return this.t('story.story_direction_empty');
        },

        agentPendingTurn() {
            return this.agentTurnsForRender().find(turn => turn.status === 'waiting_user' && turn.pending_interaction) || null;
        },

        agentTurnEvents(turnId) {
            return (this.agentTimeline?.events || []).filter(event => event.turn_id === turnId);
        },

        agentTurnActivities(turn) {
            return this.agentTurnEvents(turn?.id).filter(event => ![
                'assistant_message_delta',
                'assistant_message_completed',
            ].includes(event.type));
        },

        agentInteractionItems(turn) {
            const items = turn?.pending_interaction?.items;
            if (!Array.isArray(items)) return [];
            return items.filter(item => item && (item.interaction_id || item.tool_call_id));
        },

        agentInteractionKey(item) {
            return String(item?.interaction_id || item?.tool_call_id || '');
        },

        agentInteractionKind(turn, item) {
            return String(item?.kind || turn?.pending_interaction?.kind || 'question');
        },

        agentInteractionIsStoryDirection(turn, item) {
            const metadata = item?.metadata && typeof item.metadata === 'object' ? item.metadata : {};
            return metadata.kind === 'story_direction'
                || ['ask_story_direction', 'draw_cards'].includes(item?.tool_name);
        },

        agentInteractionRole(turn) {
            const kinds = new Set(this.agentInteractionItems(turn).map(item => this.agentInteractionKind(turn, item)));
            if (kinds.size === 1 && kinds.has('approval')) return 'approval';
            if (kinds.size === 1 && kinds.has('question')) return 'question';
            return 'interaction';
        },

        agentInteractionCopy(turn) {
            const role = this.agentInteractionRole(turn);
            if (role === 'approval') {
                const item = this.agentInteractionItems(turn)[0];
                return this.agentApprovalPreview(item).canonical
                    ? this.storyLabel('agent_canon_write_copy')
                    : this.storyLabel('agent_approval_copy');
            }
            if (role === 'question') {
                const item = this.agentInteractionItems(turn)[0];
                return this.agentInteractionIsStoryDirection(turn, item)
                    ? this.storyLabel('agent_story_direction_copy')
                    : this.storyLabel('agent_question_copy');
            }
            return '请逐项处理下面的作者确认。';
        },

        agentQuestionArgs(item) {
            const args = item?.args;
            const metadata = item?.metadata;
            const safeArgs = args && typeof args === 'object' && !Array.isArray(args) ? args : {};
            const safeMetadata = metadata && typeof metadata === 'object' && !Array.isArray(metadata) ? metadata : {};
            return {
                ...safeMetadata,
                ...safeArgs,
                question: safeArgs.question || safeMetadata.question || '',
                options: Array.isArray(safeArgs.options) ? safeArgs.options : (safeMetadata.options || []),
            };
        },

        agentQuestionFor(item) {
            const args = this.agentQuestionArgs(item);
            const question = String(args.question || '').trim();
            return question || this.storyLabel('agent_question_fallback');
        },

        agentQuestionOptions(item) {
            const args = this.agentQuestionArgs(item);
            const values = Array.isArray(args.options) ? args.options : [];
            return values.map((option, index) => {
                if (option && typeof option === 'object') {
                    const label = String(option.label ?? option.title ?? option.value ?? '').trim();
                    const value = String(option.value ?? label).trim();
                    return label && value ? { key: `${index}-${value}`, label, value } : null;
                }
                const value = String(option ?? '').trim();
                return value ? { key: `${index}-${value}`, label: value, value } : null;
            }).filter(Boolean).slice(0, 8);
        },

        async submitAgentQuestionOption(turn, item, option) {
            const value = String(option?.value || option?.label || '').trim();
            if (!value) return;
            const key = this.agentInteractionKey(item);
            this.agentPendingAnswers = { ...(this.agentPendingAnswers || {}), [key]: value };
            await this.resolveAgentInteraction(turn, null, item);
        },

        agentPendingAnswerFor(item) {
            return String(this.agentPendingAnswers?.[this.agentInteractionKey(item)] || '');
        },

        agentInteractionStatus(item) {
            const key = this.agentInteractionKey(item);
            return this.agentInteractionOutcomes?.[key] || String(item?.status || '');
        },

        agentTurnOperations(turn) {
            return Array.isArray(this.agentOperations?.[turn?.id]) ? this.agentOperations[turn.id] : [];
        },

        async loadAgentOperations(turn, force = false) {
            if (!turn?.id || !this.agentSession?.id || (this.agentOperations?.[turn.id] && !force)) {
                return this.agentTurnOperations(turn);
            }
            try {
                const payload = await this.agentRequest(
                    `sessions/${encodeURIComponent(this.agentSession.id)}/turns/${encodeURIComponent(turn.id)}/operations`,
                    {},
                );
                this.agentOperations = {
                    ...(this.agentOperations || {}),
                    [turn.id]: Array.isArray(payload?.operations) ? payload.operations : [],
                };
            } catch (_) {
                this.agentOperations = { ...(this.agentOperations || {}), [turn.id]: [] };
            }
            return this.agentTurnOperations(turn);
        },

        async reconcileAgentOperation(turn, operation, decision) {
            if (!turn?.id || !operation?.operation_id || !this.agentSession?.id) return;
            try {
                this.agentBusy = true;
                await this.agentRequest(
                    `sessions/${encodeURIComponent(this.agentSession.id)}/turns/${encodeURIComponent(turn.id)}/operations/${encodeURIComponent(operation.operation_id)}/reconcile`,
                    { method: 'POST', body: { decision } },
                );
                await this.loadAgentOperations(turn, true);
                await this.loadAgentTimeline(this.agentTimeline.last_sequence);
            } catch (error) {
                this.agentError = error.message || this.storyLabel('agent_reconcile_failed');
            } finally {
                this.agentBusy = false;
            }
        },

        agentActivityExpanded(turnId) {
            return Boolean(this.agentExpandedActivities[turnId]);
        },

        agentToggleActivity(turnId) {
            this.agentExpandedActivities = {
                ...this.agentExpandedActivities,
                [turnId]: !this.agentActivityExpanded(turnId),
            };
        },

        agentTurnIsTerminal(turn) {
            return ['succeeded', 'failed', 'canceled', 'expired', 'outcome_unknown'].includes(String(turn?.status || ''));
        },

        agentTurnNeedsAnswerNotice(turn) {
            return String(turn?.status || '') === 'succeeded'
                && !String(turn?.assistant_text || '').trim()
                && !String(turn?.error_message || '').trim()
                && !turn?.pending_interaction;
        },

        agentTurnCanCollapse(turn) {
            return Boolean(
                turn?.id
                && this.agentTurnIsTerminal(turn)
                && (
                    String(turn.assistant_text || '').trim()
                    || String(turn.error_message || '').trim()
                    || this.agentTurnActivities(turn).length
                    || turn.pending_interaction
                ),
            );
        },

        agentTurnIsCollapsed(turn) {
            if (!this.agentTurnCanCollapse(turn)) return false;
            if (Object.prototype.hasOwnProperty.call(this.agentCollapsedTurns, turn.id)) {
                return Boolean(this.agentCollapsedTurns[turn.id]);
            }
            const turns = this.agentTurnsForRender();
            return turn.id !== turns.at(-1)?.id;
        },

        agentToggleTurn(turn) {
            if (!this.agentTurnCanCollapse(turn)) return;
            this.agentCollapsedTurns = {
                ...this.agentCollapsedTurns,
                [turn.id]: !this.agentTurnIsCollapsed(turn),
            };
        },

        agentCollapseCompletedTurns() {
            const turns = this.agentTurnsForRender();
            const collapsible = turns.filter(turn => this.agentTurnCanCollapse(turn));
            const latestCompletedId = [...collapsible].at(-1)?.id;
            this.agentCollapsedTurns = {
                ...this.agentCollapsedTurns,
                ...Object.fromEntries(collapsible.map(turn => [turn.id, turn.id !== latestCompletedId])),
            };
        },

        agentStatusLabel(status) {
            const labels = {
                submitting: this.storyLabel('agent_status_submitting'),
                queued: this.storyLabel('agent_status_queued'),
                running: this.storyLabel('agent_status_running'),
                waiting_user: this.storyLabel('agent_status_waiting'),
                succeeded: this.storyLabel('agent_status_succeeded'),
                failed: this.storyLabel('agent_status_failed'),
                canceled: this.storyLabel('agent_status_canceled'),
                expired: this.storyLabel('agent_status_expired'),
                outcome_unknown: this.storyLabel('agent_status_unknown'),
            };
            return labels[status] || status || '';
        },

        agentElapsedDuration(turn) {
            const startedAt = Date.parse(String(turn?.created_at || ''));
            if (!Number.isFinite(startedAt)) return '';
            const elapsedSeconds = Math.max(0, Math.floor((this.agentClock - startedAt) / 1000));
            const minutes = Math.floor(elapsedSeconds / 60);
            const seconds = elapsedSeconds % 60;
            if (String(this.currentLocale || '').toLowerCase().startsWith('zh')) {
                return minutes ? `${minutes}分${seconds}秒` : `${seconds}秒`;
            }
            return minutes ? `${minutes}m ${seconds}s` : `${seconds}s`;
        },

        agentTurnStatusLabel(turn) {
            const base = this.agentStatusLabel(turn?.status);
            if (!['submitting', 'queued', 'running', 'waiting_user'].includes(turn?.status)) return base;
            const duration = this.agentElapsedDuration(turn);
            return duration ? `${base} · ${this.storyLabel('agent_status_elapsed', { duration })}` : base;
        },

        agentModelLabel() {
            const model = this.storyModelSettings?.model || this.storyModelDraft?.model || '';
            const provider = this.storyModelSettings?.provider || this.storyModelDraft?.provider || '';
            return [provider, model].filter(Boolean).join(' · ') || this.storyLabel('agent_model_unconfigured');
        },

        agentEventLabel(event) {
            if (!event) return '';
            const labels = {
                run_queued: this.storyLabel('agent_event_queued'),
                run_started: this.storyLabel('agent_event_started'),
                model_started: this.storyLabel('agent_event_model'),
                execution_plan: this.storyLabel('agent_event_plan'),
                tool_requested: this.storyLabel('agent_event_tool_requested'),
                tool_finished: this.storyLabel('agent_event_tool_finished'),
                tool_failed: this.storyLabel('agent_event_tool_failed'),
                approval_required: this.storyLabel('agent_event_approval'),
                user_question_required: this.storyLabel('agent_event_question'),
                approval_resolved: this.storyLabel('agent_event_approval_resolved'),
                user_question_answered: this.storyLabel('agent_event_question_answered'),
                run_waiting: this.storyLabel('agent_event_waiting'),
                run_finished: this.storyLabel('agent_event_finished'),
                run_failed: this.storyLabel('agent_event_failed'),
                run_canceled: this.storyLabel('agent_event_canceled'),
                run_retry: this.storyLabel('agent_event_retry'),
                run_unknown: this.storyLabel('agent_event_unknown'),
                run_usage: this.storyLabel('agent_event_usage'),
            };
            if (event.type === 'tool_requested' || event.type === 'tool_finished' || event.type === 'tool_failed') {
                const label = event.type === 'tool_finished' && event.status === 'failed'
                    ? labels.tool_failed
                    : labels[event.type];
                return `${label} · ${event.payload?.tool_name || this.storyLabel('agent_tool')}`;
            }
            return labels[event.type] || event.type;
        },

        agentEventDetail(event) {
            if (!event) return '';
            const payload = event.payload || {};
            if (event.type === 'tool_requested') return this.agentFormatValue(payload.args);
            if (event.type === 'tool_finished' || event.type === 'tool_failed') {
                return this.agentFormatValue(payload.error ?? payload.result);
            }
            if (event.type === 'run_usage') {
                return [
                    payload.requests ? `${payload.requests} req` : '',
                    payload.tool_calls ? `${payload.tool_calls} tools` : '',
                    payload.total_tokens ? `${payload.total_tokens} tokens` : '',
                    payload.duration_ms ? `${payload.duration_ms} ms` : '',
                ].filter(Boolean).join(' · ');
            }
            if (event.type === 'execution_plan') {
                return (payload.steps || []).join(' → ') || payload.reason || '';
            }
            if (event.type === 'run_failed' || event.type === 'run_unknown') return payload.message || payload.code || '';
            return '';
        },

        agentFormatValue(value) {
            if (value === null || value === undefined || value === '') return '';
            try {
                const serialized = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
                return String(serialized).slice(0, 1600);
            } catch (_) {
                return String(value).slice(0, 1600);
            }
        },

        agentInteractionLabel(turn) {
            const pending = turn?.pending_interaction;
            if (!pending) return '';
            const firstItem = this.agentInteractionItems(turn)[0];
            return this.agentInteractionRole(turn) === 'approval'
                ? (this.agentApprovalPreview(firstItem).canonical
                    ? this.storyLabel('agent_canon_write_title')
                    : this.storyLabel('agent_approval_title'))
                : this.agentInteractionRole(turn) === 'question'
                    ? this.agentInteractionIsStoryDirection(turn, firstItem)
                        ? this.storyLabel('agent_story_direction_title')
                        : this.storyLabel('agent_question_title')
                    : '需要作者处理';
        },

        agentApprovalPreview(item) {
            return item?.preview && typeof item.preview === 'object' ? item.preview : {};
        },

        agentApprovalPreviewHasChanges(item) {
            const preview = this.agentApprovalPreview(item);
            return Boolean(
                preview.before !== undefined
                || preview.after !== undefined
                || (Array.isArray(preview.changed_fields) && preview.changed_fields.length)
            );
        },

        agentApprovalChangedFields(item) {
            const fields = this.agentApprovalPreview(item).changed_fields;
            return Array.isArray(fields) ? fields.filter(Boolean).map(String).join(' · ') : '';
        },

        agentRiskLabel(risk) {
            const labels = {
                low: this.storyLabel('agent_risk_low'),
                medium: this.storyLabel('agent_risk_medium'),
                high: this.storyLabel('agent_risk_high'),
            };
            return labels[String(risk || '').toLowerCase()] || this.storyLabel('agent_risk_unknown');
        },

        agentMessageHtml(text) {
            const value = String(text || '');
            if (!value) return '';
            try {
                const plainText = this.escapeHtml(value).replace(/\n/g, '<br>');
                if (!window.DOMPurify?.sanitize) return plainText;
                const rendered = window.marked?.parse ? window.marked.parse(value) : plainText;
                return window.DOMPurify.sanitize(rendered);
            } catch (_) {
                return this.escapeHtml(value).replace(/\n/g, '<br>');
            }
        },

        agentUpdateMessageScrollPosition() {
            const container = document.getElementById('agent-messages');
            if (!container) return;
            this.agentMessagesPinnedToLatest = container.scrollHeight - container.scrollTop - container.clientHeight <= 48;
        },

        agentScrollToEnd(force = false) {
            const container = document.getElementById('agent-messages');
            if (!container || (!force && !this.agentMessagesPinnedToLatest)) return;
            container.scrollTop = container.scrollHeight;
            this.agentMessagesPinnedToLatest = true;
        },

        agentJumpToLatest() {
            this.agentScrollToEnd(true);
        },

        agentSendOnKeydown(event) {
            if (event.isComposing) return;
            if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                this.sendAgentMessage();
            }
        },

        async sendAgentMessage() {
            const content = String(this.agentDraft || '').trim();
            if (!content || this.agentPendingTurn() || this.agentHasActiveTurn()) return;
            const requestProjectId = this.agentProjectId();
            const requestId = `agent_request_${Date.now()}_${++this._agentRequestSeq}`;
            const optimistic = {
                id: `local_${requestId}`,
                request_id: requestId,
                prompt: content,
                status: 'submitting',
                assistant_text: '',
                pending_interaction: null,
                error_code: null,
                error_message: '',
                created_at: new Date().toISOString(),
            };
            this._agentOptimisticTurns.push(optimistic);
            this.agentTimeline.turns = [...this.agentTurnsForRender(), optimistic].slice(-CONFIG.AGENT_MAX_TURNS);
            this.agentDraft = '';
            this.agentBusy = true;
            this.agentError = '';
            this.$nextTick?.(() => this.agentScrollToEnd(true));
            try {
                await this.ensureAgentSession();
                if (this.agentProjectId() !== requestProjectId || !this.agentSession?.id) return;
                const requestSessionId = this.agentSession.id;
                const payload = await this.agentRequest(`sessions/${encodeURIComponent(requestSessionId)}/messages`, {
                    method: 'POST',
                    body: {
                        request_id: requestId,
                        content,
                        chapter_id: this.agentCurrentChapterId(),
                        context: this.agentContextPayload(),
                    },
                }, requestProjectId);
                if (this.agentProjectId() !== requestProjectId || this.agentSession?.id !== requestSessionId) return;
                const turn = payload?.turn;
                this._agentOptimisticTurns = this._agentOptimisticTurns.filter(item => item.request_id !== requestId);
                if (turn) {
                    this.agentTimeline.turns = this.agentTurnsForRender()
                        .map(item => item.id === optimistic.id ? turn : item)
                        .slice(-CONFIG.AGENT_MAX_TURNS);
                    if (!this.agentTimeline.turns.some(item => item.id === turn.id)) {
                        this.agentTimeline.turns = [...this.agentTimeline.turns, turn].slice(-CONFIG.AGENT_MAX_TURNS);
                    }
                    this.consumeAgentStream(turn.id, this.agentTimeline.last_sequence);
                }
            } catch (error) {
                if (this.agentProjectId() !== requestProjectId) return;
                this._agentOptimisticTurns = this._agentOptimisticTurns.filter(item => item.request_id !== requestId);
                this.agentTimeline.turns = this.agentTurnsForRender().map(item => item.id === optimistic.id
                    ? { ...item, status: 'failed', error_code: 'send_failed', error_message: error.message || this.storyLabel('agent_send_failed') }
                    : item);
                this.agentBusy = false;
                this.agentError = error.message || this.storyLabel('agent_send_failed');
            }
        },

        agentStreamStatusLabel() {
            const labels = {
                idle: '',
                connecting: this.storyLabel('agent_stream_connecting'),
                connected: this.storyLabel('agent_stream_connected'),
                reconnecting: this.storyLabel('agent_stream_reconnecting'),
            };
            return labels[this.agentStreamStatus] || '';
        },

        applyAgentEvent(event, streamContext = null) {
            if (!event || !event.sequence) return;
            if (event.type === 'heartbeat') return;
            if (streamContext && (
                streamContext.generation !== this._agentStreamGeneration
                || streamContext.sessionId !== this.agentSession?.id
                || streamContext.projectId !== this.agentProjectId()
            )) return;
            if (Number(event.sequence) <= Number(this.agentTimeline.last_sequence || 0)) return;
            this.agentTimeline.last_sequence = Number(event.sequence);
            this.agentTimeline.events = [...(this.agentTimeline.events || []), event]
                .sort((a, b) => Number(a.sequence) - Number(b.sequence))
                .slice(-CONFIG.AGENT_MAX_EVENTS);
            const turnId = event.turn_id;
            let turn = this.agentTurnsForRender().find(item => item.id === turnId);
            if (!turn) {
                turn = {
                    id: turnId,
                    request_id: '',
                    prompt: '',
                    status: event.status,
                    assistant_text: '',
                    pending_interaction: null,
                    error_code: null,
                    error_message: '',
                };
                this.agentTimeline.turns = [...this.agentTurnsForRender(), turn];
            }
            const next = { ...turn, status: event.status || turn.status };
            if (event.type === 'assistant_message_delta') {
                next.assistant_text = `${turn.assistant_text || ''}${event.payload?.text_delta || ''}`;
            } else if (event.type === 'assistant_message_completed') {
                next.assistant_text = String(event.payload?.text || '');
            } else if (event.type === 'run_failed') {
                next.error_code = event.payload?.code || 'agent_failed';
                next.error_message = event.payload?.message || this.storyLabel('agent_failed');
                if (!next.assistant_text && event.payload?.partial_text) {
                    next.assistant_text = String(event.payload.partial_text);
                }
                next.pending_interaction = null;
            } else if (event.type === 'run_canceled') {
                next.error_code = 'canceled';
                next.error_message = event.payload?.message || this.storyLabel('agent_status_canceled');
                next.pending_interaction = null;
            } else if (event.type === 'run_expired') {
                next.error_code = 'interaction_expired';
                next.error_message = event.payload?.message || this.storyLabel('agent_status_expired');
                next.pending_interaction = null;
            } else if (event.type === 'run_retry') {
                next.error_code = null;
                next.error_message = '';
                next.assistant_text = '';
                next.pending_interaction = null;
            } else if (event.type === 'run_finished') {
                next.pending_interaction = null;
            } else if (event.type === 'run_waiting') {
                next.pending_interaction = next.pending_interaction || { kind: event.payload?.kind || 'approval', items: [] };
            }
            this.agentTimeline.turns = this.agentTurnsForRender().map(item => item.id === turnId ? next : item);
            if (['succeeded', 'failed', 'canceled', 'expired', 'outcome_unknown'].includes(next.status)) this.agentBusy = false;
            if (next.status === 'waiting_user') this.agentBusy = false;
            this.$nextTick?.(() => this.agentScrollToEnd());
            if (event.type === 'run_waiting') {
                this.loadAgentTimeline(this.agentTimeline.last_sequence, {
                    generation: this._agentProjectGeneration,
                    }).catch(() => {});
            }
            if (event.type === 'run_finished') {
                this.loadAgentMemory({ generation: this._agentProjectGeneration }).catch(() => {});
            }
        },

        async consumeAgentStream(turnId, after = 0) {
            const sessionId = this.agentSession?.id;
            const projectId = this.agentProjectId();
            if (!sessionId) return;
            if (
                this.agentStreamAbort
                && this.agentStreamSessionId === sessionId
                && this.agentStreamProjectId === projectId
                && this._agentStreamPromise
            ) return this._agentStreamPromise;

            this.stopAgentStream();
            const generation = this._agentStreamGeneration;
            const controller = new AbortController();
            this.agentStreamAbort = controller;
            this.agentStreamSessionId = sessionId;
            this.agentStreamProjectId = projectId;
            this.agentStreamTurnId = turnId || '';
            let cursor = Math.max(0, Number(after) || 0);

            const wait = (delay) => new Promise(resolve => window.setTimeout(resolve, delay));
            const consume = async () => {
                let failures = 0;
                try {
                    while (
                        this._agentStreamGeneration === generation
                        && !controller.signal.aborted
                        && this.agentSession?.id === sessionId
                        && this.agentProjectId() === projectId
                    ) {
                        try {
                            this.agentStreamStatus = failures ? 'reconnecting' : 'connecting';
                            const streamUrl = `/api/agent/sessions/${encodeURIComponent(sessionId)}/events/stream?project_id=${encodeURIComponent(projectId)}&after=${cursor}`;
                            const response = await fetch(streamUrl, {
                                headers: { Accept: 'text/event-stream' },
                                signal: controller.signal,
                            });
                            if (!response.ok) throw new Error(`Agent stream failed (${response.status})`);
                            if (!response.body) throw new Error('Agent stream is unavailable');
                            const reader = response.body.getReader();
                            const decoder = new TextDecoder();
                            let buffer = '';
                            let eventName = '';
                            let eventData = [];
                            let gapFrom = null;
                            const deferredEvents = [];
                            let reachedInteractionBoundary = false;
                            const flush = () => {
                                if (!eventData.length) {
                                    eventName = '';
                                    return;
                                }
                                try {
                                    const payload = JSON.parse(eventData.join('\n'));
                                    const event = { ...payload, type: payload.type || eventName };
                                    const sequence = Number(event.sequence) || 0;
                                    if (sequence > cursor + 1) {
                                        gapFrom = gapFrom ?? cursor;
                                        if (event.type !== 'heartbeat') deferredEvents.push(event);
                                        eventName = '';
                                        eventData = [];
                                        return;
                                    }
                                    cursor = Math.max(cursor, sequence);
                                    if (event.type === 'heartbeat') {
                                        this.agentStreamStatus = 'connected';
                                    } else {
                                        if (event.status === 'waiting_user' || ['approval_required', 'user_question_required', 'run_waiting'].includes(event.type)) {
                                            reachedInteractionBoundary = true;
                                        }
                                        this.applyAgentEvent(event, { generation, sessionId, projectId });
                                        this.agentStreamStatus = 'connected';
                                    }
                                } catch (_) {
                                    // Durable replay remains authoritative for a
                                    // malformed frame; the next reconnect uses
                                    // the last valid cursor.
                                }
                                eventName = '';
                                eventData = [];
                            };
                            while (true) {
                                const { value, done } = await reader.read();
                                buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
                                const lines = buffer.split(/\r?\n/);
                                buffer = lines.pop() || '';
                                for (const line of lines) {
                                    if (!line) flush();
                                    else if (line.startsWith('event:')) eventName = line.slice(6).trim();
                                    else if (line.startsWith('data:')) eventData.push(line.slice(5).trimStart());
                                }
                                if (done) {
                                    if (buffer) {
                                        if (buffer.startsWith('data:')) eventData.push(buffer.slice(5).trimStart());
                                        else if (buffer.startsWith('event:')) eventName = buffer.slice(6).trim();
                                    }
                                    flush();
                                    break;
                                }
                            }
                            if (this._agentStreamGeneration !== generation) return;
                            if (gapFrom !== null) {
                                await this.loadAgentTimeline(gapFrom, {
                                    sessionId,
                                    projectId,
                                    generation,
                                });
                                for (const event of deferredEvents) {
                                    this.applyAgentEvent(event, { generation, sessionId, projectId });
                                }
                                cursor = Math.max(cursor, Number(this.agentTimeline.last_sequence || 0));
                            }
                            await this.loadAgentTimeline(cursor, {
                                sessionId,
                                projectId,
                                generation,
                            });
                            // A completed SSE response can end exactly at an
                            // author interaction boundary. Keep the durable
                            // waiting state visible and let the approval /
                            // answer action start the next stream; do not
                            // reconnect into a later terminal fixture while
                            // the author has not responded yet.
                            if (reachedInteractionBoundary || this.agentActiveTurn()?.status === 'waiting_user') {
                                this.agentStreamStatus = 'idle';
                                return;
                            }
                            failures = 0;
                            this.agentStreamRetryCount = 0;
                            if (!this.agentActiveTurn()) {
                                this.agentStreamStatus = 'idle';
                                return;
                            }
                            throw new Error(this.storyLabel('agent_stream_failed'));
                        } catch (error) {
                            if (error?.name === 'AbortError' || this._agentStreamGeneration !== generation) return;
                            if (!this.agentActiveTurn()) {
                                this.agentStreamStatus = 'idle';
                                return;
                            }
                            failures += 1;
                            this.agentStreamRetryCount = failures;
                            this.agentStreamStatus = 'reconnecting';
                            this.agentError = '';
                            await wait(Math.min(4000, 150 * (2 ** Math.min(failures - 1, 5))));
                        }
                    }
                } finally {
                    if (this.agentStreamAbort === controller) {
                        this.agentStreamAbort = null;
                        this.agentStreamTurnId = '';
                        this.agentStreamSessionId = '';
                        this.agentStreamProjectId = '';
                        this._agentStreamPromise = null;
                        if (this.agentStreamStatus !== 'reconnecting') this.agentStreamStatus = 'idle';
                    }
                }
            };
            this._agentStreamPromise = consume();
            return this._agentStreamPromise;
        },

        async cancelAgentTurn() {
            const turn = this.agentActiveTurn();
            if (!turn || !this.agentSession?.id) return;
            try {
                await this.agentRequest(`sessions/${encodeURIComponent(this.agentSession.id)}/turns/${encodeURIComponent(turn.id)}/cancel`, { method: 'POST' });
                await this.loadAgentTimeline(this.agentTimeline.last_sequence);
            } catch (error) {
                this.agentError = error.message || this.storyLabel('agent_cancel_failed');
            }
        },

        async retryAgentTurn(turn) {
            if (!turn || !this.agentSession?.id || !['failed', 'canceled', 'expired', 'outcome_unknown'].includes(turn.status)) return;
            try {
                this.agentBusy = true;
                this.agentError = '';
                const retried = await this.agentRequest(`sessions/${encodeURIComponent(this.agentSession.id)}/turns/${encodeURIComponent(turn.id)}/retry`, {
                    method: 'POST',
                });
                await this.loadAgentTimeline(this.agentTimeline.last_sequence);
                if (retried?.id) {
                    await this.consumeAgentStream(retried.id, this.agentTimeline.last_sequence);
                }
            } catch (error) {
                this.agentBusy = false;
                this.agentError = error.message || this.storyLabel('agent_retry_failed');
            }
        },

        restoreAgentDraft(turn) {
            if (!turn?.prompt) return;
            this.agentDraft = turn.prompt;
            this.$nextTick?.(() => document.getElementById('agent-input')?.focus());
        },

        async resolveAgentInteraction(turn, approved = null, item = null) {
            if (!turn || !this.agentSession?.id || !turn.pending_interaction) return;
            const selected = item || this.agentInteractionItems(turn)[0];
            if (!selected) return;
            const key = this.agentInteractionKey(selected);
            const kind = this.agentInteractionKind(turn, selected);
            const answer = this.agentPendingAnswerFor(selected).trim();
            if (kind === 'question' && !answer) return;
            try {
                this.agentBusy = true;
                const body = {
                    interaction_id: selected.interaction_id || undefined,
                    tool_call_id: selected.tool_call_id || undefined,
                    version: Number(selected.version || turn.pending_interaction.version || 1),
                    ...(kind === 'approval' ? { approved: Boolean(approved) } : { answer }),
                };
                await this.agentRequest(`sessions/${encodeURIComponent(this.agentSession.id)}/turns/${encodeURIComponent(turn.id)}/interaction`, {
                    method: 'POST',
                    body,
                });
                this.agentPendingAnswer = '';
                const answers = { ...(this.agentPendingAnswers || {}) };
                delete answers[key];
                this.agentPendingAnswers = answers;
                const outcomes = { ...(this.agentInteractionOutcomes || {}) };
                delete outcomes[key];
                this.agentInteractionOutcomes = outcomes;
                await this.loadAgentTimeline(this.agentTimeline.last_sequence);
                await this.consumeAgentStream(turn.id, this.agentTimeline.last_sequence);
            } catch (error) {
                this.agentBusy = false;
                this.agentInteractionOutcomes = {
                    ...(this.agentInteractionOutcomes || {}),
                    [key]: error?.status === 410 ? 'expired' : error?.status === 409 ? 'stale' : 'error',
                };
                this.agentError = error.message || this.storyLabel('agent_interaction_failed');
            }
        },

        async openStoryDelivery() {
            if (!this.storyProjectReady()) {
                this.openStoryProjectCreator();
                return;
            }
            this.storyWorkspaceView = 'delivery';
            this.storyWorkspaceOpen = true;
            this.storyEditorContextOpen = false;
            this.storyContextOpen = true;
            this.storyTaskDockOpen = false;
            this.storyTaskDockMode = 'summary';
            this.storyWorkflow.deliveryTitle = this.storyProject.name || '';
            await Promise.all([this.previewStoryDelivery(), this.loadStoryDeliveries()]);
        },

        async loadStoryDeliveries() {
            try {
                const result = await this.storyRequest('deliveries?limit=20');
                this.storyWorkflow.deliveries = result?.deliveries || [];
            } catch (error) {
                this.storyWorkflow.error = error.message || this.storyLabel('delivery_preview_error');
            }
        },

        async previewStoryDelivery() {
            try {
                this.storyWorkflow.deliveryPreview = await this.storyRequest(`deliveries/preview?format=${encodeURIComponent(this.storyWorkflow.deliveryFormat)}`);
                this.storyWorkflow.error = '';
            } catch (error) {
                this.storyWorkflow.error = error.message || this.storyLabel('delivery_preview_error');
            }
        },

        async createStoryDelivery() {
            const preview = this.storyWorkflow.deliveryPreview;
            if (!preview || preview.status !== 'ready' || this.storyWorkflow.busy) return;
            this.storyWorkflow.busy = true;
            try {
                const artifact = await this.storyRequest('deliveries', {
                    method: 'POST',
                    body: JSON.stringify({ format: this.storyWorkflow.deliveryFormat, title: this.storyWorkflow.deliveryTitle })
                });
                this.storyWorkflow.deliveries = [artifact, ...(this.storyWorkflow.deliveries || [])];
                this.toast(this.storyLabel('delivery_created'), { type: 'success' });
            } catch (error) {
                this.storyWorkflow.error = error.message || this.storyLabel('delivery_create_error');
            } finally {
                this.storyWorkflow.busy = false;
            }
        },

        closeStoryWorkspace() {
            this.storyWorkspaceOpen = false;
            this.storyWorkspaceView = this.storyProjectReady() ? 'overview' : 'project-setup';
            this.storyPendingCreateAction = '';
            this.pendingProjectAction = '';
            this.storyProjectClaimId = '';
            // The expanded context rail belongs to the document workspace;
            // story overview starts clean, then restores the document context
            // when the author returns to writing.
            this.storyContextOpen = true;
        },

        normalizeStoryToolView(view = 'jobs') {
            // `ai` was the pre-Agent-first model settings tab and `review`
            // was the retired second canon gate. Keep old callers safe while
            // making the task queue the canonical tools landing surface;
            // provider/model settings live in Settings and canon writes live
            // in the Agent authorization flow.
            const legacyView = String(view || '').trim().toLowerCase();
            if (legacyView === 'ai') return 'jobs';
            if (legacyView === 'review') return 'jobs';
            return ['rag', 'jobs', 'backup', 'data'].includes(legacyView)
                ? legacyView
                : 'jobs';
        },

        async openStoryTools(view = 'jobs') {
            if (!this.storyProjectReady()) {
                this.openStoryProjectCreator();
                return;
            }
            const normalizedView = this.normalizeStoryToolView(view);
            this.storyToolView = normalizedView;
            this.storyWorkspaceView = 'tools';
            this.storyWorkspaceOpen = true;
            this.storyEditorContextOpen = false;
            this.storyContextOpen = true;
            await this.loadStoryToolView(normalizedView);
        },

        async loadStoryToolView(view = this.storyToolView) {
            if (!this.storyProjectReady()) return;
            const normalizedView = this.normalizeStoryToolView(view);
            this.storyToolView = normalizedView;
            this.storyError = '';
            try {
                if (normalizedView === 'rag') await this.loadStoryRagSettings();
                if (normalizedView === 'jobs') await this.loadStoryJobs();
                if (normalizedView === 'data') await this.loadStoryData();
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_load_tools');
            }
        },

        // Keep a single entry point for callers that want to open or refresh
        // the independent Story tool surface without knowing its tab names.
        async loadStoryTools(view = this.storyToolView) {
            return this.loadStoryToolView(view);
        },

        async loadStoryModelSettings() {
            const result = await this.globalStoryRequest('model-settings');
            this.storyModelSettings = result || this.storyModelSettings;
            this.storyModelDraft = {
                provider: result?.provider || 'offline',
                base_url: result?.base_url || '',
                model: result?.model || '',
                api_key: '',
                clear_api_key: false,
                timeout_seconds: result?.timeout_seconds || 30,
                reasoning_effort: result?.reasoning_effort || 'none',
                context_window_override: result?.context_window_source === 'manual'
                    ? String(result?.context_window || '')
                    : '',
                _provider: result?.provider || 'offline',
                _model: result?.model || ''
            };
            return result;
        },

        async loadStoryAgenticRagSettings() {
            const result = await this.globalStoryRequest('agentic-rag-settings');
            this.storyAgenticRagSettings = result || this.storyAgenticRagSettings;
            this.storyAgenticRagDraft = {
                enabled: result?.enabled === true,
                provider: result?.provider || 'offline',
                base_url: result?.base_url || '',
                model: result?.model || '',
                api_key: '',
                clear_api_key: false,
                timeout_seconds: result?.timeout_seconds || 15,
                context_window: result?.context_window ? String(result.context_window) : '',
                max_output_tokens: result?.max_output_tokens ? String(result.max_output_tokens) : '',
                context_window_source: result?.context_window_source || '',
                context_window_override: result?.context_window_source === 'manual'
                    ? String(result?.context_window || '')
                    : '',
                _provider: result?.provider || 'offline',
                _model: result?.model || '',
            };
            return result;
        },

        async loadStoryEmbeddingSettings() {
            const result = await this.globalStoryRequest('embedding-settings');
            this.storyEmbeddingSettings = result || this.storyEmbeddingSettings;
            this.storyEmbeddingDraft = {
                provider: result?.provider || 'builtin-local',
                base_url: result?.base_url || '',
                model: result?.model || 'storyide-local-hash-384',
                api_key: '',
                clear_api_key: false,
                timeout_seconds: result?.timeout_seconds || 30
            };
            return result;
        },

        async loadStoryRerankerSettings() {
            const result = await this.globalStoryRequest('reranker-settings');
            this.storyRerankerSettings = result || this.storyRerankerSettings;
            this.storyRerankerDraft = {
                provider: result?.provider || 'builtin-local',
                base_url: result?.base_url || '',
                model: result?.model || 'storyide-local-reranker-v1',
                api_key: '',
                clear_api_key: false,
                timeout_seconds: result?.timeout_seconds || 30
            };
            return result;
        },

        normalizeStoryEmbeddingDraft() {
            if (this.storyEmbeddingDraft.provider === 'builtin-local') {
                this.storyEmbeddingDraft.base_url = '';
                this.storyEmbeddingDraft.model = 'storyide-local-hash-384';
            }
        },

        async loadStoryRagSettings() {
            const result = await this.globalStoryRequest('rag-settings');
            this.storyRagSettings = result || this.storyRagSettings;
            this.storyRagDraft = {
                enabled: result?.enabled !== false,
                max_results: Number(result?.max_results) || 20,
                include_story_data: result?.include_story_data !== false,
                retrieval_mode: result?.retrieval_mode || 'hybrid',
                lexical_weight: Number(result?.weights?.lexical) || 0.45,
                dense_weight: Number(result?.weights?.dense) || 0.35,
                graph_weight: Number(result?.weights?.graph) || 0.2
            };
            return result;
        },

        async loadSettingsPageConfiguration() {
            const requestSeq = ++this.settingsGlobalConfigRequestSeq;
            this.settingsGlobalConfigLoading = true;
            this.settingsGlobalConfigError = '';
            try {
                const results = await Promise.allSettled([
                    this.loadStoryModelSettings(),
                    this.loadStoryAgenticRagSettings(),
                    this.loadStoryRagSettings(),
                    this.loadStoryEmbeddingSettings(),
                    this.loadStoryRerankerSettings()
                ]);
                const failed = results.find(result => result.status === 'rejected');
                if (failed) throw failed.reason || new Error(this.storyLabel('error_load_tools'));
                const modelResult = results[0];
                const provider = String(modelResult?.value?.provider || '').trim().toLowerCase();
                if (
                    modelResult?.status === 'fulfilled'
                    && modelResult.value?.has_api_key
                    && provider !== 'offline'
                    && provider !== 'fake'
                    && !this.storyModelContextWindow()
                    && !this.storyModelProviderMetadataLoaded(provider)
                ) {
                    // A saved credential makes the model catalog lookup
                    // intentional and lets a reopened settings page recover
                    // the same provider-reported context limit automatically.
                    await this.refreshStoryModels();
                }
                const agenticResult = results[1];
                const agenticProvider = String(agenticResult?.value?.provider || '').trim().toLowerCase();
                if (
                    agenticResult?.status === 'fulfilled'
                    && agenticResult.value?.enabled
                    && agenticResult.value?.has_api_key
                    && agenticProvider !== 'offline'
                    && agenticProvider !== 'fake'
                    && agenticResult.value?.model
                    && !agenticResult.value?.context_window
                    && !Object.prototype.hasOwnProperty.call(this.storyAgenticRagMetadata?.[agenticProvider] || {}, agenticResult.value.model)
                ) {
                    // Agentic RAG has its own catalog lookup. It is deliberately
                    // independent from the main Agent's model discovery and
                    // never changes the primary role settings.
                    await this.refreshStoryAgenticRagModels();
                }
                return true;
            } catch (error) {
                if (requestSeq === this.settingsGlobalConfigRequestSeq) {
                    this.settingsGlobalConfigError = error.message || this.storyLabel('error_load_tools');
                }
                return false;
            } finally {
                if (requestSeq === this.settingsGlobalConfigRequestSeq) {
                    this.settingsGlobalConfigLoading = false;
                }
            }
        },

        async saveStoryRagSettings() {
            if (this.storyRagBusy) return;
            this.storyRagBusy = true;
            try {
                const draft = this.storyRagDraft;
                const maxResults = Math.min(100, Math.max(1, Math.round(Number(draft.max_results) || 20)));
                const result = await this.globalStoryRequest('rag-settings', {
                    method: 'PUT',
                    body: JSON.stringify({
                        enabled: Boolean(draft.enabled),
                        max_results: maxResults,
                        include_story_data: Boolean(draft.include_story_data),
                        retrieval_mode: draft.retrieval_mode === 'lexical' ? 'lexical' : 'hybrid',
                        lexical_weight: Math.max(0, Number(draft.lexical_weight) || 0),
                        dense_weight: Math.max(0, Number(draft.dense_weight) || 0),
                        graph_weight: Math.max(0, Number(draft.graph_weight) || 0)
                    })
                });
                this.storyRagSettings = result;
                this.storyRagDraft = {
                    enabled: result?.enabled !== false,
                    max_results: Number(result?.max_results) || maxResults,
                    include_story_data: result?.include_story_data !== false,
                    retrieval_mode: result?.retrieval_mode || 'hybrid',
                    lexical_weight: Number(result?.weights?.lexical) || 0.45,
                    dense_weight: Number(result?.weights?.dense) || 0.35,
                    graph_weight: Number(result?.weights?.graph) || 0.2
                };
                this.settingsGlobalConfigError = '';
                this.storyError = '';
                this.toast(this.t('settings.rag_settings_saved'), { type: 'success' });
            } catch (error) {
                this.settingsGlobalConfigError = error.message || this.storyLabel('error_load_tools');
                this.storyError = this.settingsGlobalConfigError;
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyRagBusy = false;
            }
        },

        async saveStoryEmbeddingSettings() {
            if (this.storyEmbeddingBusy) return;
            this.storyEmbeddingBusy = true;
            try {
                const draft = this.storyEmbeddingDraft;
                const result = await this.globalStoryRequest('embedding-settings', {
                    method: 'PUT',
                    body: JSON.stringify({
                        provider: draft.provider,
                        base_url: draft.base_url.trim(),
                        model: draft.model.trim(),
                        timeout_seconds: Number(draft.timeout_seconds) || 30,
                        api_key: draft.api_key,
                        clear_api_key: Boolean(draft.clear_api_key)
                    })
                });
                this.storyEmbeddingSettings = result;
                this.storyEmbeddingDraft = {
                    provider: result?.provider || draft.provider,
                    base_url: result?.base_url || '',
                    model: result?.model || (draft.provider === 'builtin-local' ? 'storyide-local-hash-384' : ''),
                    api_key: '',
                    clear_api_key: false,
                    timeout_seconds: result?.timeout_seconds || 30
                };
                this.settingsGlobalConfigError = '';
                this.storyError = '';
                this.toast(this.t('settings.embedding_settings_saved'), { type: 'success' });
            } catch (error) {
                this.settingsGlobalConfigError = error.message || this.storyLabel('error_load_tools');
                this.storyError = this.settingsGlobalConfigError;
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyEmbeddingBusy = false;
            }
        },

        async saveStoryRerankerSettings() {
            if (this.storyRerankerBusy) return;
            this.storyRerankerBusy = true;
            try {
                const draft = this.storyRerankerDraft;
                const result = await this.globalStoryRequest('reranker-settings', {
                    method: 'PUT',
                    body: JSON.stringify({
                        provider: draft.provider,
                        base_url: draft.base_url.trim(),
                        model: draft.model.trim(),
                        timeout_seconds: Number(draft.timeout_seconds) || 30,
                        api_key: draft.api_key,
                        clear_api_key: Boolean(draft.clear_api_key)
                    })
                });
                this.storyRerankerSettings = result;
                this.storyRerankerDraft = {
                    provider: result?.provider || draft.provider,
                    base_url: result?.base_url || '',
                    model: result?.model || (draft.provider === 'builtin-local' ? 'storyide-local-reranker-v1' : ''),
                    api_key: '',
                    clear_api_key: false,
                    timeout_seconds: result?.timeout_seconds || 30
                };
                this.settingsGlobalConfigError = '';
                this.storyError = '';
                this.toast(this.t('settings.reranker_settings_saved'), { type: 'success' });
            } catch (error) {
                this.settingsGlobalConfigError = error.message || this.storyLabel('error_load_tools');
                this.storyError = this.settingsGlobalConfigError;
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyRerankerBusy = false;
            }
        },

        async saveStoryModelSettings() {
            if (this.storyModelBusy) return;
            this.storyModelBusy = true;
            try {
                const draft = this.storyModelDraft;
                const payload = {
                    provider: draft.provider,
                    base_url: draft.base_url.trim(),
                    model: draft.model.trim(),
                    timeout_seconds: Number(draft.timeout_seconds) || 30,
                    reasoning_effort: String(draft.reasoning_effort || 'none').trim().toLowerCase(),
                    clear_api_key: Boolean(draft.clear_api_key),
                    context_window_override: draft.context_window_override.trim()
                        ? Number(draft.context_window_override)
                        : null,
                    clear_context_window_override: !draft.context_window_override.trim()
                        && this.storyModelSettings?.context_window_source === 'manual',
                };
                if (draft.api_key.trim()) payload.api_key = draft.api_key.trim();
                const result = await this.globalStoryRequest('model-settings', {
                    method: 'PUT',
                    body: JSON.stringify(payload)
                });
                this.storyModelSettings = result;
                this.storyModelDraft.api_key = '';
                this.storyModelDraft.clear_api_key = false;
                this.storyModelDraft.reasoning_effort = result?.reasoning_effort || 'none';
                this.storyModelDraft.context_window_override = result?.context_window_source === 'manual'
                    ? String(result?.context_window || '')
                    : '';
                this.storyError = '';
                this.settingsGlobalConfigError = '';
                this.toast(this.storyLabel('model_settings_saved'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_save_model_settings');
                this.settingsGlobalConfigError = this.storyError;
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyModelBusy = false;
            }
        },

        async saveStoryAgenticRagSettings() {
            if (this.storyAgenticRagBusy) return;
            this.storyAgenticRagBusy = true;
            try {
                const draft = this.storyAgenticRagDraft || {};
                const contextOverride = String(draft.context_window_override || '').trim();
                const parsedOverride = contextOverride ? Number(contextOverride) : null;
                const payload = {
                    enabled: Boolean(draft.enabled),
                    provider: String(draft.provider || 'offline').trim().toLowerCase(),
                    base_url: String(draft.base_url || '').trim(),
                    model: String(draft.model || '').trim(),
                    timeout_seconds: Number(draft.timeout_seconds) || 15,
                    clear_api_key: Boolean(draft.clear_api_key),
                    context_window: contextOverride ? null : (Number(draft.context_window) || null),
                    max_output_tokens: Number(draft.max_output_tokens) || null,
                    context_window_source: contextOverride ? 'manual' : (draft.context_window_source || null),
                    context_window_override: parsedOverride,
                    clear_context_window_override: !contextOverride
                        && this.storyAgenticRagSettings?.context_window_source === 'manual',
                };
                if (draft.api_key?.trim()) payload.api_key = draft.api_key.trim();
                const result = await this.globalStoryRequest('agentic-rag-settings', {
                    method: 'PUT',
                    body: JSON.stringify(payload),
                });
                this.storyAgenticRagSettings = result;
                this.storyAgenticRagDraft = {
                    enabled: result?.enabled === true,
                    provider: result?.provider || payload.provider,
                    base_url: result?.base_url || '',
                    model: result?.model || '',
                    api_key: '',
                    clear_api_key: false,
                    timeout_seconds: result?.timeout_seconds || payload.timeout_seconds,
                    context_window: result?.context_window ? String(result.context_window) : '',
                    max_output_tokens: result?.max_output_tokens ? String(result.max_output_tokens) : '',
                    context_window_source: result?.context_window_source || '',
                    context_window_override: result?.context_window_source === 'manual'
                        ? String(result?.context_window || '')
                        : '',
                    _provider: result?.provider || payload.provider,
                    _model: result?.model || '',
                };
                this.storyAgenticRagModelsStatus = '';
                this.settingsGlobalConfigError = '';
                this.storyError = '';
                this.toast(this.storyLabel('agentic_rag_settings_saved'), { type: 'success' });
            } catch (error) {
                this.settingsGlobalConfigError = error.message || this.storyLabel('error_load_tools');
                this.storyError = this.settingsGlobalConfigError;
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyAgenticRagBusy = false;
            }
        },

        async testStoryProvider() {
            if (this.storyModelBusy) return;
            const draft = this.storyModelTestDraft;
            if (!draft.prompt.trim()) {
                this.storyError = this.storyLabel('ai_prompt_required');
                return;
            }
            this.storyModelBusy = true;
            this.storyModelTestResult = null;
            try {
                this.storyModelTestResult = await this.storyRequest('ai/test', {
                    method: 'POST',
                    body: JSON.stringify({
                        task: draft.task,
                        prompt: draft.prompt.trim(),
                        output_mode: draft.output_mode,
                        model: this.storyModelDraft.model.trim(),
                        input_fingerprint: `ui-test-${Date.now()}`,
                        fake_response: draft.fake_response
                    })
                });
                this.storyError = '';
            } catch (error) {
                this.storyModelTestResult = { status: 'failed', code: 'request_failed', message: error.message };
                this.storyError = error.message || this.storyLabel('error_test_provider');
            } finally {
                this.storyModelBusy = false;
            }
        },

        async searchStoryRag() {
            const query = this.storyRagQuery.trim();
            if (!query || this.storyRagBusy) return;
            this.storyRagBusy = true;
            try {
                const limit = Math.min(100, Math.max(1, Number(this.storyRagSettings?.max_results) || 20));
                const result = await this.storyRequest(`rag/search?q=${encodeURIComponent(query)}&limit=${limit}`);
                this.storyRagResults = result?.results || [];
                this.storyRagStatus = result?.provider_status || 'offline';
                this.storyError = '';
            } catch (error) {
                this.storyRagResults = [];
                this.storyRagStatus = '';
                this.storyError = error.message || this.storyLabel('error_rag_search');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyRagBusy = false;
            }
        },

        async previewStoryContext() {
            if (!this.storyProjectReady() || this.storyContextBusy) return;
            const draft = this.storyContextDraft;
            const splitValues = value => String(value || '')
                .split(/[\n,，]/)
                .map(item => item.trim())
                .filter(Boolean);
            this.storyContextBusy = true;
            this.storyContextBundle = null;
            try {
                this.storyContextBundle = await this.storyRequest('context/preview', {
                    method: 'POST',
                    body: JSON.stringify({
                        scene: draft.scene,
                        chapter_id: draft.chapter_id || null,
                        query: draft.query.trim(),
                        tag_filters: splitValues(draft.tag_filters),
                        source_ids: splitValues(draft.source_ids),
                        max_chars: Math.min(50000, Math.max(128, Math.round(Number(draft.max_chars) || 12000))),
                        scope: draft.scope
                    })
                });
                this.storyError = '';
            } catch (error) {
                this.storyContextBundle = null;
                this.storyError = error.message || this.storyLabel('error_context_preview');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyContextBusy = false;
            }
        },

        async loadStoryKnowledgeGraph(view = 'unified') {
            if (!this.storyProjectReady()) return null;
            this.storyUnifiedGraphLoading = true;
            this.storyUnifiedGraphError = '';
            try {
                const response = await fetch(this.projectApiUrl(`/api/graph?view=${encodeURIComponent(view)}&limit=500`));
                let payload = null;
                try {
                    payload = await response.json();
                } catch (_) {
                    payload = null;
                }
                if (!response.ok) throw new Error(payload?.detail || this.storyLabel('error_load_graph'));
                this.storyUnifiedGraph = payload || { project_id: this.storyProjectId, view, nodes: [], edges: [] };
                return this.storyUnifiedGraph;
            } catch (error) {
                this.storyUnifiedGraph = { project_id: this.storyProjectId, view, nodes: [], edges: [] };
                this.storyUnifiedGraphError = error.message || this.storyLabel('error_load_graph');
                return null;
            } finally {
                this.storyUnifiedGraphLoading = false;
            }
        },

        async openReferenceGraph() {
            if (!this.requireProjectForDocumentAction()) return;
            const isDesktop = window.innerWidth > 768;
            this.storyWorkspaceOpen = false;
            this.storyContextOpen = false;
            this.storyTaskDockOpen = false;
            // The unified graph owns the backlink inspector now. Keep the file
            // resource panel as the left navigation surface instead of showing
            // the legacy narrow backlinks drawer beside the graph.
            this.activePanel = 'files';
            if (isDesktop && this.sidebarPanelCollapsed) {
                this.sidebarPanelCollapsed = false;
                this.setLocalPreference('sidebarPanelCollapsed', false);
            }
            this.graphView = 'unified';
            this.graphFocusMode = 'references';
            this.graphRoot = this.currentNote ? `note:${this.currentNote}` : '';
            this.graphSelectedNodeId = this.graphRoot;
            this.graphNodeBacklinks = this.currentNote ? this.backlinks : [];
            this.graphNodeReferencesError = '';
            this.graphError = '';
            this.showGraph = true;
            this.$nextTick(() => this.initGraph());
            if (this.currentNote) {
                await this.loadGraphNodeReferences({
                    type: 'note',
                    id: this.graphRoot,
                    path: this.currentNote,
                });
            }
        },

        async loadGraphNodeReferences(node) {
            const path = this.graphNodePath(node);
            this.graphSelectedNodeId = node?.id || '';
            this.graphNodeBacklinks = [];
            this.graphNodeReferencesError = '';
            if (!path || !this.storyProjectReady()) return;
            if (path === this.currentNote && this.backlinks.length) {
                this.graphNodeBacklinks = this.backlinks;
                return;
            }
            this.graphNodeReferencesLoading = true;
            try {
                const encodedPath = path.split('/').map(segment => encodeURIComponent(segment)).join('/');
                const response = await fetch(this.projectApiUrl(`/api/notes/${encodedPath}/backlinks`));
                const payload = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(payload?.detail || this.t('graph.load_failed'));
                this.graphNodeBacklinks = payload?.backlinks || [];
            } catch (error) {
                this.graphNodeReferencesError = error.message || this.t('graph.load_failed');
            } finally {
                this.graphNodeReferencesLoading = false;
            }
        },

        selectGraphNode(nodeOrId) {
            const node = typeof nodeOrId === 'object' ? nodeOrId : this.graphNodeById(nodeOrId);
            if (!node) return;
            this.graphSelectedNodeId = node.id;
            if (this.graphInstance) {
                try {
                    this.graphInstance.selectNodes([node.id]);
                    this.graphInstance.focus(node.id, { scale: 1.15, animation: { duration: 300, easingFunction: 'easeInOutQuad' } });
                } catch (_) {
                    // The graph may be rebuilding while the selection changes.
                }
            }
            if (node.type === 'note') this.loadGraphNodeReferences(node);
        },

        graphSelectedNode() {
            return this.graphNodeById(this.graphSelectedNodeId);
        },

        graphReferenceItems() {
            const selected = this.graphSelectedNode();
            const dimensionEdges = this.graphData?.dimensions?.backlinks?.edges || [];
            const dimensionItems = dimensionEdges
                .filter(edge => !selected || edge.target === selected.id)
                .map(edge => {
                    const source = this.graphNodeById(edge.source);
                    return {
                        path: source?.path || '',
                        name: source?.label || edge.source,
                        nodeId: edge.source,
                        references: [],
                        referenceType: edge.metadata?.reference_type || 'wikilink',
                    };
                });
            const apiItems = this.graphNodeBacklinks.map(item => ({
                ...item,
                nodeId: item.path ? `note:${item.path}` : '',
                referenceType: item.references?.[0]?.type || 'wikilink',
            }));
            const items = apiItems.length ? apiItems : dimensionItems;
            const seen = new Set();
            return items.filter(item => {
                const key = item.path || item.nodeId || item.name;
                if (seen.has(key)) return false;
                seen.add(key);
                return true;
            });
        },

        openGraphReference(item) {
            if (!item) return;
            const node = item.nodeId && this.graphNodeById(item.nodeId);
            if (node) {
                this.selectGraphNode(node);
                return;
            }
            if (item.path) this.loadNote(item.path);
        },

        openStoryGraph(view = 'documents') {
            if (!this.storyProjectReady()) {
                this.openStoryProjectCreator();
                return;
            }
            this.graphView = view;
            this.graphFocusMode = 'network';
            this.graphRoot = '';
            this.graphSelectedNodeId = '';
            this.graphNodeBacklinks = [];
            this.graphNodeReferencesError = '';
            this.graphError = '';
            this.showGraph = true;
            this.$nextTick(() => this.initGraph());
        },

        graphNodeTypeLabel(type) {
            const key = `graph.node_${type}`;
            const translated = this.t(key);
            return translated === key ? String(type || '') : translated;
        },

        graphNodeDisplayLabel(node) {
            const label = String(node?.label || node?.id || '');
            const type = this.graphNodeTypeLabel(node?.type);
            return type && label !== type ? `${label}\n${type}` : label;
        },

        graphNodeById(nodeId) {
            return (this.graphData?.nodes || []).find(node => String(node.id) === String(nodeId)) || null;
        },

        graphNodePath(node) {
            if (!node) return '';
            if (node.type === 'note') return node.path || String(node.id || '').replace(/^note:/, '');
            if (node.type === 'retrieval_hit') {
                const source = String(node.source_ref || '');
                return source.startsWith('note:') ? source.slice(5) : '';
            }
            return node.note_path || '';
        },

        openGraphNode(nodeOrId) {
            const node = typeof nodeOrId === 'object' ? nodeOrId : this.graphNodeById(nodeOrId);
            if (!node) return;
            const type = node.type || '';
            if (type === 'retrieval_hit') {
                const source = String(node.source_ref || '');
                if (source.startsWith('note:')) return this.openGraphNode({ type: 'note', id: source, path: source.slice(5) });
                const separator = source.indexOf(':');
                if (separator > 0) return this.openGraphNode({
                    type: source.slice(0, separator),
                    id: source.slice(separator + 1),
                    source_ref: source
                });
            }
            if (type === 'note') {
                const path = this.graphNodePath(node);
                if (path) {
                    this.showGraph = false;
                    this.loadNote(path);
                }
                return;
            }
            if (type === 'folder') {
                this.showGraph = false;
                this.goToHomepageFolder(node.label || '');
                return;
            }
            if (type === 'tag') {
                this.showGraph = false;
                this.activePanel = 'tags';
                this.selectedTags = [node.label];
                this.applyFilters();
                return;
            }
            if (type === 'chapter') {
                const chapterId = String(node.id || '').replace(/^chapter:/, '');
                const chapter = this.storyChapters.find(item => item.id === chapterId);
                if (chapter) return this.openStoryChapter(chapter);
                if (node.note_path) {
                    this.showGraph = false;
                    this.loadNote(node.note_path);
                }
                return;
            }
            if (type === 'entity') {
                const entityId = String(node.id || '').replace(/^entity:/, '');
                const entity = this.storyEntities.find(item => item.id === entityId);
                if (entity) this.openStoryEntity(entity);
                return;
            }
            if (['fact', 'relationship', 'thread'].includes(type)) {
                this.showGraph = false;
                this.openStoryTools('data');
            }
        },

        storyJobStatusLabel(status) {
            const value = this.storyLabel(`job_status_${status}`);
            return value === `story.job_status_${status}` ? status : value;
        },

        storyJobResultText(job) {
            if (!job?.result) return '';
            try { return JSON.stringify(job.result, null, 2); } catch (_) { return String(job.result); }
        },

        storyJobErrorText(job) {
            if (!job?.error) return '';
            return job.error.message || job.error.code || String(job.error);
        },

        async loadStoryJobs() {
            const result = await this.storyRequest('jobs?limit=50');
            this.storyJobs = result?.jobs || [];
            if (this.storySelectedJobId && !this.storyJobs.some(job => job.id === this.storySelectedJobId)) {
                this.storySelectedJobId = '';
                this.storySelectedJob = null;
                this.storyJobEvents = [];
            }
        },

        async createStoryJob() {
            const draft = this.storyJobDraft;
            if (!draft.prompt.trim()) {
                this.storyError = this.storyLabel('ai_prompt_required');
                return;
            }
            this.storyJobBusyId = 'new';
            try {
                const chapter = this.storyCurrentChapter();
                const idempotencyKey = draft.idempotency_key.trim() || `${draft.task}:${Date.now()}`;
                const job = await this.storyRequest('jobs', {
                    method: 'POST',
                    body: JSON.stringify({
                        task: draft.task,
                        input: { prompt: draft.prompt.trim(), output_mode: draft.output_mode },
                        idempotency_key: idempotencyKey,
                        input_fingerprint: `ui-job-${Date.now()}`,
                        chapter_id: chapter?.id,
                        chapter_revision_id: chapter?.current_revision_id,
                        story_commit_id: this.storyCommits[0]?.id
                    })
                });
                this.storyJobDraft.idempotency_key = idempotencyKey;
                this.storyJobDraft.prompt = '';
                await this.loadStoryJobs();
                await this.selectStoryJob(job);
                this.storyError = '';
                this.toast(this.storyLabel('job_created'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_create_job');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyJobBusyId = '';
            }
        },

        async selectStoryJob(job) {
            if (!job?.id) return;
            this.storySelectedJobId = job.id;
            try {
                const [detail, events] = await Promise.all([
                    this.storyRequest(`jobs/${encodeURIComponent(job.id)}`),
                    this.storyRequest(`jobs/${encodeURIComponent(job.id)}/events`)
                ]);
                this.storySelectedJob = detail;
                this.storyJobEvents = events?.events || [];
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_load_job');
            }
        },

        async runStoryJob(job) {
            if (!job?.id || this.storyJobBusyId) return;
            this.storyJobBusyId = job.id;
            try {
                const result = await this.storyRequest(`jobs/${encodeURIComponent(job.id)}/run`, {
                    method: 'POST',
                    body: JSON.stringify({ worker_id: 'storyide-ui' })
                });
                await this.loadStoryJobs();
                await this.selectStoryJob(result);
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_run_job');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyJobBusyId = '';
            }
        },

        async cancelStoryJob(job) {
            if (!job?.id || this.storyJobBusyId) return;
            this.storyJobBusyId = job.id;
            try {
                const result = await this.storyRequest(`jobs/${encodeURIComponent(job.id)}/cancel`, { method: 'POST', body: JSON.stringify({}) });
                await this.loadStoryJobs();
                await this.selectStoryJob(result);
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_cancel_job');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyJobBusyId = '';
            }
        },

        async retryStoryJob(job) {
            if (!job?.id || this.storyJobBusyId || job.status === 'outcome_unknown') return;
            this.storyJobBusyId = job.id;
            try {
                const result = await this.storyRequest(`jobs/${encodeURIComponent(job.id)}/retry`, {
                    method: 'POST',
                    body: JSON.stringify({ idempotency_key: `${job.task}:retry:${Date.now()}` })
                });
                await this.loadStoryJobs();
                await this.selectStoryJob(result);
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_retry_job');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyJobBusyId = '';
            }
        },

        async loadStoryAudits() {
            const result = await this.storyRequest('audits?limit=50');
            this.storyAudits = result?.audits || [];
            if (this.storyActiveAudit?.id) {
                await this.selectStoryAudit(this.storyActiveAudit);
            }
        },

        async selectStoryAudit(audit) {
            if (!audit?.id) return;
            try {
                const result = await this.storyRequest(`audits/${encodeURIComponent(audit.id)}`);
                this.storyActiveAudit = result;
                this.storyAuditDraft = {
                    chapter_id: result.chapter_id || '',
                    chapter_revision_id: result.chapter_revision_id || '',
                    run_rules: true
                };
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_load_audit');
            }
        },

        async createStoryAudit() {
            const chapter = this.storyChapters.find(item => item.id === this.storyAuditDraft.chapter_id)
                || this.storyCurrentChapter()
                || this.storyChapters[0];
            if (!chapter) {
                this.storyError = this.storyLabel('chapter_required_for_audit');
                return;
            }
            this.storyReviewBusy = true;
            try {
                const result = await this.storyRequest('audits', {
                    method: 'POST',
                    body: JSON.stringify({
                        chapter_id: chapter.id,
                        chapter_revision_id: chapter.current_revision_id,
                        run_rules: Boolean(this.storyAuditDraft.run_rules)
                    })
                });
                this.storyActiveAudit = result;
                this.storyAudits = [result, ...this.storyAudits.filter(item => item.id !== result.id)];
                this.storyAuditDraft.chapter_id = chapter.id;
                this.storyAuditDraft.chapter_revision_id = chapter.current_revision_id;
                this.storyWaiverDraft = { finding_id: '', reason: '', scope: 'chapter' };
                this.storyError = '';
                this.toast(this.storyLabel('audit_created'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_create_audit');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyReviewBusy = false;
            }
        },

        async waiveStoryFinding(finding) {
            const reason = this.storyWaiverDraft.reason.trim();
            if (!finding?.id || !reason) {
                this.storyError = this.storyLabel('waiver_reason_required');
                return;
            }
            this.storyReviewBusy = true;
            try {
                await this.storyRequest(`findings/${encodeURIComponent(finding.id)}/waive`, {
                    method: 'POST',
                    body: JSON.stringify({ reason, scope: this.storyWaiverDraft.scope })
                });
                await this.selectStoryAudit(this.storyActiveAudit);
                this.storyWaiverDraft = { finding_id: '', reason: '', scope: 'chapter' };
                this.storyError = '';
                this.toast(this.storyLabel('finding_waived'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_waive_finding');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyReviewBusy = false;
            }
        },

        async commitStoryReview() {
            const audit = this.storyActiveAudit;
            const draft = this.storyReviewCommitDraft;
            if (!audit?.id || !draft.message.trim()) {
                this.storyError = this.storyLabel('review_commit_required');
                return;
            }
            this.storyReviewBusy = true;
            try {
                const idempotencyKey = draft.idempotency_key.trim() || `review:${audit.id}:${Date.now()}`;
                const result = await this.storyRequest('review/commit', {
                    method: 'POST',
                    body: JSON.stringify({
                        audit_id: audit.id,
                        message: draft.message.trim(),
                        idempotency_key: idempotencyKey,
                        selected_proposal_ids: draft.selected_proposal_ids || [],
                        author: 'author'
                    })
                });
                this.storyReviewCommitResult = result;
                this.storyReviewCommitDraft = { message: '', idempotency_key: idempotencyKey, selected_proposal_ids: [] };
                await this.loadStoryState();
                await this.loadStoryAudits();
                this.storyError = '';
                this.toast(this.storyLabel('review_commit_created'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_review_commit');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyReviewBusy = false;
            }
        },

        async createStoryBackup() {
            if (this.storyBackupBusy) return;
            this.storyBackupBusy = true;
            try {
                this.storyBackupResult = await this.storyRequest('backups', {
                    method: 'POST',
                    body: JSON.stringify({ path: this.storyBackupDraft.path.trim() })
                });
                this.storyError = '';
                this.toast(this.storyLabel('backup_created'), { type: 'success' });
            } catch (error) {
                this.storyBackupResult = null;
                this.storyError = error.message || this.storyLabel('error_create_backup');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyBackupBusy = false;
            }
        },

        async restoreStoryBackup() {
            const draft = this.storyRestoreDraft;
            if (!draft.path.trim() || !draft.target_name.trim()) {
                this.storyError = this.storyLabel('restore_fields_required');
                return;
            }
            if (this.storyBackupBusy) return;
            this.storyBackupBusy = true;
            try {
                this.storyRestoreResult = await this.storyRequest('backups/restore', {
                    method: 'POST',
                    body: JSON.stringify({ path: draft.path.trim(), target_name: draft.target_name.trim() })
                });
                this.storyError = '';
                this.toast(this.storyLabel('backup_restored'), { type: 'success' });
            } catch (error) {
                this.storyRestoreResult = null;
                this.storyError = error.message || this.storyLabel('error_restore_backup');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyBackupBusy = false;
            }
        },

        async loadStoryData() {
            const [facts, threads, graph] = await Promise.all([
                this.storyRequest('facts'),
                this.storyRequest('threads'),
                this.storyRequest('graph')
            ]);
            this.storyFacts = facts?.facts || [];
            this.storyThreads = threads?.threads || [];
            this.storyGraph = graph || { nodes: [], edges: [] };
            await this.loadStoryKnowledgeGraph('unified');
        },

        async createStoryFact() {
            const draft = this.storyDataDraft;
            if (!draft.subject_entity_id || !draft.predicate.trim() || (!draft.object_entity_id && !draft.object_value.trim())) {
                this.storyError = this.storyLabel('fact_fields_required');
                return;
            }
            this.storyDataBusy = true;
            try {
                const fact = await this.storyRequest('facts', {
                    method: 'POST',
                    body: JSON.stringify({
                        subject_entity_id: draft.subject_entity_id,
                        predicate: draft.predicate.trim(),
                        object_entity_id: draft.object_entity_id || null,
                        object_value: draft.object_value.trim() || null,
                        notes: draft.notes.trim()
                    })
                });
                this.storyFacts = [...this.storyFacts, fact];
                this.storyDataDraft = { subject_entity_id: '', predicate: '', object_entity_id: '', object_value: '', notes: '' };
                await this.refreshStoryAuthorDocuments();
                this.storyError = '';
                this.toast(this.storyLabel('fact_created'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_create_fact');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyDataBusy = false;
            }
        },

        async createStoryThread() {
            const draft = this.storyThreadDraft;
            if (!draft.title.trim()) {
                this.storyError = this.storyLabel('thread_title_required');
                return;
            }
            this.storyDataBusy = true;
            try {
                const thread = await this.storyRequest('threads', {
                    method: 'POST',
                    body: JSON.stringify({ title: draft.title.trim(), summary: draft.summary.trim(), status: draft.status })
                });
                this.storyThreads = [...this.storyThreads, thread];
                this.storyThreadDraft = { title: '', summary: '', status: 'open' };
                await this.refreshStoryAuthorDocuments();
                this.storyError = '';
                this.toast(this.storyLabel('thread_created'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_create_thread');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyDataBusy = false;
            }
        },

        async searchStoryData() {
            const query = this.storySearchQuery.trim();
            if (!query) {
                this.storySearchResults = [];
                return;
            }
            try {
                const result = await this.storyRequest(`search?q=${encodeURIComponent(query)}&limit=50`);
                this.storySearchResults = result?.results || [];
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_story_search');
            }
        },

        async createStoryChapter() {
            const draft = this.storyChapterDraft;
            const notePath = draft.note_path.trim() || this.currentNote;
            if (!notePath) {
                this.storyError = this.storyLabel('chapter_path_required');
                return;
            }
            const payload = {
                note_path: notePath,
                title: draft.title.trim() || notePath.split('/').pop().replace(/\.md$/i, ''),
                status: draft.status || 'planned'
            };
            // Binding the note already open in the current editor must not
            // copy its body into a second document. A new path receives an
            // empty Markdown body through the existing note save endpoint.
            if (this.currentNote !== notePath) payload.content = '';
            try {
                const chapter = await this.storyRequest('chapters', {
                    method: 'POST',
                    body: JSON.stringify(payload)
                });
                this.storyChapters = [...this.storyChapters, chapter]
                    .sort((a, b) => String(a.updated_at || '').localeCompare(String(b.updated_at || '')) || a.id.localeCompare(b.id));
                this.storyChapterDraft = { note_path: '', title: '', status: 'planned' };
                this.storyCurrentChapterId = chapter.id;
                this.storyError = '';
                this.toast(this.storyLabel('chapter_bound'), { type: 'success' });
                await this.openStoryChapter(chapter);
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_bind_chapter');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async openStoryChapter(chapter) {
            if (!chapter?.id || !chapter.note_path) return;
            this.storyCurrentChapterId = chapter.id;
            this.storyFocusedEntityId = '';
            this.storySemanticFoundReferences = [];
            this.storyEditorContextOpen = false;
            this.storyTaskDockOpen = false;
            this.storyTaskDockMode = 'summary';
            this.closeStoryWorkspace();
            await this.loadNote(chapter.note_path);
        },

        async promoteCurrentDraftToChapter() {
            if (!this.currentNote || !this.storyProjectReady() || this.storyCurrentChapter()) return false;
            const title = String(this.currentNote).split('/').pop().replace(/\.md$/i, '') || this.t('story.new_chapter');
            try {
                await this.saveNote({ syncStoryRules: false });
                const chapter = await this.storyRequest('drafts/promote', {
                    method: 'POST',
                    body: JSON.stringify({ note_path: this.currentNote, title, content: this.noteContent, status: 'drafting' })
                });
                this.storyChapters = [...this.storyChapters.filter(item => item.id !== chapter.id), chapter]
                    .sort((a, b) => String(a.updated_at || '').localeCompare(String(b.updated_at || '')) || a.id.localeCompare(b.id));
                this.storyCurrentChapterId = chapter.id;
                this.storySemanticAnalysis = null;
                this.storySemanticError = '';
                await this.loadStoryState();
                this.toast(this.storyLabel('draft_promoted'), { type: 'success' });
                return true;
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_promote_draft');
                this.toast(this.storyError, { type: 'error' });
                return false;
            }
        },

        storyCurrentChapter() {
            return this.storyChapters.find(chapter => chapter.id === this.storyCurrentChapterId) || null;
        },

        syncStoryChapterToCurrentNote(notePath = this.currentNote) {
            const chapter = this.storyChapters.find(item => item.note_path === notePath) || null;
            const nextId = chapter?.id || '';
            if (nextId === this.storyCurrentChapterId) return chapter;
            this.storyCurrentChapterId = nextId;
            this.storyFocusedEntityId = '';
            this.storyEditorContextOpen = false;
            this.storyWorkflow.error = '';
            this.storyTaskDockOpen = false;
            this.storyTaskDockMode = 'summary';
            return chapter;
        },

        async syncCurrentStoryChapter() {
            const chapter = this.storyCurrentChapter();
            if (!chapter || !this.currentNote || chapter.note_path !== this.currentNote) return;
            if (this._storyChapterSyncPromise) return this._storyChapterSyncPromise;
            this._storyChapterSyncPromise = this.storyRequest(`chapters/${encodeURIComponent(chapter.id)}`, {
                method: 'PATCH',
                body: JSON.stringify({
                    content: this.noteContent,
                    expected_revision_id: chapter.current_revision_id
                })
            }).then(updated => {
                this.storyChapters = this.storyChapters.map(item => item.id === updated.id ? updated : item);
                return updated;
            }).catch(error => {
                this.storyError = error.message || this.storyLabel('error_sync_chapter');
                if ((error.message || '').includes('revision conflict')) {
                    this.toast(this.storyLabel('chapter_revision_conflict'), { type: 'warning' });
                }
                throw error;
            }).finally(() => {
                this._storyChapterSyncPromise = null;
            });
            return this._storyChapterSyncPromise;
        },

        storySemanticStateLabel(state) {
            const key = `semantic_state_${state}`;
            const value = this.storyLabel(key);
            return value === `story.${key}` ? state : value;
        },

        storySemanticDiagnostics() {
            return this.storySemanticAnalysis?.diagnostics || [];
        },

        storySemanticReferences() {
            return this.storySemanticAnalysis?.references || [];
        },

        storySemanticMentions() {
            return this.storySemanticAnalysis?.mentions || [];
        },

        storySemanticMentionStats() {
            return this.storySemanticAnalysis?.mentionStats || {
                total: 0,
                confirmed: 0,
                ambiguous: 0,
                stale: 0,
                byType: {},
                entityCount: 0,
            };
        },

        storySemanticHighlightKinds() {
            return [
                'character', 'organization', 'faction', 'place', 'world',
                'item', 'object', 'event', 'thread', 'world_rule', 'term', 'fact'
            ];
        },

        storySemanticHighlightActive() {
            return Boolean(
                this.storyEntityHighlightEnabled
                && this.storyCurrentChapter()
                && this.storySemanticAnalysis
                && Array.isArray(this.storySemanticAnalysis.mentions)
            );
        },

        storySemanticHighlightMentions() {
            if (!this.storySemanticHighlightActive()) return [];
            const kind = this.storySemanticHighlightKinds().includes(this.storyEntityHighlightKind)
                ? this.storyEntityHighlightKind
                : 'all';
            return this.storySemanticMentions().filter(mention => (
                kind === 'all' || mention.entityType === kind
            ));
        },

        storySemanticMentionSummary() {
            const stats = this.storySemanticMentionStats();
            return this.t('story.entity_highlight_stats', {
                mentions: stats.total || 0,
                entities: stats.entityCount || 0,
                ambiguous: stats.ambiguous || 0,
            });
        },

        storySemanticMentionHover(mention) {
            const entity = this.storySemanticEntity(mention);
            if (entity) {
                return `${entity.name} · ${this.storyKindLabel(entity.kind)}${entity.summary ? ` · ${entity.summary}` : ''}`;
            }
            if (mention?.state === 'ambiguous') {
                return `${this.storySemanticStateLabel('ambiguous')} · ${mention.label || ''}`;
            }
            return this.storySemanticStateLabel(mention?.state || 'unresolved');
        },

        storySemanticMentionClass(mention) {
            const state = ['confirmed', 'ambiguous', 'stale', 'unresolved'].includes(mention?.state)
                ? mention.state
                : 'unresolved';
            return `story-entity-mention story-entity-mention-${state}`;
        },

        persistStoryEntityHighlight() {
            const config = LOCAL_SETTINGS.storyEntityHighlightKind;
            if (!config.valid.includes(this.storyEntityHighlightKind)) {
                this.storyEntityHighlightKind = config.default;
            }
            this.storyEntityHighlightEnabled = Boolean(this.storyEntityHighlightEnabled);
            this.setLocalPreference('storyEntityHighlightEnabled', this.storyEntityHighlightEnabled);
            this.setLocalPreference(config.key, this.storyEntityHighlightKind);
            this.updateSyntaxHighlight();
        },

        setStoryEntityHighlightKind(kind) {
            this.storyEntityHighlightKind = kind;
            this.persistStoryEntityHighlight();
        },

        storyFocusedEntity() {
            return this.storyEntities.find(entity => entity.id === this.storyFocusedEntityId) || null;
        },

        focusStoryEntityForAgent(entity) {
            if (!entity?.id) return;
            this.storyFocusedEntityId = entity.id;
            if (!String(this.agentDraft || '').trim()) {
                this.agentDraft = this.storyLabel('entity_agent_prompt', { name: entity.name });
            }
            this.openAgentPanel();
        },

        focusStoryEntityMention(entity) {
            if (!entity?.id) return;
            const mention = this.storySemanticMentions().find(item => (
                (item.entityId || item.entity_id) === entity.id
                && item.state === 'confirmed'
            ));
            if (!mention) return;
            this.storyFocusedEntityId = entity.id;
            this.navigateStorySemantic(mention);
        },

        storyAgentEntityContext() {
            const entity = this.storyFocusedEntity();
            if (!entity) return null;
            const mentions = this.storySemanticMentions()
                .filter(mention => mention.entityId === entity.id && mention.state === 'confirmed')
                .map(mention => ({
                    label: mention.label,
                    start: mention.start,
                    end: mention.end,
                }));
            const chapter = this.storyCurrentChapter();
            return {
                entity_id: entity.id,
                name: entity.name,
                kind: entity.kind,
                summary: entity.summary || null,
                chapter_id: chapter?.id || this.storyCurrentChapterId || null,
                note_path: this.currentNote || null,
                mentions,
            };
        },

        storySemanticEntity(reference) {
            const entityId = reference?.entityId || reference?.entity_id;
            return this.storyEntities.find(entity => entity.id === entityId) || null;
        },

        storySemanticEntities() {
            return this.storyEntities.filter(entity => (
                String(entity?.name || '').trim()
                && (this.storyShowHiddenEntities || !this.storyEntityIsImportNoise(entity))
            ));
        },

        storyContextEntityIds() {
            const ids = new Set(this.storySemanticReferences()
                .map(reference => reference?.entityId || reference?.entity_id)
                .filter(Boolean));
            this.storySemanticMentions()
                .filter(mention => mention?.state === 'confirmed')
                .map(mention => mention?.entityId || mention?.entity_id)
                .filter(Boolean)
                .forEach(entityId => ids.add(entityId));
            return ids;
        },

        storyContextEntities() {
            const ids = this.storyContextEntityIds();
            return this.storyEntities.filter(entity => ids.has(entity.id));
        },

        storyContextRelationships() {
            const ids = this.storyContextEntityIds();
            return this.storyRelationships.filter(relationship => ids.has(relationship.source_entity_id) || ids.has(relationship.target_entity_id));
        },

        storySemanticHover(reference) {
            const entity = this.storySemanticEntity(reference);
            if (entity) return `${entity.name}${entity.summary ? ` · ${entity.summary}` : ''}`;
            return this.storySemanticStateLabel(reference?.state || 'unresolved');
        },

        openStorySemanticDefinition(reference) {
            const entity = this.storySemanticEntity(reference);
            if (entity) {
                this.openStoryEntity(entity);
                return;
            }
            this.navigateStorySemantic(reference);
        },

        async findStoryReferences(reference) {
            const entity = this.storySemanticEntity(reference);
            if (!entity) return;
            this.storySemanticReferenceLoading = true;
            try {
                const result = await this.storyRequest(
                    `semantic/references?entity_id=${encodeURIComponent(entity.id)}`
                );
                this.storySemanticFoundReferences = result?.references || [];
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_semantic_references');
            } finally {
                this.storySemanticReferenceLoading = false;
            }
        },

        async openStoryFoundReference(found) {
            const chapter = this.storyChapters.find(item => item.id === found?.chapter_id);
            if (!chapter) return;
            await this.openStoryChapter(chapter);
            this.navigateStorySemantic(found);
        },

        refreshStorySemanticsDebounced() {
            clearTimeout(this.storySemanticRefreshTimeout);
            this.storySemanticRefreshTimeout = setTimeout(() => {
                this.refreshStorySemantics();
            }, 180);
        },

        async refreshStorySemantics() {
            const chapter = this.storyCurrentChapter();
            if (!chapter || !this.currentNote) {
                this.storySemanticAnalysis = null;
                return null;
            }
            const service = window.StoryIDESemantics;
            this.storySemanticLoading = true;
            this.storySemanticError = '';
            try {
                if (service?.analyzeSemanticDocument) {
                    this.storySemanticAnalysis = service.analyzeSemanticDocument({
                        projectId: this.storyProjectId,
                        documentId: chapter.note_path,
                        documentRevision: chapter.current_revision_id,
                        canonCommitId: this.storyCommits[0]?.id || '',
                        text: this.noteContent,
                        entities: this.storySemanticEntities().map(entity => ({
                            id: entity.id,
                            project_id: entity.project_id,
                            kind: entity.kind,
                            name: entity.name,
                            aliases: entity.aliases,
                            status: entity.status
                        }))
                    });
                } else {
                    this.storySemanticAnalysis = await this.storyRequest(
                        `chapters/${encodeURIComponent(chapter.id)}/semantic`
                    );
                }
                return this.storySemanticAnalysis;
            } catch (error) {
                this.storySemanticError = error.message || this.storyLabel('semantic_unavailable');
                return null;
            } finally {
                this.storySemanticLoading = false;
            }
        },

        navigateStorySemantic(item) {
            if (!item) return;
            const start = Number(item.labelStart ?? item.label_start ?? item.start ?? 0);
            const end = Number(item.labelEnd ?? item.label_end ?? item.end ?? start);
            const editor = this._domCache.editor || document.getElementById('note-editor');
            this.closeStoryWorkspace();
            this.$nextTick(() => {
                const target = editor || document.getElementById('note-editor');
                if (!target) return;
                const safeStart = Math.max(0, Math.min(start, target.value.length));
                const safeEnd = Math.max(safeStart, Math.min(end, target.value.length));
                target.focus();
                target.setSelectionRange(safeStart, safeEnd);
                const lineHeight = parseFloat(getComputedStyle(target).lineHeight) || 24;
                target.scrollTop = Math.max(0, target.value.slice(0, safeStart).split('\n').length - 2) * lineHeight;
            });
        },

        async previewStoryRefactor() {
            const chapter = this.storyCurrentChapter();
            const draft = this.storyRefactorDraft;
            if (!chapter || !draft.entity_id || !draft.replacement.trim()) return;
            try {
                this.storyRefactorPreview = await this.storyRequest('semantic/refactor/preview', {
                    method: 'POST',
                    body: JSON.stringify({
                        chapter_id: chapter.id,
                        entity_id: draft.entity_id,
                        replacement: draft.replacement.trim(),
                        text: this.noteContent
                    })
                });
                this.storyError = '';
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_semantic_refactor');
                this.storyRefactorPreview = null;
            }
        },

        async applyStoryRefactor() {
            const chapter = this.storyCurrentChapter();
            const preview = this.storyRefactorPreview;
            if (!chapter || !preview || !preview.changes?.length || this.storyRefactorBusy) return;
            this.storyRefactorBusy = true;
            try {
                const result = await this.storyRequest('semantic/refactor/apply', {
                    method: 'POST',
                    body: JSON.stringify({
                        chapter_id: chapter.id,
                        entity_id: preview.entity_id,
                        replacement: preview.replacement,
                        expected_revision_id: chapter.current_revision_id,
                        input_fingerprint: preview.input_fingerprint
                    })
                });
                this.noteContent = result.chapter.content;
                this.storyChapters = this.storyChapters.map(item => item.id === result.chapter.id ? result.chapter : item);
                this.storyRefactorPreview = null;
                this.storyRefactorDraft.replacement = '';
                this.storySemanticAnalysis = null;
                await this.refreshStorySemantics();
                this.toast(this.storyLabel('semantic_refactor_applied'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_semantic_refactor');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyRefactorBusy = false;
            }
        },

        semanticReferenceStateClass(state) {
            return {
                confirmed: 'text-green-600',
                ambiguous: 'text-amber-600',
                unresolved: 'text-amber-600',
                stale: 'text-orange-600',
                invalid: 'text-red-600'
            }[state] || 'text-themed-secondary';
        },

        async refreshStoryDiagnostics() {
            try {
                const result = await this.storyRequest('diagnostics');
                this.storyDiagnostics = result?.diagnostics || [];
                this.toast(
                    this.storyDiagnostics.length
                        ? this.storyLabel('checks_need_attention', { count: this.storyDiagnostics.length })
                        : this.storyLabel('checks_passed'),
                    { type: this.storyDiagnostics.length ? 'info' : 'success' }
                );
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_run_checks');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async createStoryCommit() {
            const message = this.storyCommitMessage.trim();
            if (!message) {
                this.storyError = this.storyLabel('required_commit_message');
                return;
            }
            try {
                const commit = await this.storyRequest('commits', {
                    method: 'POST',
                    body: JSON.stringify({ message, author: 'author' })
                });
                this.storyCommits = [commit, ...this.storyCommits];
                this.storyCommitMessage = '';
                this.storyError = '';
                this.toast(this.storyLabel('checkpoint_created'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_create_checkpoint');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async restoreStoryCommit(commit) {
            try {
                await this.storyRequest(`commits/${encodeURIComponent(commit.id)}/restore`, {
                    method: 'POST',
                    body: JSON.stringify({})
                });
                await this.loadStoryState();
                this.toast(this.storyLabel('checkpoint_restored'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_restore_checkpoint');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        storyCommitDiffSummary(diff) {
            const sections = [
                ['entities', 'settings'],
                ['relationships', 'relationships'],
                ['proposals', 'proposals']
            ];
            const changes = sections.map(([key, label]) => {
                const section = diff?.[key] || {};
                const count = (section.added || []).length + (section.removed || []).length + (section.changed || []).length;
                return count ? `${count} ${label}` : '';
            }).filter(Boolean);
            return changes.length ? changes.join(' · ') : this.storyLabel('no_state_changes');
        },

        async diffStoryCommit(commit) {
            try {
                this.storyCommitDiff = await this.storyRequest(
                    `commits/${encodeURIComponent(commit.id)}/diff`
                );
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_compare_checkpoint');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async saveStoryProject() {
            try {
                const project = await this.storyRequest('project', {
                    method: 'PUT',
                    body: JSON.stringify(this.storyProjectDraft)
                });
                this.storyProject = project;
                this.storyProjectDraft = { name: project.name, description: project.description || '' };
                this.storyProjects = this.storyProjects.map(item => item.id === project.id ? project : item);
                this.toast(this.storyLabel('project_saved'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_save_project');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async deleteStoryProject() {
            if (!this.storyProjectReady() || this.storyProjectDeleteBusy) return;
            const project = this.storyProject;
            const projectId = project.id;
            const confirmed = await this.confirmModalAsk({
                title: this.storyLabel('delete_project_title'),
                message: this.storyLabel('delete_project_confirm', {
                    name: project.name || projectId,
                    id: projectId,
                }),
                confirmLabel: this.storyLabel('delete_project_confirm_button'),
            });
            if (!confirmed) return;

            this.storyProjectDeleteBusy = true;
            try {
                await this.storyRequest(`projects/${encodeURIComponent(projectId)}`, {
                    method: 'DELETE',
                    body: JSON.stringify({ confirm: true }),
                });
                // Remove the deleted option immediately. A project-list
                // refresh can overlap the initial app load, so the UI must
                // not keep advertising a project that the author just
                // removed while the replacement list settles.
                this.storyProjects = this.storyProjects.filter(item => item.id !== projectId);
                this.storyUnclaimedProjects = this.storyUnclaimedProjects.filter(item => item.id !== projectId);
                localStorage.removeItem('storyProjectId');
                this.resetStoryProjectState();
                this.storyWorkspaceOpen = false;
                this.storyWorkspaceView = 'overview';
                this.storyContextOpen = true;
                await this.loadStoryProjects();
                if (this.storyProjectReady()) {
                    await this.loadStoryState();
                    await this.refreshProjectWorkspace();
                }
                this.toast(this.storyLabel('project_deleted'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_delete_project');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyProjectDeleteBusy = false;
            }
        },

        storyEntityName(entityId) {
            const entity = this.storyEntities.find(item => item.id === entityId);
            return entity?.name || entityId || this.storyLabel('unknown_entity');
        },

        filteredStoryEntities() {
            const needle = this.storyEntityQuery.trim().toLowerCase();
            const entities = this.storyDisplayEntities();
            if (!needle) return entities;
            return entities.filter(entity => [
                entity.name,
                entity.kind,
                entity.summary,
                ...(entity.aliases || [])
            ].some(value => String(value || '').toLowerCase().includes(needle)));
        },

        storyWorldEntities() {
            return this.storyDisplayEntities().filter(entity => [
                'world', 'world_rule', 'place', 'location', 'term', 'object', 'item', 'event'
            ].includes(entity.kind));
        },

        storyCharacterEntities() {
            return this.storyDisplayEntities().filter(entity => [
                'character', 'organization', 'faction'
            ].includes(entity.kind));
        },

        storyEntityHasEvidence(entity) {
            return Boolean(
                String(entity?.summary || '').trim()
                || (Array.isArray(entity?.aliases) && entity.aliases.some(alias => String(alias || '').trim()))
                || entity?.metadata?.story_rule_source
            );
        },

        storyEntityIsImportNoise(entity) {
            const name = String(entity?.name || '').trim();
            if (!name) return true;
            const isLowerAsciiToken = /^[a-z]{2,4}$/.test(name) && name === name.toLowerCase();
            const isMixedTransliteration = /[\u3400-\u9fff]/.test(name) && /[a-z]{2,}/.test(name);
            if (isLowerAsciiToken || isMixedTransliteration) return true;
            if (this.storyEntityHasEvidence(entity)) return false;
            return false;
        },

        storyEntityDisplayKey(entity) {
            return String(entity?.name || '').trim().replace(/\s+/g, ' ').toLocaleLowerCase();
        },

        storyEntityDisplayScore(entity) {
            return (
                (String(entity?.summary || '').trim() ? 4 : 0)
                + ((entity?.aliases || []).filter(alias => String(alias || '').trim()).length * 2)
                + (entity?.metadata?.story_rule_source ? 3 : 0)
                + (entity?.kind ? 1 : 0)
            );
        },

        storyEntityDisplayStats() {
            const named = this.storyEntities.filter(entity => String(entity?.name || '').trim());
            const groups = new Map();
            named.forEach(entity => {
                const key = this.storyEntityDisplayKey(entity);
                groups.set(key, (groups.get(key) || 0) + 1);
            });
            return {
                hiddenCount: this.storyEntities.filter(entity => this.storyEntityIsImportNoise(entity)).length,
                duplicateCount: [...groups.values()].reduce((count, size) => count + Math.max(0, size - 1), 0)
            };
        },

        storyEntityDisplayNotice() {
            const stats = this.storyEntityDisplayStats();
            if (stats.hiddenCount > 0 && stats.duplicateCount === 0) {
                return this.storyLabel('settings_hidden_notice', stats);
            }
            if (stats.hiddenCount === 0 && stats.duplicateCount > 0) {
                return this.storyLabel('settings_duplicate_notice', stats);
            }
            return this.storyLabel('settings_display_notice', stats);
        },

        storyDisplayEntities() {
            const named = this.storyEntities.filter(entity => String(entity?.name || '').trim());
            if (this.storyShowHiddenEntities) return named;
            const grouped = new Map();
            named.filter(entity => !this.storyEntityIsImportNoise(entity)).forEach(entity => {
                const key = this.storyEntityDisplayKey(entity);
                const current = grouped.get(key);
                if (!current || this.storyEntityDisplayScore(entity) > this.storyEntityDisplayScore(current)) {
                    grouped.set(key, { ...entity });
                }
            });
            return [...grouped.values()];
        },

        openStoryEntity(entity) {
            this.storySelectedEntityId = entity.id;
            this.storyEntityEditorDraft = {
                kind: entity.kind,
                name: entity.name,
                aliases: (entity.aliases || []).join(', '),
                summary: entity.summary || '',
                status: entity.status || 'active',
                expected_updated_at: entity.updated_at || ''
            };
            this.openStoryWorkspace();
        },

        insertStoryLink(entity) {
            if (!entity?.id) return;
            const editor = this._domCache.editor || document.getElementById('note-editor');
            if (!editor || !this.currentNote) return;
            const start = editor.selectionStart || 0;
            const end = editor.selectionEnd || start;
            const link = `[[${entity.id}|${entity.name}]]`;
            this.noteContent = this.noteContent.slice(0, start) + link + this.noteContent.slice(end);
            this.closeStoryWorkspace();
            this.$nextTick(() => {
                const target = this._domCache.editor || document.getElementById('note-editor');
                if (!target) return;
                target.focus();
                target.setSelectionRange(start + link.length, start + link.length);
                this.autoSave();
                this.refreshStorySemantics();
            });
        },

        closeStoryEntityEditor() {
            this.storySelectedEntityId = '';
        },

        async saveStoryEntity() {
            if (!this.storySelectedEntityId || !this.storyEntityEditorDraft.name.trim()) {
                this.storyError = this.storyLabel('entity_name_required');
                return;
            }
            try {
                const draft = this.storyEntityEditorDraft;
                const entity = await this.storyRequest(`entities/${encodeURIComponent(this.storySelectedEntityId)}`, {
                    method: 'PATCH',
                    body: JSON.stringify({
                        kind: draft.kind,
                        name: draft.name.trim(),
                        aliases: draft.aliases.split(',').map(alias => alias.trim()).filter(Boolean),
                        summary: draft.summary,
                        status: draft.status,
                        expected_updated_at: draft.expected_updated_at
                    })
                });
                this.storyEntities = this.storyEntities.map(item => item.id === entity.id ? entity : item);
                this.storyEntityEditorDraft = {
                    kind: entity.kind,
                    name: entity.name,
                    aliases: (entity.aliases || []).join(', '),
                    summary: entity.summary || '',
                    status: entity.status || 'active',
                    expected_updated_at: entity.updated_at || ''
                };
                this.storyError = '';
                this.toast(this.storyLabel('setting_saved'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_save_setting');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async deleteStoryEntity(entity) {
            if (!entity?.id || this.storyDeleteBusyId) return;
            const confirmed = await this.confirmModalAsk({
                title: this.storyLabel('delete_setting_title'),
                message: this.storyLabel('delete_setting_confirm', {
                    name: entity.name || this.storyLabel('unknown_entity'),
                    kind: this.storyKindLabel(entity.kind),
                }),
                confirmLabel: this.storyLabel('delete_setting_confirm_button'),
            });
            if (!confirmed) return;

            this.storyDeleteBusyId = entity.id;
            try {
                await this.storyRequest(`entities/${encodeURIComponent(entity.id)}`, {
                    method: 'DELETE',
                    body: JSON.stringify({
                        confirm: true,
                        expected_updated_at: entity.updated_at || undefined,
                    }),
                });
                if (this.storySelectedEntityId === entity.id) this.closeStoryEntityEditor();
                await this.loadStoryState();
                await this.refreshStoryAuthorDocuments();
                this.storyError = '';
                this.toast(this.storyLabel('setting_deleted'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_delete_setting');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyDeleteBusyId = '';
            }
        },

        storyRelationshipLabel(relationship) {
            return `${this.storyEntityName(relationship.source_entity_id)} → ${this.storyRelationTypeLabel(relationship.relation_type)} → ${this.storyEntityName(relationship.target_entity_id)}`;
        },

        storyEvidenceLabel(evidence) {
            return [evidence?.source, evidence?.locator, evidence?.quote]
                .filter(Boolean)
                .join(' · ');
        },

        storyRelationshipAllowedKinds(side) {
            const relation = this.storyRelationTypes.find(
                item => item.id === this.storyRelationshipDraft.relation_type
            );
            const kinds = side === 'target' ? relation?.target_kinds : relation?.source_kinds;
            return Array.isArray(kinds) ? kinds.join(',') : '';
        },

        startEditingStoryRelationship(relationship) {
            this.storyRelationshipEditingId = relationship.id;
            this.storyRelationshipDraft = {
                source_entity_id: relationship.source_entity_id,
                target_entity_id: relationship.target_entity_id,
                relation_type: relationship.relation_type,
                status: relationship.status || 'active',
                valid_from: relationship.valid_from || '',
                valid_to: relationship.valid_to || '',
                visibility: relationship.visibility || 'public',
                source: relationship.source || 'author',
                confidence: relationship.confidence || 'confirmed',
                revision_id: relationship.revision_id || 'initial',
                expected_revision_id: relationship.revision_id || 'initial',
                evidence_source: relationship.evidence?.[0]?.source || '',
                evidence_locator: relationship.evidence?.[0]?.locator || '',
                evidence_revision_id: relationship.evidence?.[0]?.revision_id || '',
                evidence_text: relationship.evidence?.map(item => item.quote || item.source || '').filter(Boolean).join('\n') || ''
            };
        },

        cancelEditingStoryRelationship() {
            this.storyRelationshipEditingId = '';
            this.storyRelationshipDraft = {
                source_entity_id: '',
                target_entity_id: '',
                relation_type: '',
                status: 'active',
                valid_from: '',
                valid_to: '',
                visibility: 'public',
                source: 'author',
                confidence: 'confirmed',
                revision_id: 'initial',
                evidence_source: '',
                evidence_locator: '',
                evidence_revision_id: '',
                evidence_text: ''
            };
        },

        async createStoryEntity() {
            const draft = this.storyEntityDraft;
            if (!draft.name.trim()) {
                this.storyError = this.storyLabel('entity_name_required');
                return;
            }
            // Keep a copy because the author may start the next entry while
            // the response is settling. Do not let the first request's
            // cleanup overwrite that newer draft.
            const submittedDraft = {
                kind: draft.kind,
                name: draft.name,
                summary: draft.summary,
            };
            try {
                const entity = await this.storyRequest('entities', {
                    method: 'POST',
                    body: JSON.stringify(submittedDraft)
                });
                this.storyEntities = [...this.storyEntities, entity]
                    .sort((a, b) => a.name.localeCompare(b.name));
                document.querySelectorAll('story-entity-picker').forEach(picker => {
                    if (typeof picker.refreshOptions === 'function') picker.refreshOptions();
                });
                const currentDraft = this.storyEntityDraft;
                const stillSubmitting = currentDraft.kind === submittedDraft.kind
                    && currentDraft.name === submittedDraft.name
                    && currentDraft.summary === submittedDraft.summary;
                if (stillSubmitting) {
                    this.storyEntityDraft = { kind: submittedDraft.kind, name: '', summary: '' };
                }
                await this.refreshStoryAuthorDocuments();
                this.storyError = '';
                this.toast(this.storyLabel('setting_added'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_add_setting');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async updateStoryProposal(proposal, status) {
            try {
                const updated = await this.storyRequest(`proposals/${encodeURIComponent(proposal.id)}`, {
                    method: 'PATCH',
                    body: JSON.stringify({ status })
                });
                if (['rejected', 'committed', 'stale'].includes(String(updated?.status || status))) {
                    this.storyProposals = this.storyProposals.filter(item => item.id !== proposal.id);
                } else {
                    this.storyProposals = this.mergeStoryProposals(
                        { proposals: this.storyProposals.map(item => item.id === proposal.id ? updated : item) },
                    );
                }
                const updatedStatus = String(updated?.status || status);
                const message = updatedStatus === 'committed'
                    ? this.storyLabel('canon_change_committed')
                    : status === 'accepted'
                        ? this.storyLabel('candidate_staged')
                        : this.storyLabel('proposal_dismissed');
                this.toast(message, { type: 'info' });
            } catch (error) {
                this.toast(error.message || this.storyLabel('error_update_proposal'), { type: 'error' });
            }
        },

        async createStoryRelationship() {
            const draft = this.storyRelationshipDraft;
            const editing = Boolean(this.storyRelationshipEditingId);
            if (!draft.source_entity_id || !draft.target_entity_id || !draft.relation_type.trim()) {
                this.storyError = this.storyLabel('relationship_required');
                return;
            }
            try {
                const payload = {
                    source_entity_id: draft.source_entity_id,
                    target_entity_id: draft.target_entity_id,
                    relation_type: draft.relation_type,
                    status: draft.status,
                    valid_from: draft.valid_from.trim() || null,
                    valid_to: draft.valid_to.trim() || null,
                    visibility: draft.visibility,
                    source: draft.source,
                    confidence: draft.confidence,
                    revision_id: draft.revision_id.trim() || 'initial',
                    evidence: [draft.evidence_source, draft.evidence_locator, draft.evidence_revision_id, draft.evidence_text]
                        .some(value => value.trim())
                        ? [{
                            source: draft.evidence_source.trim() || this.currentNote || 'manual',
                            locator: draft.evidence_locator.trim(),
                            revision_id: draft.evidence_revision_id.trim() || this.noteMetadata?.modified || '',
                            quote: draft.evidence_text.trim()
                        }]
                        : []
                };
                if (editing) {
                    payload.expected_revision_id = draft.expected_revision_id || draft.revision_id || 'initial';
                }
                const relationship = await this.storyRequest(
                    editing
                        ? `relationships/${encodeURIComponent(this.storyRelationshipEditingId)}`
                        : 'relationships',
                    {
                        method: editing ? 'PATCH' : 'POST',
                        body: JSON.stringify(payload)
                    }
                );
                this.storyRelationships = editing
                    ? this.storyRelationships.map(item => item.id === relationship.id ? relationship : item)
                    : [...this.storyRelationships, relationship];
                this.cancelEditingStoryRelationship();
                await this.refreshStoryAuthorDocuments();
                this.storyError = '';
                this.toast(editing ? this.storyLabel('relationship_updated') : this.storyLabel('relationship_added'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_add_relationship');
                this.toast(this.storyError, { type: 'error' });
            }
        },

        async deleteStoryRelationship(relationship) {
            if (!relationship?.id || this.storyDeleteBusyId) return;
            const confirmed = await this.confirmModalAsk({
                title: this.storyLabel('delete_relationship_title'),
                message: this.storyLabel('delete_relationship_confirm', {
                    name: this.storyRelationshipLabel(relationship),
                }),
                confirmLabel: this.storyLabel('delete_relationship_confirm_button'),
            });
            if (!confirmed) return;

            this.storyDeleteBusyId = relationship.id;
            try {
                await this.storyRequest(`relationships/${encodeURIComponent(relationship.id)}`, {
                    method: 'DELETE',
                    body: JSON.stringify({
                        confirm: true,
                        expected_revision_id: relationship.revision_id || undefined,
                    }),
                });
                if (this.storyRelationshipEditingId === relationship.id) this.cancelEditingStoryRelationship();
                await this.loadStoryState();
                await this.refreshStoryAuthorDocuments();
                this.storyError = '';
                this.toast(this.storyLabel('relationship_deleted'), { type: 'success' });
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_delete_relationship');
                this.toast(this.storyError, { type: 'error' });
            } finally {
                this.storyDeleteBusyId = '';
            }
        },
        
        // Load available themes from backend
        async loadThemes() {
            try {
                const response = await fetch('/api/themes');
                const data = await response.json();
                
                // Use theme names directly from backend (already include emojis)
                this.availableThemes = data.themes;
            } catch (error) {
                console.error('Failed to load themes:', error);
                // Fallback to default themes
                this.availableThemes = [
                    { id: 'light', name: '🌞 Light' },
                    { id: 'dark', name: '🌙 Dark' }
                ];
            }
        },
        
        // Initialize theme system
        async initTheme() {
            // A user's saved preference takes priority over the configured default.
            const savedTheme = localStorage.getItem('storyIDETheme')
                || localStorage.getItem('noteDiscoveryTheme')
                || this.defaultTheme;
            this.currentTheme = savedTheme;
            await this.applyTheme(savedTheme);
        },
        
        // Set and apply theme
        async setTheme(themeId) {
            this.currentTheme = themeId;
            this.setLocalPreference('storyIDETheme', themeId);
            await this.applyTheme(themeId);
        },

        setLocalPreference(key, value) {
            localStorage.setItem(key, typeof value === 'string' ? value : String(value));
        },

        setNewButtonAction(action) {
            const config = LOCAL_SETTINGS.newButtonAction;
            this.newButtonAction = config.valid.includes(action) ? action : config.default;
            this.setLocalPreference(config.key, this.newButtonAction);
        },

        toggleAutoFillNoteTitle() {
            this.autoFillNoteTitle = !this.autoFillNoteTitle;
            this.setLocalPreference('autoFillNoteTitle', this.autoFillNoteTitle);
        },

        toggleSmartScrollSync() {
            this.smartScrollSync = !this.smartScrollSync;
            this.setLocalPreference('smartScrollSync', this.smartScrollSync);
        },
        
        // Syntax highlighting toggle
        toggleSyntaxHighlight() {
            this.syntaxHighlightEnabled = !this.syntaxHighlightEnabled;
            this.setLocalPreference('syntaxHighlightEnabled', this.syntaxHighlightEnabled);
            if (this.syntaxHighlightEnabled) {
                this.updateSyntaxHighlight();
            }
        },
        
        // Load all localStorage settings at once using centralized config
        loadLocalSettings() {
            for (const [prop, config] of Object.entries(LOCAL_SETTINGS)) {
                try {
                    const saved = localStorage.getItem(config.key);
                    
                    if (saved === null) {
                        // Use default value if not set
                        this[prop] = config.default;
                    } else if (config.type === 'boolean') {
                        this[prop] = saved === 'true';
                    } else if (config.type === 'number') {
                        const num = parseFloat(saved);
                        // Validate range if specified
                        if (!isNaN(num) && 
                            (config.min === undefined || num >= config.min) && 
                            (config.max === undefined || num <= config.max)) {
                            this[prop] = num;
                        } else {
                            this[prop] = config.default;
                        }
                    } else if (config.type === 'string') {
                        // Validate against allowed values if specified
                        if (!config.valid || config.valid.includes(saved)) {
                            this[prop] = saved;
                        } else {
                            this[prop] = config.default;
                        }
                    } else if (config.type === 'json') {
                        this[prop] = JSON.parse(saved);
                    }
                } catch (error) {
                    console.error(`Error loading setting ${prop}:`, error);
                    this[prop] = config.default;
                }
            }
            
            // Special case: favorites also needs to update the Set for O(1) lookups
            this.favoritesSet = new Set(this.favorites);
        },
        
        // Readable line length toggle (for preview max-width)
        toggleReadableLineLength() {
            this.readableLineLength = !this.readableLineLength;
            this.setLocalPreference('readableLineLength', this.readableLineLength);
        },
        
        // Hide underscore folders toggle (hides _attachments, _templates, etc. from sidebar)
        toggleHideUnderscoreFolders() {
            this.hideUnderscoreFolders = !this.hideUnderscoreFolders;
            this.setLocalPreference('hideUnderscoreFolders', this.hideUnderscoreFolders);
        },

        // Tab inserts tab toggle (Tab key inserts tab character instead of changing focus)
        toggleTabInsertsTab() {
            this.tabInsertsTab = !this.tabInsertsTab;
            this.setLocalPreference('tabInsertsTab', this.tabInsertsTab);
        },

        // Hide / show only the sidebar PANEL (files, search, outline, etc.); the icon rail
        // stays put so users can still switch panels with one click after re-expanding.
        // Width is animated via CSS; sidebarWidth itself is intentionally NOT touched, so a
        // user's custom drag-resized width is restored automatically on expand.
        toggleSidebarPanel() {
            if (this.activePanel === 'settings') return;
            this.sidebarPanelCollapsed = !this.sidebarPanelCollapsed;
            this.setLocalPreference('sidebarPanelCollapsed', this.sidebarPanelCollapsed);
        },

        // Switch the active sidebar panel (Files / Search / Tags / Outline / Backlinks / Shared
        // / Settings) with smart toggle behaviour for the icon rail:
        //
        //   collapsed       + click any icon X  → expand + switch to X
        //   expanded, on Y  + click icon X      → switch to X (no collapse change)
        //   expanded, on X  + click icon X      → collapse (symmetric "click active to close")
        //
        // That third rule matches the VS Code / Cursor / JetBrains / Obsidian convention where
        // re-clicking the active sidebar icon hides the panel. Without it, the only way to
        // collapse would be the dedicated toggle button, which is fine but leaves an asymmetry.
        //
        // On mobile (≤768px) the desktop collapse is CSS-overridden, so the panel is always
        // visible; we deliberately skip toggling in that case so a one-off mobile tap doesn't
        // silently clear the user's persisted desktop preference.
        openSidebarPanel(panelName) {
            const isDesktop = window.innerWidth > 768;
            if (this.storyWorkspaceOpen) {
                // Sidebar destinations replace the story workspace in the
                // main canvas; never leave both page-level surfaces mounted.
                this.storyWorkspaceOpen = false;
                this.storyContextOpen = false;
                this.storyTaskDockOpen = false;
            }
            if (panelName === 'settings') {
                this.activePanel = panelName;
                if (isDesktop && this.sidebarPanelCollapsed) {
                    this.sidebarPanelCollapsed = false;
                    this.setLocalPreference('sidebarPanelCollapsed', false);
                }
                this.loadSettingsPageConfiguration();
                return;
            }
            if (isDesktop && this.activePanel === panelName && !this.sidebarPanelCollapsed) {
                this.toggleSidebarPanel();
                return;
            }
            this.activePanel = panelName;
            if (isDesktop && this.sidebarPanelCollapsed) {
                this.toggleSidebarPanel();
            }
            if (panelName === 'settings') this.loadSettingsPageConfiguration();
        },

        // Handle Tab key in editor (inserts tab if setting enabled; Shift+Tab outdents matching lines)
        handleTabKey(event) {
            if (!this.tabInsertsTab) return;

            const textarea = event.target;
            const start = textarea.selectionStart;
            const end = textarea.selectionEnd;

            if (event.shiftKey) {
                const result = applyEditorOutdent(this.noteContent, start, end);
                if (!result.changed) return;
                event.preventDefault();
                this.noteContent = result.text;
                this.$nextTick(() => {
                    textarea.selectionStart = result.selStart;
                    textarea.selectionEnd = result.selEnd;
                });
                this.autoSave();
                return;
            }

            event.preventDefault();
            this.noteContent = this.noteContent.substring(0, start) + '\t' + this.noteContent.substring(end);
            this.$nextTick(() => {
                textarea.selectionStart = textarea.selectionEnd = start + 1;
            });
            this.autoSave();
        },

        /**
         * Enter: continue blockquote / bullet / ordered list / task list; second Enter on empty item exits (see editor-markdown-continue.js).
         */
        handleEditorEnterKey(event) {
            if (typeof EditorMarkdownContinue === 'undefined') return;
            const textarea = event.target;
            if (!textarea || textarea.id !== 'note-editor') return;

            const result = EditorMarkdownContinue.tryEnter(
                this.noteContent,
                textarea.selectionStart,
                textarea.selectionEnd,
                event
            );
            if (!result.handled) return;

            event.preventDefault();
            this.noteContent = result.text;
            this.$nextTick(() => {
                textarea.selectionStart = textarea.selectionEnd = result.cursor;
            });
            this.autoSave();
            this.updateSyntaxHighlight();
        },

        // Sort mode configuration
        sortModes: ['a-z', 'z-a', 'newest', 'oldest', 'largest', 'smallest'],
        sortModeIcons: {
            'a-z': 'A↓',
            'z-a': 'Z↓',
            'newest': '🕐↓',
            'oldest': '🕐↑',
            'largest': '📄↓',
            'smallest': '📄↑'
        },

        // Cycle through sort modes
        cycleSortMode() {
            const currentIndex = this.sortModes.indexOf(this.sortMode);
            const nextIndex = (currentIndex + 1) % this.sortModes.length;
            this.sortMode = this.sortModes[nextIndex];
            localStorage.setItem('sortMode', this.sortMode);
            // Rebuild tree to apply new sort order
            this.buildFolderTree();
        },

        // Get current sort icon
        getSortIcon() {
            return this.sortModeIcons[this.sortMode] || 'A↓';
        },

        // Get sort comparator based on current mode (for notes)
        getSortComparator() {
            switch (this.sortMode) {
                case 'z-a':
                    return (a, b) => b.name.toLowerCase().localeCompare(a.name.toLowerCase());
                case 'newest':
                    return (a, b) => (b.modified || '').localeCompare(a.modified || '');
                case 'oldest':
                    return (a, b) => (a.modified || '').localeCompare(b.modified || '');
                case 'largest':
                    return (a, b) => (b.size || 0) - (a.size || 0);
                case 'smallest':
                    return (a, b) => (a.size || 0) - (b.size || 0);
                case 'a-z':
                default:
                    return (a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase());
            }
        },

        // Get sort comparator for folders (only A-Z/Z-A, others default to A-Z)
        getFolderSortComparator() {
            if (this.sortMode === 'z-a') {
                return (a, b) => b.name.toLowerCase().localeCompare(a.name.toLowerCase());
            }
            // Default: A-Z for all other modes
            return (a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase());
        },

        // Update syntax highlight overlay (debounced, called on input)
        updateSyntaxHighlight() {
            const shouldRender = Boolean(this.syntaxHighlightEnabled || this.storySemanticHighlightActive());
            clearTimeout(this.syntaxHighlightTimeout);
            if (!shouldRender) {
                const overlay = document.getElementById('syntax-overlay');
                if (overlay) overlay.innerHTML = '';
                return;
            }

            this.syntaxHighlightTimeout = setTimeout(() => {
                const overlay = document.getElementById('syntax-overlay');
                if (overlay) {
                    overlay.innerHTML = this.highlightMarkdown(this.noteContent);
                }
            }, 50); // 50ms debounce
        },
        
        // Sync overlay scroll with textarea. Per-note scroll restoration is captured separately
        // inside the _editorScrollHandler / _previewScrollHandler in setupScrollSync(), where
        // the existing isScrolling guard ensures we only record user-driven scrolls (not the
        // programmatic mirrors between panes), and where we have access to the pane the user
        // actually scrolled — important because the textarea's scroll event never fires in
        // preview-only mode (the textarea is display:none).
        syncOverlayScroll() {
            const textarea = document.getElementById('note-editor');
            const overlay = document.getElementById('syntax-overlay');
            if (textarea && overlay) {
                overlay.scrollTop = textarea.scrollTop;
                overlay.scrollLeft = textarea.scrollLeft;
            }
        },
        
        // Highlight markdown syntax
        highlightMarkdown(text) {
            if (!text) return '';

            const sourceText = String(text);
            const entityPlaceholders = [];
            let decoratedText = sourceText;
            const mentions = (this.storySemanticHighlightMentions?.() || [])
                .filter(mention => (
                    Number.isInteger(mention?.start)
                    && Number.isInteger(mention?.end)
                    && mention.start >= 0
                    && mention.end > mention.start
                    && mention.end <= sourceText.length
                ))
                .sort((left, right) => right.start - left.start || right.end - left.end);
            for (const mention of mentions) {
                const rawLabel = sourceText.slice(mention.start, mention.end);
                const placeholder = `\x00ENTITY${entityPlaceholders.length}\x00`;
                entityPlaceholders.push(
                    `<span class="${this.storySemanticMentionClass(mention)}" title="${this.escapeHtml(this.storySemanticMentionHover(mention))}">${this.escapeHtml(rawLabel)}</span>`
                );
                decoratedText = `${decoratedText.slice(0, mention.start)}${placeholder}${decoratedText.slice(mention.end)}`;
            }

            // Escape HTML after replacing only the display-layer ranges. The
            // textarea remains bound to sourceText, so this can never mutate
            // saved Markdown or author selection offsets.
            let html = this.escapeHtml(decoratedText);
            
            // Store code blocks and inline code with placeholders to protect from other patterns
            const codePlaceholders = [];
            
            // Code blocks FIRST - protect them before anything else
            html = html.replace(/(```[\s\S]*?```)/g, (match) => {
                codePlaceholders.push('<span class="md-codeblock">' + match + '</span>');
                return `\x00CODE${codePlaceholders.length - 1}\x00`;
            });
            
            // Frontmatter (must be at VERY start of document, not any line)
            if (html.startsWith('---\n')) {
                html = html.replace(/^(---\n[\s\S]*?\n---)/, (match) => {
                    codePlaceholders.push('<span class="md-frontmatter">' + match + '</span>');
                    return `\x00CODE${codePlaceholders.length - 1}\x00`;
                });
            }
            
            // Inline code - protect it
            html = html.replace(/`([^`\n]+)`/g, (match) => {
                codePlaceholders.push('<span class="md-code">' + match + '</span>');
                return `\x00CODE${codePlaceholders.length - 1}\x00`;
            });
            
            // Now apply other patterns (they won't match inside protected code)
            
            // Headings - capture the whitespace to preserve exact characters (tabs vs spaces)
            // This prevents cursor/selection misalignment
            html = html.replace(/^(#{1,6})(\s)(.*)$/gm, '<span class="md-heading">$1$2$3</span>');
            
            // Bold (must come before italic)
            html = html.replace(/\*\*([^*]+)\*\*/g, '<span class="md-bold">**$1**</span>');
            html = html.replace(/__([^_]+)__/g, '<span class="md-bold">__$1__</span>');
            
            // Italic
            html = html.replace(/(?<![*\\])\*([^*\n]+)\*(?!\*)/g, '<span class="md-italic">*$1*</span>');
            html = html.replace(/(?<![_\\])_([^_\n]+)_(?!_)/g, '<span class="md-italic">_$1_</span>');
            
            // Wikilinks [[...]]. Semantic state is derived from the explicit
            // StoryLink analysis only; ordinary prose remains untouched.
            let semanticReferenceIndex = 0;
            html = html.replace(/\[\[([^\]]+)\]\]/g, (match) => {
                const reference = this.storySemanticAnalysis?.references?.[semanticReferenceIndex++];
                const semanticClass = reference ? ` semantic-${reference.state}` : '';
                const title = reference ? ` title="${this.escapeHtml(this.storySemanticHover(reference))}"` : '';
                return `<span class="md-wikilink${semanticClass}"${title}>${match}</span>`;
            });
            
            // Links [text](url)
            html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<span class="md-link">[$1]</span><span class="md-link-url">($2)</span>');
            
            // Lists - use ([ \t]) to capture the space/tab and preserve exact characters
            // IMPORTANT: Don't add any characters (like \u200B) that aren't in the original,
            // as this breaks cursor/selection alignment between textarea and overlay
            html = html.replace(/^(\s*)([-*+])([ \t])(.*)$/gm, (match, indent, bullet, space, rest) => {
                return `${indent}<span class="md-list">${bullet}</span>${space}${rest}`;
            });
            html = html.replace(/^(\s*)(\d+\.)([ \t])(.*)$/gm, (match, indent, bullet, space, rest) => {
                return `${indent}<span class="md-list">${bullet}</span>${space}${rest}`;
            });
            
            // Blockquotes
            html = html.replace(/^(&gt;.*)$/gm, '<span class="md-blockquote">$1</span>');
            
            // Horizontal rules
            html = html.replace(/^([-*_]{3,})$/gm, '<span class="md-hr">$1</span>');
            
            // Restore protected code blocks
            html = html.replace(/\x00CODE(\d+)\x00/g, (match, index) => codePlaceholders[parseInt(index)]);

            // Restore entity decorations after Markdown transforms so a prose
            // mention remains visible inside bold/italic spans without being
            // interpreted as Markdown itself.
            html = html.replace(/\x00ENTITY(\d+)\x00/g, (match, index) => entityPlaceholders[parseInt(index)] || match);
            
            // Add trailing space to match textarea's phantom line for cursor
            // This ensures the overlay and textarea have the same content height
            html += '\n ';
            
            return html;
        },
        
        // Apply theme to document
        async applyTheme(themeId) {
            // Load theme CSS from file
            try {
                const response = await fetch(`/api/themes/${themeId}`);
                const data = await response.json();
                
                // Create or update style element
                let styleEl = document.getElementById('dynamic-theme');
                if (!styleEl) {
                    styleEl = document.createElement('style');
                    styleEl.id = 'dynamic-theme';
                    document.head.appendChild(styleEl);
                }
                styleEl.textContent = data.css;
                
                // Set data attribute for theme-specific selectors
                document.documentElement.setAttribute('data-theme', themeId);
                const themeType = /@theme-type:\s*(light|dark)/i.exec(data.css)?.[1] || 'dark';
                document.documentElement.setAttribute('data-theme-type', themeType.toLowerCase());
                
                // Load appropriate Highlight.js theme for code syntax highlighting
                const highlightTheme = document.getElementById('highlight-theme');
                if (highlightTheme) {
                    if (themeId === 'light') {
                        highlightTheme.href = '/static/vendor/highlight.js/styles/github.min.css';
                    } else {
                        // Use dark theme for dark/custom themes
                        highlightTheme.href = '/static/vendor/highlight.js/styles/github-dark.min.css';
                    }
                }
                
                // Re-render Mermaid diagrams with new theme if there's a current note
                if (this.currentNote) {
                    // Small delay to allow theme CSS to load
                    setTimeout(() => {
                        // Clear existing Mermaid renders
                        const previewContent = document.querySelector('.markdown-preview');
                        if (previewContent) {
                            const mermaidContainers = previewContent.querySelectorAll('.mermaid-rendered');
                            mermaidContainers.forEach(container => {
                                // Replace with the original code block for re-rendering
                                const parent = container.parentElement;
                                if (parent && container.dataset.originalCode) {
                                    const pre = document.createElement('pre');
                                    const code = document.createElement('code');
                                    code.className = 'language-mermaid';
                                    code.textContent = container.dataset.originalCode;
                                    pre.appendChild(code);
                                    parent.replaceChild(pre, container);
                                }
                            });
                        }
                        // Re-render with new theme
                        this.renderMermaid();
                    }, 100);
                }
                
                // Refresh graph if visible (longer delay to ensure CSS is applied)
                if (this.showGraph) {
                    setTimeout(() => this.initGraph(), 300);
                }
                
                // Update PWA theme-color meta tag to match current theme
                const themeColorMeta = document.querySelector('meta[name="theme-color"]');
                if (themeColorMeta) {
                    // Get the accent color from CSS variables
                    const accentColor = getComputedStyle(document.documentElement)
                        .getPropertyValue('--accent-primary').trim() || '#2563EB';
                    themeColorMeta.setAttribute('content', accentColor);
                }
            } catch (error) {
                console.error('Failed to load theme:', error);
            }
        },
        
        // ==================== INTERNATIONALIZATION ====================
        
        // Translation function - get translated string by key
        t(key, params = {}) {
            const keys = key.split('.');
            let value = this.translations;
            
            for (const k of keys) {
                value = value?.[k];
            }
            
            // Newer UI areas may not be translated in every locale yet. Fall
            // back to English before exposing a translation key to the user.
            if (typeof value !== 'string') {
                value = this.fallbackTranslations;
                for (const k of keys) {
                    value = value?.[k];
                }
            }

            if (typeof value !== 'string') {
                return key;
            }
            
            // Replace {{param}} placeholders
            return value.replace(/\{\{(\w+)\}\}/g, (_, name) => params[name] ?? `{{${name}}}`);
        },
        
        /**
         * Non-blocking toast (replaces window.alert). Types map to theme CSS variables.
         * @param {string} message
         * @param {{ type?: 'error'|'warning'|'info'|'success', durationMs?: number }} [options]
         * @returns {number|undefined} toast id
         */
        toast(message, options = {}) {
            if (typeof message !== 'string' || !message) return;
            const type = ['error', 'warning', 'info', 'success'].includes(options.type)
                ? options.type
                : 'info';
            let durationMs = options.durationMs;
            if (durationMs == null || typeof durationMs !== 'number' || durationMs < 0) {
                durationMs = type === 'error' ? CONFIG.TOAST_DURATION_ERROR_MS
                    : type === 'warning' ? CONFIG.TOAST_DURATION_WARNING_MS
                        : type === 'success' ? CONFIG.TOAST_DURATION_SUCCESS_MS
                            : CONFIG.TOAST_DURATION_INFO_MS;
            }
            const id = ++this._toastIdSeq;
            const entry = { id, message, type, _tid: null };
            window.dispatchEvent(new CustomEvent('storyide:toast', {
                detail: { message, type, durationMs, source: 'noteapp' }
            }));
            this.toasts.push(entry);
            while (this.toasts.length > CONFIG.TOAST_MAX_VISIBLE) {
                const first = this.toasts.shift();
                if (first && first._tid) clearTimeout(first._tid);
            }
            entry._tid = setTimeout(() => this.dismissToast(id), durationMs);
            return id;
        },
        
        dismissToast(id) {
            const idx = this.toasts.findIndex((t) => t.id === id);
            if (idx === -1) return;
            const entry = this.toasts[idx];
            if (entry._tid) {
                clearTimeout(entry._tid);
                entry._tid = null;
            }
            this.toasts.splice(idx, 1);
        },
        
        /**
         * Get localized error message from FilenameValidator result
         * @param {object} validation - The validation result from FilenameValidator
         * @param {string} type - 'note' or 'folder'
         * @returns {string} Localized error message
         */
        getValidationErrorMessage(validation, type = 'note') {
            switch (validation.error) {
                case 'empty':
                    return type === 'note' 
                        ? this.t('notes.empty_name') 
                        : this.t('folders.invalid_name');
                case 'forbidden_chars':
                    return this.t('validation.forbidden_chars', { 
                        chars: validation.forbiddenChars 
                    });
                case 'reserved_name':
                    return this.t('validation.reserved_name');
                case 'invalid_dot':
                    return this.t('validation.invalid_dot');
                case 'trailing_dot_space':
                    return this.t('validation.trailing_dot_space');
                default:
                    return type === 'note' 
                        ? this.t('notes.invalid_name') 
                        : this.t('folders.invalid_name');
            }
        },
        
        // Load available locales from backend
        async loadAvailableLocales() {
            try {
                const response = await fetch('/api/locales');
                const data = await response.json();
                this.availableLocales = data.locales || [];
            } catch (error) {
                console.error('Failed to load available locales:', error);
                this.availableLocales = [{ code: 'en-US', name: 'English', flag: '🇺🇸' }];
            }
        },
        
        // Load translations for a specific locale
        async loadLocale(localeCode = null) {
            const targetLocale = localeCode || localStorage.getItem('locale') || ((navigator.language || '').toLowerCase().startsWith('zh') ? 'zh-CN' : 'en-US');
            
            try {
                const response = await fetch(`/api/locales/${targetLocale}`);
                if (response.ok) {
                    this.translations = await response.json();
                    this.currentLocale = targetLocale;
                    this.setLocalPreference('locale', targetLocale);
                    window.__preloadedTranslations = this.translations;
                    document.documentElement.lang = targetLocale.split('-')[0];
                    window.dispatchEvent(new CustomEvent('storyide-locale-changed', {
                        detail: { locale: targetLocale }
                    }));
                } else if (targetLocale !== 'en-US') {
                    // Fallback to en-US if requested locale not found
                    await this.loadLocale('en-US');
                }
            } catch (error) {
                console.error('Failed to load locale:', error);
                // If en-US also fails, translations will be empty and t() will return keys
                if (targetLocale !== 'en-US') {
                    await this.loadLocale('en-US');
                }
            }
        },
        
        // Change locale and reload translations
        async changeLocale(localeCode) {
            await this.loadLocale(localeCode);
        },
        
        // ==================== END INTERNATIONALIZATION ====================
        
        // Load all notes. Pass {silent: true} from error-recovery paths so the
        // 800ms loading overlay never appears on background re-syncs.
        async loadNotes({ silent = false, projectId = this.storyProjectId, requestSeq = null } = {}) {
            if (!this.storyProjectReady() || !projectId) {
                this.clearProjectDocumentState();
                return false;
            }
            const effectiveRequestSeq = requestSeq === null
                ? this._projectWorkspaceRequestSeq
                : requestSeq;
            this.notesLoading = true;
            clearTimeout(this._notesLoadingOverlayTimer);
            if (!silent) {
                this._notesLoadingOverlayTimer = setTimeout(() => {
                    if (this.notesLoading && this.notes.length === 0 && this.allFolders.length === 0) {
                        this.notesLoadingShowOverlay = true;
                    }
                }, 800);
            }
            try {
                const response = await fetch(this.projectApiUrl('/api/notes', projectId));
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                const data = await response.json();
                if (!this.projectSessionIsActive(projectId, effectiveRequestSeq)) return false;
                this.notes = data.notes;
                this.allFolders = data.folders || [];
                this.projectRoot = data.project_root || { id: projectId, path: '' };
                this.projectRootExpanded = true;
                this.buildNoteLookupMaps();
                this.buildFolderTree();
                return await this.loadTags({ projectId, requestSeq: effectiveRequestSeq });
            } catch (error) {
                ErrorHandler.handle('load notes', error);
                return false;
            } finally {
                if (this.projectSessionIsActive(projectId, effectiveRequestSeq)) {
                    clearTimeout(this._notesLoadingOverlayTimer);
                    this.notesLoading = false;
                    this.notesLoadingShowOverlay = false;
                }
            }
        },
        
        // Build lookup maps for O(1) wikilink resolution
        buildNoteLookupMaps() {
            // Clear existing maps
            this._noteLookup.byPath.clear();
            this._noteLookup.byPathLower.clear();
            this._noteLookup.byName.clear();
            this._noteLookup.byNameLower.clear();
            this._noteLookup.byEndPath.clear();
            this._mediaLookup.clear();
            
            const setFirst = (map, key, value) => {
                if (!map.has(key)) map.set(key, value);
            };
            
            for (const note of this.notes) {
                const path = note.path;
                const pathLower = path.toLowerCase();
                const name = note.name;
                const nameLower = name.toLowerCase();
                
                // Handle media files separately - build media lookup map
                if (note.type !== 'note') {
                    // Map filename WITH extension (case-insensitive) to full path
                    // Use path to get filename with extension (note.name is stem without extension)
                    const filenameWithExt = path.split('/').pop().toLowerCase();
                    // First match wins if there are duplicates
                    if (!this._mediaLookup.has(filenameWithExt)) {
                        this._mediaLookup.set(filenameWithExt, path);
                    }
                    continue;
                }
                
                // Notes only from here
                const nameWithoutMd = name.replace(/\.md$/i, '');
                const nameWithoutMdLower = nameWithoutMd.toLowerCase();
                const urlPath = path.replace(/\.md$/i, '');
                
                // Store all variations for fast lookup. The value is the note's URL
                // path, so a wikilink can be resolved to a href and not just tested
                // for existence. Name keys collide when two folders hold the same
                // note name, so first match wins, the same rule the media map above
                // and the name lookup in handleInternalLink already use.
                setFirst(this._noteLookup.byPath, path, urlPath);
                setFirst(this._noteLookup.byPath, urlPath, urlPath);
                setFirst(this._noteLookup.byPathLower, pathLower, urlPath);
                setFirst(this._noteLookup.byPathLower, pathLower.replace(/\.md$/i, ''), urlPath);
                setFirst(this._noteLookup.byName, name, urlPath);
                setFirst(this._noteLookup.byName, nameWithoutMd, urlPath);
                setFirst(this._noteLookup.byNameLower, nameLower, urlPath);
                setFirst(this._noteLookup.byNameLower, nameWithoutMdLower, urlPath);
                
                // End path matching (for /folder/note style links)
                setFirst(this._noteLookup.byEndPath, '/' + nameWithoutMdLower, urlPath);
                setFirst(this._noteLookup.byEndPath, '/' + nameLower, urlPath);
            }
        },
        
        // Resolve a wikilink target to the target note's URL path (O(1) lookup)
        // Returns the path without its .md extension, or null when nothing matches
        resolveWikiLink(linkTarget) {
            const targetLower = linkTarget.toLowerCase();
            
            // Check all lookup maps
            return (
                this._noteLookup.byPath.get(linkTarget) ??
                this._noteLookup.byPath.get(linkTarget + '.md') ??
                this._noteLookup.byPathLower.get(targetLower) ??
                this._noteLookup.byPathLower.get(targetLower + '.md') ??
                this._noteLookup.byName.get(linkTarget) ??
                this._noteLookup.byNameLower.get(targetLower) ??
                this._noteLookup.byEndPath.get('/' + targetLower) ??
                this._noteLookup.byEndPath.get('/' + targetLower + '.md') ??
                null
            );
        },
        
        // Fast O(1) check if a wikilink target exists
        wikiLinkExists(linkTarget) {
            return this.resolveWikiLink(linkTarget) !== null;
        },
        
        // Resolve media wikilink to full path (O(1) lookup)
        // Returns the full path if found, null otherwise
        resolveMediaWikilink(mediaName) {
            const nameLower = mediaName.toLowerCase();
            return this._mediaLookup.get(nameLower) || null;
        },
        
        // Resolve a Markdown image path to a vault-relative path (forward slashes).
        // Relative paths use the note file's directory as base (same rules as CommonMark / browsers).
        // A leading "/" (not "//") means vault-root-relative.
        resolveMarkdownMediaPathForNote(noteVaultPath, rawSrc) {
            const pathPart = rawSrc.split('#')[0].split('?')[0];
            if (!pathPart) return '';
            if (pathPart.startsWith('/') && !pathPart.startsWith('//')) {
                return pathPart.replace(/^\/+/, '');
            }
            if (!noteVaultPath) {
                return pathPart;
            }
            const dir = noteVaultPath.includes('/')
                ? noteVaultPath.slice(0, noteVaultPath.lastIndexOf('/'))
                : '';
            const base = `https://vn.invalid/${dir ? `${dir}/` : ''}`;
            try {
                const u = new URL(pathPart, base);
                let p = u.pathname;
                if (p.startsWith('/')) p = p.slice(1);
                return p.split('/').filter(seg => seg !== '').map(seg => {
                    try {
                        return decodeURIComponent(seg);
                    } catch (e) {
                        return seg;
                    }
                }).join('/');
            } catch (e) {
                return pathPart;
            }
        },
        
        encodeVaultRelativePathForMediaApi(vaultRelativePath) {
            if (!vaultRelativePath) return '';
            return vaultRelativePath.split('/').map(segment => {
                try {
                    return encodeURIComponent(decodeURIComponent(segment));
                } catch (e) {
                    return encodeURIComponent(segment);
                }
            }).join('/');
        },
        
        // Load all tags
        async loadTags({ projectId = this.storyProjectId, requestSeq = null } = {}) {
            if (!this.storyProjectReady() || !projectId) {
                this.allTags = {};
                return false;
            }
            const effectiveRequestSeq = requestSeq === null
                ? this._projectWorkspaceRequestSeq
                : requestSeq;
            try {
                const response = await fetch(this.projectApiUrl('/api/tags', projectId));
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                const data = await response.json();
                if (!this.projectSessionIsActive(projectId, effectiveRequestSeq)) return false;
                this.allTags = data.tags || {};
                return true;
            } catch (error) {
                ErrorHandler.handle('load tags', error, false); // Optional: no toast
                return false;
            }
        },

        updateTagsInContent(content, tags) {
            const newline = String(content || '').includes('\r\n') ? '\r\n' : '\n';
            const source = String(content || '');
            const lines = source.split(/\r?\n/);
            const serialized = `tags: ${JSON.stringify(tags)}`;
            let frontmatterEnd = -1;
            if (lines[0]?.trim() === '---') {
                frontmatterEnd = lines.slice(1).findIndex(line => line.trim() === '---');
                if (frontmatterEnd >= 0) frontmatterEnd += 1;
            }
            if (frontmatterEnd < 0) {
                const body = source ? `${source}${source.endsWith(newline) ? '' : newline}` : '';
                return ['---', serialized, '---', body].join(newline);
            }
            const tagIndex = lines.slice(1, frontmatterEnd).findIndex(line => /^\s*tags\s*:/i.test(line));
            if (tagIndex >= 0) {
                const absoluteIndex = tagIndex + 1;
                lines[absoluteIndex] = serialized;
                let nextIndex = absoluteIndex + 1;
                while (nextIndex < frontmatterEnd && /^\s*-\s+/.test(lines[nextIndex])) {
                    lines.splice(nextIndex, 1);
                    frontmatterEnd -= 1;
                }
            } else {
                lines.splice(1, 0, serialized);
            }
            return lines.join(newline);
        },

        async updateCurrentNoteTags(add = [], remove = []) {
            if (!this.currentNote || !this.requireProjectForDocumentAction() || this.noteTagBusy) return;
            const current = this.getMetadataTags().map(tag => String(tag).trim()).filter(Boolean);
            const removeSet = new Set(remove.map(tag => String(tag).trim()).filter(Boolean));
            const next = [...new Set([
                ...current.filter(tag => !removeSet.has(tag)),
                ...add.map(tag => String(tag).trim()).filter(Boolean)
            ])];
            if (JSON.stringify(current) === JSON.stringify(next)) return;
            const encodedPath = this.currentNote.split('/').map(segment => encodeURIComponent(segment)).join('/');
            this.noteTagBusy = true;
            try {
                const response = await fetch(this.projectApiUrl(`/api/notes/${encodedPath}/tags`), {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        add: add.map(tag => String(tag).trim()).filter(Boolean),
                        remove: [...removeSet]
                    })
                });
                const payload = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(payload.detail || this.t('tags.update_failed'));
                const updatedTags = payload.tags || next;
                this.noteContent = this.updateTagsInContent(this.noteContent, updatedTags);
                this.parseMetadata();
                this.notes = this.notes.map(note => note.path === this.currentNote
                    ? { ...note, tags: updatedTags }
                    : note);
                await this.loadTags();
                if (this.showGraph) this.initGraph();
                this.toast(this.t('tags.updated'), { type: 'success' });
            } catch (error) {
                this.toast(error.message || this.t('tags.update_failed'), { type: 'error' });
            } finally {
                this.noteTagBusy = false;
            }
        },

        async addCurrentNoteTag() {
            const tag = this.noteTagDraft.trim();
            if (!tag) return;
            await this.updateCurrentNoteTags([tag], []);
            this.noteTagDraft = '';
        },

        async removeCurrentNoteTag(tag) {
            await this.updateCurrentNoteTags([], [tag]);
        },
        
        // Debounced tag reload (prevents excessive API calls during typing)
        loadTagsDebounced() {
            // Clear existing timeout
            if (this.tagReloadTimeout) {
                clearTimeout(this.tagReloadTimeout);
            }
            
            // Set new timeout - reload tags 2 seconds after last save
            this.tagReloadTimeout = setTimeout(() => {
                this.loadTags();
            }, 2000);
        },
        
        // Toggle tag selection for filtering
        toggleTag(tag) {
            const index = this.selectedTags.indexOf(tag);
            if (index > -1) {
                this.selectedTags.splice(index, 1);
            } else {
                this.selectedTags.push(tag);
            }
            
            // Apply unified filtering
            this.applyFilters();
        },
        
        // ========================================================================
        // Template Methods
        // ========================================================================
        
        // Load available templates from _templates folder
        async loadTemplates({ projectId = this.storyProjectId, requestSeq = null } = {}) {
            if (!this.storyProjectReady() || !projectId) {
                this.availableTemplates = [];
                return false;
            }
            const effectiveRequestSeq = requestSeq === null
                ? this._projectWorkspaceRequestSeq
                : requestSeq;
            try {
                const response = await fetch(this.projectApiUrl('/api/templates', projectId));
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                const data = await response.json();
                if (!this.projectSessionIsActive(projectId, effectiveRequestSeq)) return false;
                this.availableTemplates = data.templates || [];
                return true;
            } catch (error) {
                ErrorHandler.handle('load templates', error, false); // Optional: no toast
                return false;
            }
        },
        
        // Create a new note from a template
        async createNoteFromTemplate() {
            if (!this.requireProjectForDocumentAction('template')) return false;
            if (!this.selectedTemplate || !this.newTemplateNoteName.trim()) {
                return false;
            }
            
            try {
                // Validate the note name
                const validation = FilenameValidator.validateFilename(this.newTemplateNoteName);
                if (!validation.valid) {
                    this.toast(this.getValidationErrorMessage(validation, 'note'), { type: 'warning' });
                    return;
                }
                
                // Determine the note path based on dropdown context
                let notePath = validation.sanitized;
                if (!notePath.endsWith('.md')) {
                    notePath += '.md';
                }
                
                const targetFolder = this.inferredNewItemTargetFolder();
                
                // If we have a target folder, create note in that folder
                if (targetFolder) {
                    notePath = `${targetFolder}/${notePath}`;
                }
                
                // CRITICAL: Check if note already exists
                const existingNote = this.notes.find(note => note.path === notePath);
                if (existingNote) {
                    this.toast(this.t('notes.already_exists', { name: validation.sanitized }), { type: 'warning' });
                    return;
                }
                
                // Optimistic stub: add empty entry so sidebar updates instantly.
                // Server rendering may inject content/tags; loadNote() fetches the
                // real body and tags are refreshed via loadTagsDebounced below.
                this._optimisticAddNote(notePath, { content: '' });
                const folderPart = notePath.includes('/') ? notePath.substring(0, notePath.lastIndexOf('/')) : '';
                if (folderPart) this.expandedFolders.add(folderPart);
                this._rebuildTreeAfterMutation();
                
                try {
                    const response = await fetch(this.projectApiUrl('/api/templates/create-note'), {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            templateName: this.selectedTemplate,
                            notePath: notePath
                        })
                    });
                    if (!response.ok) {
                        const error = await response.json();
                        throw new Error(error.detail || this.t('templates.create_failed'));
                    }
                    const data = await response.json();
                    
                    this.lastUsedTemplate = this.selectedTemplate;
                    try { localStorage.setItem('lastUsedTemplate', this.selectedTemplate); } catch (_) {}
                    
                    this.showTemplateModal = false;
                    this.selectedTemplate = '';
                    this.newTemplateNoteName = '';
                    
                    await this.loadNote(data.path);
                    this.focusEditorForNewNote();
                    this.loadTagsDebounced();
                } catch (err) {
                    this.toast(err.message || this.t('templates.create_failed'), { type: 'error' });
                    await this.loadNotes({ silent: true });
                }
            } catch (error) {
                ErrorHandler.handle('create note from template', error);
            }
        },
        
        // Clear all tag filters
        clearTagFilters() {
            this.selectedTags = [];
            
            // Apply unified filtering
            this.applyFilters();
        },
        
        // ========================================================================
        // Outline (TOC) Methods
        // ========================================================================
        
        // Extract headings from markdown content for the outline
        extractOutline(content) {
            if (!content) {
                this.outline = [];
                this.backlinks = [];
                return;
            }
            
            const headings = [];
            const lines = content.split('\n');
            const slugCounts = {}; // Track duplicate slugs
            
            // Skip frontmatter and code blocks
            let inFrontmatter = false;
            let inCodeBlock = false;
            
            for (let i = 0; i < lines.length; i++) {
                const line = lines[i];
                
                // Handle frontmatter
                if (i === 0 && line.trim() === '---') {
                    inFrontmatter = true;
                    continue;
                }
                if (inFrontmatter) {
                    if (line.trim() === '---') {
                        inFrontmatter = false;
                    }
                    continue;
                }
                
                // Handle fenced code blocks (``` or ~~~)
                if (line.trim().startsWith('```') || line.trim().startsWith('~~~')) {
                    inCodeBlock = !inCodeBlock;
                    continue;
                }
                if (inCodeBlock) {
                    continue;
                }
                
                // Match heading lines (# to ######)
                const match = line.match(/^(#{1,6})\s+(.+)$/);
                if (match) {
                    const level = match[1].length;
                    const text = match[2].trim();
                    
                    // Generate slug (GitHub-style)
                    let slug = text
                        .toLowerCase()
                        .replace(/[^\w\s-]/g, '') // Remove special chars
                        .replace(/\s+/g, '-')     // Spaces to dashes
                        .replace(/-+/g, '-');     // Multiple dashes to single
                    
                    // Handle duplicate slugs
                    if (slugCounts[slug] !== undefined) {
                        slugCounts[slug]++;
                        slug = `${slug}-${slugCounts[slug]}`;
                    } else {
                        slugCounts[slug] = 0;
                    }
                    
                    headings.push({
                        level,
                        text,
                        slug,
                        line: i + 1 // 1-indexed line number
                    });
                }
            }
            
            this.outline = headings;
        },
        
        // Scroll to a heading in the editor or preview
        scrollToHeading(heading) {
            if (this.viewMode === 'preview' || this.viewMode === 'split') {
                // In preview/split mode, scroll the preview pane
                const preview = document.querySelector('.markdown-preview');
                if (preview) {
                    // Find the heading element by text content (more reliable than ID)
                    const headingElements = preview.querySelectorAll('h1, h2, h3, h4, h5, h6');
                    for (const el of headingElements) {
                        if (el.textContent.trim() === heading.text) {
                            el.scrollIntoView({ behavior: 'smooth', block: 'start' });
                            // Add a brief highlight effect
                            el.style.transition = 'background-color 0.3s';
                            el.style.backgroundColor = 'var(--accent-light)';
                            setTimeout(() => {
                                el.style.backgroundColor = '';
                            }, 1000);
                            return;
                        }
                    }
                }
            }
            
            if (this.viewMode === 'edit' || this.viewMode === 'split') {
                // In edit/split mode, scroll the editor to the line
                const textarea = document.querySelector('.editor-textarea');
                if (textarea && heading.line) {
                    const lines = textarea.value.split('\n');
                    let charPos = 0;
                    
                    // Calculate character position of the heading line
                    for (let i = 0; i < heading.line - 1 && i < lines.length; i++) {
                        charPos += lines[i].length + 1; // +1 for newline
                    }
                    
                    // Set cursor position and scroll
                    textarea.focus();
                    textarea.setSelectionRange(charPos, charPos);
                    
                    // Calculate scroll position (approximate)
                    const lineHeight = parseFloat(getComputedStyle(textarea).lineHeight) || 24;
                    const scrollTop = (heading.line - 1) * lineHeight - textarea.clientHeight / 3;
                    textarea.scrollTop = Math.max(0, scrollTop);
                }
            }
        },

        // Navigate to a backlink (note that links to current note)
        navigateToBacklink(backlinkPath) {
            this.loadNote(backlinkPath);
        },
        
        // Unified filtering logic combining tags and text search
        async applyFilters() {
            if (!this.storyProjectReady()) {
                this.isSearching = false;
                this.searchResults = [];
                return;
            }
            const hasTextSearch = this.isSearchable();
            const hasTagFilter = this.selectedTags.length > 0;
            
            // Case 1: No filters at all → show full folder tree
            if (!hasTextSearch && !hasTagFilter) {
                this.isSearching = false;
                this.searchResults = [];
                this.currentSearchHighlight = '';
                this.clearSearchHighlights();
                this.buildFolderTree();
                return;
            }
            
            // Case 2: Only tag filter → convert to flat list of matching notes
            if (hasTagFilter && !hasTextSearch) {
                this.isSearching = false;
                this.searchResults = this.notes.filter(note => 
                    note.type === 'note' && this.noteMatchesTags(note)
                );
                this.currentSearchHighlight = '';
                this.clearSearchHighlights();
                return;
            }
            
            // Case 3: Text search (with or without tag filter)
            if (hasTextSearch) {
                this.isSearching = true;
                try {
                    const response = await fetch(this.projectApiUrl(`/api/search?q=${encodeURIComponent(this.searchQuery)}`));
                    const data = await response.json();
                    
                    // Apply tag filtering to search results if tags are selected
                    let results = data.results;
                    if (hasTagFilter) {
                        results = results.filter(result => {
                            const note = this.notes.find(n => n.path === result.path);
                            return note ? this.noteMatchesTags(note) : false;
                        });
                    }
                    
                    this.searchResults = results;
                    
                    // Highlight search term in current note if open
                    if (this.currentNote && this.noteContent) {
                        this.currentSearchHighlight = this.searchQuery;
                        this.$nextTick(() => {
                            this.highlightSearchTerm(this.searchQuery, false);
                        });
                    }
                } catch (error) {
                    console.error('Search failed:', error);
                    this.searchResults = [];
                } finally {
                    this.isSearching = false;
                }
            }
        },
        
        // Check if a note matches selected tags (AND logic)
        noteMatchesTags(note) {
            if (this.selectedTags.length === 0) {
                return true; // No filter active
            }
            if (!note.tags || note.tags.length === 0) {
                return false; // Note has no tags but filter is active
            }
            // Check if note has ALL selected tags (AND logic)
            return this.selectedTags.every(tag => note.tags.includes(tag));
        },
        
        // Get all tags sorted by name
        get sortedTags() {
            return Object.entries(this.allTags).sort((a, b) => a[0].localeCompare(b[0]));
        },
        
        // Get tags for current note
        get currentNoteTags() {
            if (!this.currentNote) return [];
            const note = this.notes.find(n => n.path === this.currentNote);
            return note && note.tags ? note.tags : [];
        },
        
        // ==================== FAVORITES ====================
        
        // Save favorites to localStorage
        saveFavorites() {
            try {
                localStorage.setItem('noteFavorites', JSON.stringify(this.favorites));
            } catch (e) {
                console.warn('Could not save favorites to localStorage');
            }
        },
        
        // Check if a note is favorited (O(1) lookup)
        isFavorite(notePath) {
            return this.favoritesSet.has(notePath);
        },
        
        // Toggle favorite status for a note
        toggleFavorite(notePath = null) {
            const path = notePath || this.currentNote;
            if (!path) return;
            
            if (this.favoritesSet.has(path)) {
                // Remove from favorites
                this.favorites = this.favorites.filter(f => f !== path);
            } else {
                // Add to favorites
                this.favorites = [...this.favorites, path];
            }
            // Recreate Set from array for consistency
            this.favoritesSet = new Set(this.favorites);
            this.saveFavorites();
        },
        
        // Get favorite notes with full details (for display)
        get favoriteNotes() {
            return this.favorites
                .map(path => {
                    // Find note by exact path or case-insensitive match
                    let note = this.notes.find(n => n.path === path);
                    if (!note) {
                        note = this.notes.find(n => n.path.toLowerCase() === path.toLowerCase());
                    }
                    if (!note) return null;
                    return {
                        path: note.path, // Use actual path from notes (fixes case issues)
                        name: note.path.split('/').pop().replace('.md', ''),
                        folder: note.folder || ''
                    };
                })
                .filter(Boolean); // Remove nulls (deleted notes)
        },
        
        saveFavoritesExpanded() {
            try {
                localStorage.setItem('favoritesExpanded', this.favoritesExpanded.toString());
            } catch (e) {
                console.error('Error saving favorites expanded state:', e);
            }
        },
        
        // Get current note's last modified time as relative string
        get lastEditedText() {
            if (!this.currentNote) return '';
            const note = this.notes.find(n => n.path === this.currentNote);
            if (!note || !note.modified) return '';
            
            const modified = new Date(note.modified);
            const now = new Date();
            const diffMs = now - modified;
            const diffSecs = Math.floor(diffMs / 1000);
            const diffMins = Math.floor(diffSecs / 60);
            const diffHours = Math.floor(diffMins / 60);
            const diffDays = Math.floor(diffHours / 24);
            
            if (diffSecs < 60) return this.t('editor.just_now');
            if (diffMins < 60) return this.t('editor.minutes_ago', { count: diffMins });
            if (diffHours < 24) return this.t('editor.hours_ago', { count: diffHours });
            if (diffDays < 7) return this.t('editor.days_ago', { count: diffDays });
            
            // For older dates, show the date in selected locale
            return modified.toLocaleDateString(this.currentLocale, { month: 'short', day: 'numeric' });
        },
        
        // Parse tags from markdown content (matches backend logic)
        parseTagsFromContent(content) {
            if (!content || !content.trim().startsWith('---')) {
                return [];
            }
            
            try {
                const lines = content.split('\n');
                if (lines[0].trim() !== '---') return [];
                
                // Find closing ---
                let endIdx = -1;
                for (let i = 1; i < lines.length; i++) {
                    if (lines[i].trim() === '---') {
                        endIdx = i;
                        break;
                    }
                }
                
                if (endIdx === -1) return [];
                
                const frontmatterLines = lines.slice(1, endIdx);
                const tags = [];
                let inTagsList = false;
                
                for (const line of frontmatterLines) {
                    const stripped = line.trim();
                    
                    // Check for inline array: tags: [tag1, tag2]
                    if (stripped.startsWith('tags:')) {
                        const rest = stripped.substring(5).trim();
                        if (rest.startsWith('[') && rest.endsWith(']')) {
                            const tagsStr = rest.substring(1, rest.length - 1);
                            const rawTags = tagsStr.split(',').map(t => t.trim());
                            tags.push(...rawTags.filter(t => t).map(t => t.toLowerCase()));
                            break;
                        } else if (rest) {
                            tags.push(rest.toLowerCase());
                            break;
                        } else {
                            inTagsList = true;
                        }
                    } else if (inTagsList) {
                        if (stripped.startsWith('-')) {
                            const tag = stripped.substring(1).trim();
                            if (tag && !tag.startsWith('#')) {
                                tags.push(tag.toLowerCase());
                            }
                        } else if (stripped && !stripped.startsWith('#')) {
                            break;
                        }
                    }
                }
                
                return [...new Set(tags)].sort();
            } catch (e) {
                console.error('Error parsing tags:', e);
                return [];
            }
        },
        
        // Build folder tree structure
        buildFolderTree() {
            const tree = {};
            
            // Add ALL folders from backend (including empty ones)
            this.allFolders.forEach(folderPath => {
                const parts = folderPath.split('/');
                let current = tree;
                
                parts.forEach((part, index) => {
                    const fullPath = parts.slice(0, index + 1).join('/');
                    
                    if (!current[part]) {
                        current[part] = {
                            name: part,
                            path: fullPath,
                            children: {},
                            notes: []
                        };
                    }
                    current = current[part].children;
                });
            });
            
            // Add ALL notes to their folders (no filtering - tree only shown when no filters active)
            this.notes.forEach(note => {
                if (!note.folder) {
                    // Root level note
                    if (!tree['__root__']) {
                        tree['__root__'] = {
                            name: '',
                            path: '',
                            children: {},
                            notes: []
                        };
                    }
                    tree['__root__'].notes.push(note);
                } else {
                    // Navigate to the folder and add note
                    const parts = note.folder.split('/');
                    let current = tree;
                    
                    for (let i = 0; i < parts.length; i++) {
                        if (!current[parts[i]]) {
                            current[parts[i]] = {
                                name: parts[i],
                                path: parts.slice(0, i + 1).join('/'),
                                children: {},
                                notes: []
                            };
                        }
                        if (i === parts.length - 1) {
                            current[parts[i]].notes.push(note);
                        } else {
                            current = current[parts[i]].children;
                        }
                    }
                }
            });
            
            // Sort all notes arrays alphabetically (create new sorted arrays for reactivity)
            const sortNotes = (obj) => {
                if (obj.notes && obj.notes.length > 0) {
                    // Create a new sorted array instead of mutating for Alpine reactivity
                    obj.notes = [...obj.notes].sort(this.getSortComparator());
                }
                if (obj.children && Object.keys(obj.children).length > 0) {
                    Object.values(obj.children).forEach(child => sortNotes(child));
                }
            };
            
            // Sort notes in root (create new array for reactivity)
            if (tree['__root__'] && tree['__root__'].notes) {
                tree['__root__'].notes = [...tree['__root__'].notes].sort(this.getSortComparator());
            }
            
            // Sort notes in all folders
            Object.values(tree).forEach(folder => {
                if (folder.path !== undefined) { // Skip __root__ as it was already sorted
                    sortNotes(folder);
                }
            });
            
            // Calculate and cache note counts recursively (for performance)
            const calculateNoteCounts = (folderNode) => {
                const directNotes = folderNode.notes ? folderNode.notes.length : 0;
                
                if (!folderNode.children || Object.keys(folderNode.children).length === 0) {
                    folderNode.noteCount = directNotes;
                    return directNotes;
                }
                
                const childNotesCount = Object.values(folderNode.children).reduce(
                    (total, child) => total + calculateNoteCounts(child),
                    0
                );
                
                folderNode.noteCount = directNotes + childNotesCount;
                return folderNode.noteCount;
            };
            
            // Calculate note counts for all folders
            Object.values(tree).forEach(folder => {
                if (folder.path !== undefined || folder === tree['__root__']) {
                    calculateNoteCounts(folder);
                }
            });
            
            // Invalidate homepage cache when tree is rebuilt
            this._homepageCache = {
                folderPath: null,
                notes: null,
                folders: null,
                breadcrumb: null
            };
            
            // Assign new tree (Alpine will detect the change)
            this.folderTree = tree;
        },
        
        // =====================================================================
        // OPTIMISTIC MUTATION HELPERS
        // Mirror server-side index updates locally so file ops feel instant on
        // big vaults. Mutations apply the change to this.notes/this.allFolders
        // immediately, fire the request, and on error fall back to
        // loadNotes({silent: true}) to resync from disk.
        // =====================================================================
        
        _isoNow() {
            return new Date().toISOString();
        },
        
        _folderFromPath(path) {
            const i = path.lastIndexOf('/');
            return i === -1 ? '' : path.substring(0, i);
        },
        
        _filenameFromPath(path) {
            return path.split('/').pop();
        },
        
        _inferTypeFromPath(path) {
            const m = /\.([^./]+)$/.exec(path);
            const ext = m ? m[1].toLowerCase() : '';
            if (ext === 'md' || ext === '') return 'note';
            if (['png', 'jpg', 'jpeg', 'gif', 'svg', 'webp'].includes(ext)) return 'image';
            if (['mp3', 'wav', 'ogg', 'm4a', 'flac'].includes(ext)) return 'audio';
            if (['mp4', 'webm', 'mov', 'avi'].includes(ext)) return 'video';
            if (ext === 'pdf') return 'document';
            return 'note';
        },
        
        // Refresh sidebar tree + wikilink lookup maps after any optimistic update.
        _rebuildTreeAfterMutation() {
            this.buildNoteLookupMaps();
            this.buildFolderTree();
        },
        
        // Add a note/media file to the local list. No-op if already present.
        _optimisticAddNote(path, { content = '', type = null, size = null } = {}) {
            if (this.notes.some(n => n.path === path)) return;
            const inferredType = type || this._inferTypeFromPath(path);
            const filename = this._filenameFromPath(path);
            const name = inferredType === 'note' ? filename.replace(/\.md$/i, '') : filename;
            this.notes.push({
                path,
                name,
                folder: this._folderFromPath(path),
                type: inferredType,
                size: size != null ? size : (content ? new Blob([content]).size : 0),
                modified: this._isoNow(),
                tags: (inferredType === 'note' && content) ? this.parseTagsFromContent(content) : [],
            });
        },
        
        _optimisticRemoveNote(path) {
            this.notes = this.notes.filter(n => n.path !== path);
        },
        
        // Used by single-note rename and move (path changes, identity preserved).
        _optimisticRenameNote(oldPath, newPath) {
            const note = this.notes.find(n => n.path === oldPath);
            if (!note) return;
            note.path = newPath;
            note.folder = this._folderFromPath(newPath);
            const filename = this._filenameFromPath(newPath);
            note.name = note.type === 'note' ? filename.replace(/\.md$/i, '') : filename;
        },
        
        _optimisticAddFolder(folderPath) {
            if (!folderPath) return;
            if (!this.allFolders.includes(folderPath)) {
                this.allFolders.push(folderPath);
            }
        },
        
        // Cascade: remove the folder, its descendant folders, and every note inside.
        _optimisticRemoveFolderTree(folderPath) {
            const prefix = folderPath + '/';
            this.allFolders = this.allFolders.filter(f => f !== folderPath && !f.startsWith(prefix));
            this.notes = this.notes.filter(n => !n.path.startsWith(prefix));
        },
        
        // Cascade: rename the folder, its descendant folders, and rewrite paths
        // of every note inside.
        _optimisticRenameFolderTree(oldPath, newPath) {
            if (oldPath === newPath) return;
            const oldPrefix = oldPath + '/';
            const newPrefix = newPath + '/';
            this.allFolders = this.allFolders.map(f => {
                if (f === oldPath) return newPath;
                if (f.startsWith(oldPrefix)) return newPrefix + f.substring(oldPrefix.length);
                return f;
            });
            this.notes.forEach(n => {
                if (n.path.startsWith(oldPrefix)) {
                    n.path = newPrefix + n.path.substring(oldPrefix.length);
                    n.folder = this._folderFromPath(n.path);
                }
            });
        },
        
        // =====================================================================
        // DATA-ATTRIBUTE BASED HANDLERS
        // These read path/name/type from data-* attributes, avoiding JS escaping issues
        // =====================================================================
        
        // Escape strings for HTML attributes (simpler than JS escaping)
        escapeHtmlAttr(str) {
            if (!str) return '';
            return str
                .replace(/&/g, '&amp;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;');
        },
        
        // Folder handlers - read from dataset
        handleFolderClick(el) {
            this.toggleFolder(el.dataset.path);
        },
        handleFolderDragOver(el, event) {
            event.preventDefault();
            this.dragOverFolder = el.dataset.path;
            el.classList.add('drag-over');
        },
        handleFolderDragLeave(el) {
            this.dragOverFolder = null;
            el.classList.remove('drag-over');
        },
        handleFolderDrop(el, event) {
            event.stopPropagation();
            el.classList.remove('drag-over');
            this.onFolderDrop(el.dataset.path);
        },
        handleNewItemClick(el, event) {
            event.stopPropagation();
            this.dropdownTargetFolder = el.dataset.path;
            this.toggleNewDropdown(event);
        },
        handleRenameFolderClick(el, event) {
            event.stopPropagation();
            this.renameFolder(el.dataset.path, el.dataset.name);
        },
        handleDeleteFolderClick(el, event) {
            event.stopPropagation();
            this.deleteFolder(el.dataset.path, el.dataset.name);
        },
        
        // Item (note/media) handlers - read from dataset
        handleItemClick(el) {
            this.openItem(el.dataset.path, el.dataset.type);
        },
        handleItemHover(el, isEnter) {
            const path = el.dataset.path;
            if (path !== this.currentNote && path !== this.currentMedia) {
                el.style.backgroundColor = isEnter ? 'var(--bg-hover)' : 'transparent';
            }
        },
        handleDeleteItemClick(el, event) {
            event.stopPropagation();
            if (el.dataset.type !== 'note') {
                this.deleteMedia(el.dataset.path);
            } else {
                this.deleteNote(el.dataset.path, el.dataset.name);
            }
        },
        
        // =====================================================================
        // FOLDER TREE RENDERING
        // =====================================================================
        
        // Render folder recursively (helper for deep nesting)
        // Uses data-* attributes to store path/name, avoiding JS string escaping issues
        renderFolderRecursive(folder, level = 0, isTopLevel = false) {
            if (!folder) return '';
            
            let html = '';
            const isExpanded = this.expandedFolders.has(folder.path);
            const esc = (s) => this.escapeHtmlAttr(s); // Shorthand for HTML escaping
            
            // Render this folder's header
            // Note: Using native event handlers with data-* attributes instead of Alpine directives
            // because x-html doesn't process Alpine directives in dynamically generated content
            html += `
                <div>
                    <div 
                        data-path="${esc(folder.path)}"
                        data-name="${esc(folder.name)}"
                        draggable="true"
                        ondragstart="window.$root.onItemDragStart(this.dataset.path, 'folder', event)"
                        ondragend="window.$root.onItemDragEnd()"
                        ondragover="window.$root.handleFolderDragOver(this, event)"
                        ondragenter="window.$root.handleFolderDragOver(this, event)"
                        ondragleave="window.$root.handleFolderDragLeave(this)"
                        ondrop="window.$root.handleFolderDrop(this, event)"
                        onclick="window.$root.handleFolderClick(this)"
                        class="legacy-folder-item hover-accent px-2 py-1 text-sm relative"
                        style="color: var(--text-primary); cursor: pointer;"
                    >
                        <div class="flex items-center gap-1">
                            <span
                                class="flex-shrink-0 w-4 h-4 flex items-center justify-center"
                                style="color: var(--text-tertiary); cursor: pointer; transition: transform 0.2s; pointer-events: none; margin-left: -5px; ${isExpanded ? 'transform: rotate(90deg);' : ''}"
                                aria-hidden="true"
                            >
                                <svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor">
                                    <path d="M6 4l4 4-4 4V4z"/>
                                </svg>
                            </span>
                            <span class="flex items-center gap-1 flex-1" style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 500; pointer-events: none;" title="${esc(folder.name)}">
                                <span>${esc(folder.name)}</span>
                                ${folder.notes.length === 0 && (!folder.children || Object.keys(folder.children).length === 0) ? `<span class="text-xs" style="color: var(--text-tertiary); font-weight: 400;">(${this.t('folders.empty')})</span>` : ''}
                            </span>
                        </div>
                        <div class="hover-buttons flex gap-1 transition-opacity absolute right-2 top-1/2 transform -translate-y-1/2" style="opacity: 0; pointer-events: none; background: linear-gradient(to right, transparent, var(--bg-hover) 20%, var(--bg-hover)); padding-left: 20px;" onclick="event.stopPropagation()">
                            <button 
                                data-path="${esc(folder.path)}"
                                onclick="window.$root.handleNewItemClick(this, event)"
                                class="px-1.5 py-0.5 text-xs rounded hover:brightness-110"
                                style="background-color: var(--bg-tertiary); color: var(--text-secondary);"
                                aria-label="${esc(this.t('sidebar.new_note_in_folder', { name: folder.name }))}"
                                title="${esc(this.t('sidebar.new_note'))}"
                            >+</button>
                            <button 
                                data-path="${esc(folder.path)}"
                                data-name="${esc(folder.name)}"
                                onclick="window.$root.handleRenameFolderClick(this, event)"
                                class="px-1.5 py-0.5 text-xs rounded hover:brightness-110"
                                style="background-color: var(--bg-tertiary); color: var(--text-secondary);"
                                aria-label="${esc(this.t('sidebar.rename_folder_for', { name: folder.name }))}"
                                title="${esc(this.t('sidebar.rename_folder'))}"
                            >✏️</button>
                            <button 
                                data-path="${esc(folder.path)}"
                                data-name="${esc(folder.name)}"
                                onclick="window.$root.handleDeleteFolderClick(this, event)"
                                class="px-1 py-0.5 text-xs rounded hover:brightness-110"
                                style="color: var(--error);"
                                aria-label="${esc(this.t('sidebar.delete_folder_for', { name: folder.name }))}"
                                title="${esc(this.t('sidebar.delete_folder'))}"
                            >
                                <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"></path>
                                </svg>
                            </button>
                        </div>
                    </div>
            `;
            
            // If expanded, render folder contents (child folders + notes)
            if (isExpanded) {
                html += `<div class="folder-contents" style="padding-left: 10px;">`;
                
                // First, render child folders (if any)
                if (folder.children && Object.keys(folder.children).length > 0) {
                    const children = Object.entries(folder.children)
                        .filter(([k, v]) => !this.hideUnderscoreFolders || !v.name.startsWith('_'))
                        .sort((a, b) => this.getFolderSortComparator()(a[1], b[1]));

                    children.forEach(([childKey, childFolder]) => {
                        html += this.renderFolderRecursive(childFolder, 0, false);
                    });
                }
                
                // Then, render notes and images in this folder (after subfolders)
                if (folder.notes && folder.notes.length > 0) {
                    folder.notes.forEach(note => {
                        html += this.renderNoteItem(note);
                    });
                }
                
                html += `</div>`; // Close folder-contents
            }
            
            html += `</div>`; // Close folder wrapper
            return html;
        },
        
        // Render a single note/media item (used by both folders and root level)
        renderNoteItem(note) {
            const esc = (s) => this.escapeHtmlAttr(s);
            const isMediaFile = note.type !== 'note';
            const isCurrentNote = this.currentNote === note.path;
            const isCurrentMedia = this.currentMedia === note.path;
            const isCurrent = isMediaFile ? isCurrentMedia : isCurrentNote;
            
            // Share icon for shared notes
            const isShared = !isMediaFile && this.isNoteShared(note.path);
            const shareIcon = isShared ? `<svg aria-hidden="true" style="display: inline-block; width: 12px; height: 12px; vertical-align: middle; margin-right: 2px; opacity: 0.7;" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="${SHARE_ICON_PATH}"></path></svg>` : '';
            const icon = this.getMediaIcon(note.type);
            const deleteTitle = !isMediaFile
                ? this.t('toolbar.delete_note')
                : note.type === 'drawing'
                    ? this.t('toolbar.delete_drawing')
                    : this.t('toolbar.delete_image');
            
            return `
                <div 
                    data-path="${esc(note.path)}"
                    data-name="${esc(note.name)}"
                    data-type="${note.type}"
                    draggable="true"
                    ondragstart="window.$root.onItemDragStart(this.dataset.path, this.dataset.type || 'note', event)"
                    ondragend="window.$root.onItemDragEnd()"
                    onclick="window.$root.handleItemClick(this)"
                    class="legacy-note-item px-2 py-1 text-sm relative"
                    style="${isCurrent ? 'background-color: var(--accent-light); color: var(--accent-primary);' : 'color: var(--text-primary);'} ${isMediaFile ? 'opacity: 0.85;' : ''} cursor: pointer;"
                    onmouseover="window.$root.handleItemHover(this, true)"
                    onmouseout="window.$root.handleItemHover(this, false)"
                >
                    <span class="truncate" style="display: block; padding-right: 30px;" title="${esc(note.name)}">${shareIcon}${icon}${icon ? ' ' : ''}${esc(note.name)}</span>
                    <button 
                        data-path="${esc(note.path)}"
                        data-name="${esc(note.name)}"
                        data-type="${note.type}"
                        onclick="window.$root.handleDeleteItemClick(this, event)"
                        class="note-delete-btn absolute right-2 top-1/2 transform -translate-y-1/2 px-1 py-0.5 text-xs rounded hover:brightness-110 transition-opacity"
                        style="opacity: 0; color: var(--error);"
                        aria-label="${esc(this.t('sidebar.delete_file_for', { name: note.name }))}"
                        title="${esc(deleteTitle)}"
                    >
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"></path>
                        </svg>
                    </button>
                </div>
            `;
        },

        storySystemDocumentNames() {
            return new Set(['人物.md', '世界.md', '关系.md', '故事线.md']);
        },

        isStorySystemNote(note) {
            if (!note || note.type !== 'note') return false;
            const path = String(note.path || '');
            return !path.includes('/') && this.storySystemDocumentNames().has(path);
        },
        
        // Render root-level items (notes and media not in any folder)
        renderRootItems() {
            const root = this.folderTree['__root__'];
            if (!root || !root.notes || root.notes.length === 0) {
                return '';
            }
            const systemNotes = root.notes.filter(note => this.isStorySystemNote(note));
            const userNotes = root.notes.filter(note => !this.isStorySystemNote(note));
            const section = (kind, label, notes) => notes.length === 0 ? '' : `
                <section data-legacy-story-files-group="${kind}" class="story-files-group mb-2" aria-label="${this.escapeHtmlAttr(label)}">
                    <div class="px-2 pt-2 pb-1 text-xs font-semibold" style="color: var(--text-tertiary);">${this.escapeHtmlAttr(label)}</div>
                    <div>${notes.map(note => this.renderNoteItem(note)).join('')}</div>
                </section>
            `;
            return section('system', this.t('sidebar.story_files'), systemNotes)
                + section('user', this.t('sidebar.user_files'), userNotes);
        },
        
        // Toggle folder expansion
        toggleProjectRoot() {
            this.projectRootExpanded = !this.projectRootExpanded;
        },

        isProjectRootExpanded() {
            return this.projectRootExpanded;
        },

        toggleFolder(folderPath) {
            if (this.expandedFolders.has(folderPath)) {
                this.expandedFolders.delete(folderPath);
            } else {
                this.expandedFolders.add(folderPath);
            }
            // Force Alpine reactivity by creating new Set reference
            this.expandedFolders = new Set(this.expandedFolders);
        },
        
        // Check if folder is expanded
        isFolderExpanded(folderPath) {
            return this.expandedFolders.has(folderPath);
        },
        
        // Expand all folders
        expandAllFolders() {
            this.allFolders.forEach(folder => {
                this.expandedFolders.add(folder);
            });
            // Force Alpine reactivity
            this.expandedFolders = new Set(this.expandedFolders);
        },
        
        // Collapse all folders
        collapseAllFolders() {
            this.expandedFolders.clear();
            // Force Alpine reactivity
            this.expandedFolders = new Set(this.expandedFolders);
        },
        
        // Expand folder tree to show a specific note
        expandFolderForNote(notePath) {
            const parts = notePath.split('/');
            
            // If note is in root, no folders to expand
            if (parts.length <= 1) return;
            
            // Remove the note name (last part)
            parts.pop();
            
            // Build and expand all parent folders
            let currentPath = '';
            parts.forEach((part, index) => {
                currentPath = index === 0 ? part : `${currentPath}/${part}`;
                this.expandedFolders.add(currentPath);
            });
            
            // Force Alpine reactivity
            this.expandedFolders = new Set(this.expandedFolders);
        },
        
        // Scroll note into view in the sidebar navigation
        scrollNoteIntoView(notePath) {
            // Find the note element in the sidebar
            // Use a slight delay to ensure DOM is fully rendered with Alpine bindings applied
            setTimeout(() => {
                const sidebar = document.querySelector('.flex-1.overflow-y-auto.custom-scrollbar');
                if (!sidebar) return;
                
                const noteElements = sidebar.querySelectorAll('.legacy-note-item');
                let targetElement = null;
                const noteName = notePath.split('/').pop().replace('.md', '');
                
                // Find the element that corresponds to this note
                noteElements.forEach(el => {
                    // Check if this is a note element (not folder) by checking if it has the note name
                    if (el.textContent.trim().startsWith(noteName) || el.textContent.includes(noteName)) {
                        // Check computed style to see if it's highlighted
                        const computedStyle = window.getComputedStyle(el);
                        const bgColor = computedStyle.backgroundColor;
                        
                        // Check if background has the accent color (not transparent or default)
                        if (bgColor && bgColor !== 'rgba(0, 0, 0, 0)' && bgColor !== 'transparent' && !bgColor.includes('255, 255, 255')) {
                            targetElement = el;
                        }
                    }
                });
                
                // If found, scroll it into view
                if (targetElement) {
                    targetElement.scrollIntoView({ 
                        behavior: 'smooth', 
                        block: 'center',
                        inline: 'nearest'
                    });
                }
            }, 200); // Increased delay to ensure Alpine has finished rendering
        },
        
        // Unified drag and drop handlers for notes, folders, and media
        onItemDragStart(itemPath, itemType, event) {
            // Set unified drag state
            this.draggedItem = { path: itemPath, type: itemType };
            
            // Make drag image semi-transparent
            if (event.target) {
                event.target.style.opacity = '0.5';
            }
            
            event.dataTransfer.effectAllowed = 'all';
        },
        
        onItemDragEnd() {
            this.draggedItem = null;
            this.dropTarget = null;
            this.dragOverFolder = null;
            // Reset opacity of all draggable items
            document.querySelectorAll('.legacy-note-item, .folder-header').forEach(el => el.style.opacity = '1');
            // Reset drag-over class
            document.querySelectorAll('.drag-over').forEach(el => el.classList.remove('drag-over'));
        },
        
        
        // Handle dragover on editor to show cursor position
        onEditorDragOver(event) {
            // Two sources land here: sidebar items (draggedItem set) and OS files.
            const isFileDrag = event.dataTransfer?.types?.includes('Files');
            if (!this.draggedItem && !isFileDrag) return;
            
            event.preventDefault();
            this.dropTarget = 'editor';
            if (isFileDrag) this.externalDragActive = true;
            
            // Focus the textarea
            const textarea = event.target;
            if (textarea.tagName !== 'TEXTAREA') return;
            
            textarea.focus();
            
            // Calculate cursor position from mouse coordinates
            const pos = this.getTextareaCursorFromPoint(textarea, event.clientX, event.clientY);
            if (pos >= 0) {
                textarea.setSelectionRange(pos, pos);
            }
        },
        
        // Calculate textarea cursor position from mouse coordinates
        getTextareaCursorFromPoint(textarea, x, y) {
            const rect = textarea.getBoundingClientRect();
            const style = window.getComputedStyle(textarea);
            const lineHeight = parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.2;
            const paddingTop = parseFloat(style.paddingTop) || 0;
            const paddingLeft = parseFloat(style.paddingLeft) || 0;
            
            // Calculate which line we're on
            const relativeY = y - rect.top - paddingTop + textarea.scrollTop;
            const lineIndex = Math.max(0, Math.floor(relativeY / lineHeight));
            
            // Split content into lines
            const lines = textarea.value.split('\n');
            
            // Find the character position at the start of this line
            let charPos = 0;
            for (let i = 0; i < Math.min(lineIndex, lines.length); i++) {
                charPos += lines[i].length + 1; // +1 for newline
            }
            
            // If we're beyond the last line, position at end
            if (lineIndex >= lines.length) {
                return textarea.value.length;
            }
            
            // Approximate character position within the line based on X coordinate
            const relativeX = x - rect.left - paddingLeft;
            const charWidth = parseFloat(style.fontSize) * 0.6; // Approximate for monospace
            const charInLine = Math.max(0, Math.floor(relativeX / charWidth));
            const lineLength = lines[lineIndex]?.length || 0;
            
            return charPos + Math.min(charInLine, lineLength);
        },
        
        // Handle dragenter on editor
        onEditorDragEnter(event) {
            const isFileDrag = event.dataTransfer?.types?.includes('Files');
            if (!this.draggedItem && !isFileDrag) return;
            event.preventDefault();
            this.dropTarget = 'editor';
            if (isFileDrag) this.externalDragActive = true;
        },
        
        // Handle dragleave on editor
        onEditorDragLeave(event) {
            // Only clear dropTarget if we're actually leaving the editor
            // (not just moving between child elements)
            if (event.target.tagName === 'TEXTAREA') {
                this.dropTarget = null;
                this.externalDragActive = false;
            }
        },
        
        // Handle drop into editor to create internal link or upload media
        async onEditorDrop(event) {
            event.preventDefault();
            this.dropTarget = null;
            this.externalDragActive = false;
            
            // Check if files are being dropped (media from file system)
            if (event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files.length > 0) {
                await this.handleMediaDrop(event);
                return;
            }
            
            // Otherwise, handle note/media link drop from sidebar
            if (!this.draggedItem) return;
            
            const notePath = this.draggedItem.path;
            const isMediaFile = this.draggedItem.type !== 'note';
            
            let link;
            if (isMediaFile) {
                // For media files (images, audio, video, PDF), use wiki-style embed link
                const filename = notePath.split('/').pop();
                link = `![[${filename}]]`;
            } else {
                // For notes, insert note link
                const noteName = notePath.split('/').pop().replace('.md', '');
                const encodedPath = notePath.split('/').map(segment => encodeURIComponent(segment)).join('/');
                link = `[${noteName}](${encodedPath})`;
            }
            
            // Insert at drop position
            const textarea = event.target;
            // Recalculate position from drop coordinates for accuracy
            let cursorPos = this.getTextareaCursorFromPoint(textarea, event.clientX, event.clientY);
            if (cursorPos < 0) cursorPos = textarea.selectionStart || 0;
            const textBefore = this.noteContent.substring(0, cursorPos);
            const textAfter = this.noteContent.substring(cursorPos);
            
            this.noteContent = textBefore + link + textAfter;
            
            // Move cursor after the link
            this.$nextTick(() => {
                textarea.selectionStart = textarea.selectionEnd = cursorPos + link.length;
                textarea.focus();
            });
            
            // Trigger autosave
            this.autoSave();
            
            this.draggedItem = null;
        },
        
        /**
         * Backend `get_attachment_dir` uses the parent folder of `note_path`.
         * With no note open, infer a synthetic path from `currentMedia` so uploads go to the same
         * `_attachments` folder as the file being viewed (or vault root when appropriate).
         */
        resolveUploadNotePath() {
            if (this.currentNote) return this.currentNote;
            if (!this.currentMedia) return '';
            const parts = this.currentMedia.split('/').filter(Boolean);
            const ai = parts.indexOf('_attachments');
            if (ai === -1 || ai === 0) return '';
            return `${parts.slice(0, ai).join('/')}/_.md`;
        },
        
        // Handle media files dropped into editor
        async handleMediaDrop(event) {
            const files = Array.from(event.dataTransfer.files);
            
            // Filter for allowed media types
            const allowedTypes = [
                // Images
                'image/jpeg', 'image/jpg', 'image/png', 'image/gif', 'image/webp',
                // Audio
                'audio/mpeg', 'audio/mp3', 'audio/wav', 'audio/ogg', 'audio/m4a', 'audio/x-m4a',
                // Video
                'video/mp4', 'video/webm', 'video/quicktime',
                // Documents
                'application/pdf'
            ];
            const mediaFiles = files.filter(file => allowedTypes.includes(file.type.toLowerCase()));
            // By extension: MIME for .md varies across browsers (text/markdown,
            // text/plain, or empty), so the name is the only reliable signal.
            const markdownFiles = files.filter(file => /\.md$/i.test(file.name || ''));
            
            if (mediaFiles.length === 0 && markdownFiles.length === 0) {
                this.toast(this.t('media.no_valid_files', { formats: MEDIA_FORMATS_DISPLAY }), { type: 'warning' });
                return;
            }
            
            const textarea = event.target;
            const notePath = this.resolveUploadNotePath();
            // Calculate cursor position from drop coordinates (only meaningful when a note is open)
            let cursorPos = 0;
            if (this.currentNote && textarea && textarea.tagName === 'TEXTAREA') {
                cursorPos = this.getTextareaCursorFromPoint(textarea, event.clientX, event.clientY);
                if (cursorPos < 0) cursorPos = textarea.selectionStart || 0;
            }
            
            for (const file of mediaFiles) {
                try {
                    const mediaPath = await this.uploadMedia(file, notePath);
                    if (mediaPath && this.currentNote) {
                        await this.insertMediaMarkdown(mediaPath, file.name, cursorPos);
                    }
                } catch (error) {
                    ErrorHandler.handle(`upload file ${file.name}`, error);
                }
            }
            // uploadMedia already injects the file into this.notes optimistically.
            
            // Needs an open note: the target folder is derived from it.
            if (markdownFiles.length > 0 && this.currentNote) {
                for (const file of markdownFiles) {
                    try {
                        await this.importMarkdownFile(file, cursorPos);
                    } catch (error) {
                        ErrorHandler.handle(`import markdown ${file.name}`, error);
                    }
                }
            }
        },
        
        /**
         * Import a dropped .md file as a new note in the current note's folder, then insert
         * a `[Name](path)` link at cursorPos (same shape as sidebar note drops). Filename
         * collisions get a yyyymmddHHmmss suffix. Size cap comes from UPLOAD_MAX_NOTE_MB —
         * file.text() would otherwise OOM the browser on a huge drop.
         */
        async importMarkdownFile(file, cursorPos) {
            if (!this.currentNote || !this.requireProjectForDocumentAction()) return;
            
            const maxBytes = this.uploadMaxNoteMb * 1024 * 1024;
            if (file.size > maxBytes) {
                console.warn(`Rejected markdown drop: ${file.name} is ${(file.size / 1024 / 1024).toFixed(2)}MB, limit is ${this.uploadMaxNoteMb}MB (UPLOAD_MAX_NOTE_MB).`);
                this.toast(this.t('media.upload_failed'), { type: 'warning' });
                return;
            }
            
            const rawStem = (file.name || '').replace(/\.md$/i, '').trim();
            const validation = FilenameValidator.validateFilename(rawStem);
            if (!validation.valid) {
                this.toast(this.getValidationErrorMessage(validation, 'note'), { type: 'warning' });
                return;
            }
            const stem = validation.sanitized;
            
            const currentFolder = this.currentNote.includes('/')
                ? this.currentNote.substring(0, this.currentNote.lastIndexOf('/'))
                : '';
            
            const joinPath = (folder, filename) => folder ? `${folder}/${filename}` : filename;
            let targetPath = joinPath(currentFolder, `${stem}.md`);
            if (this.notes.some(n => n.path === targetPath)) {
                const ts = this._autoTitleTimestamp();
                targetPath = joinPath(currentFolder, `${stem}-${ts}.md`);
            }
            
            const content = await file.text();
            
            this._optimisticAddNote(targetPath, { content });
            if (currentFolder) this.expandedFolders.add(currentFolder);
            this._rebuildTreeAfterMutation();
            
            try {
                const response = await fetch(this.projectApiUrl(`/api/notes/${targetPath}`), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ content })
                });
                if (!response.ok) throw new Error('Server returned error');
            } catch (error) {
                this._optimisticRemoveNote(targetPath);
                this._rebuildTreeAfterMutation();
                throw error;
            }
            
            const noteName = targetPath.split('/').pop().replace(/\.md$/i, '');
            const encodedPath = targetPath.split('/').map(seg => encodeURIComponent(seg)).join('/');
            const link = `[${noteName}](${encodedPath})`;
            
            const textBefore = this.noteContent.substring(0, cursorPos);
            const textAfter = this.noteContent.substring(cursorPos);
            this.noteContent = textBefore + link + '\n' + textAfter;
            this.autoSave();
        },
        
        // Upload a media file (image, audio, video, PDF)
        // Use options.nextToNotes + options.contentFolder to save a new drawing PNG next to .md files (not in _attachments).
        async uploadMedia(file, notePath, options = {}) {
            if (!this.requireProjectForDocumentAction()) {
                throw new Error(this.storyLabel('project_required'));
            }
            const { nextToNotes, contentFolder } = options;
            const formData = new FormData();
            formData.append('file', file);
            if (nextToNotes) {
                formData.append('next_to_notes', '1');
                formData.append('content_folder', contentFolder != null ? contentFolder : '');
                formData.append('note_path', '');
            } else {
                formData.append('note_path', notePath || '');
            }
            
            const response = await fetch(this.projectApiUrl('/api/upload-media'), {
                method: 'POST',
                body: formData
            });
            if (!response.ok) {
                const error = await response.json();
                throw new Error(error.detail || 'Upload failed');
            }
            const data = await response.json();
            // Drop the new file into the local note list so the wikilink
            // resolver finds it without a full /api/notes refresh.
            if (data.path) {
                this._optimisticAddNote(data.path, { size: file.size });
                this._rebuildTreeAfterMutation();
            }
            return data.path;
        },
        
        // Insert media markdown at cursor position using wiki-style syntax
        // (media links don't break when notes are moved). The uploaded file is
        // already in this.notes thanks to uploadMedia()'s optimistic add.
        async insertMediaMarkdown(mediaPath, altText, cursorPos) {
            const filename = mediaPath.split('/').pop();
            const filenameWithoutExt = filename.replace(/\.[^/.]+$/, '');
            const altWithoutExt = altText.replace(/\.[^/.]+$/, '');
            const markdown = (altWithoutExt && altWithoutExt !== filenameWithoutExt && !altWithoutExt.startsWith('pasted-image'))
                ? `![[${filename}|${altWithoutExt}]]`
                : `![[${filename}]]`;
            
            const textBefore = this.noteContent.substring(0, cursorPos);
            const textAfter = this.noteContent.substring(cursorPos);
            this.noteContent = textBefore + markdown + '\n' + textAfter;
            this.autoSave();
        },
        
        // Handle paste event for clipboard media (images)
        async handlePaste(event) {
            if (!this.currentNote) return;
            
            const items = event.clipboardData?.items;
            if (!items) return;
            
            for (const item of items) {
                if (item.type.startsWith('image/')) {
                    event.preventDefault();
                    
                    const blob = item.getAsFile();
                    if (blob) {
                        try {
                            const textarea = event.target;
                            const cursorPos = textarea.selectionStart || 0;
                            
                            // Create a simple filename - backend will add timestamp to prevent collisions
                            const ext = item.type.split('/')[1] || 'png';
                            const filename = `pasted-image.${ext}`;
                            
                            // Create a File from the blob
                            const file = new File([blob], filename, { type: item.type });
                            
                            const mediaPath = await this.uploadMedia(file, this.currentNote);
                            if (mediaPath) {
                                await this.insertMediaMarkdown(mediaPath, filename, cursorPos);
                            }
                        } catch (error) {
                            ErrorHandler.handle('paste media', error);
                        }
                    }
                    break; // Only handle first media item
                }
            }
        },
        
        // Media type detection based on file extension (and drawing-*.png convention)
        getMediaType(filename) {
            if (!filename) return null;
            const base = filename.split('/').pop().toLowerCase();
            if (base.startsWith('drawing-') && base.endsWith('.png')) {
                return 'drawing';
            }
            const ext = filename.split('.').pop().toLowerCase();
            const mediaTypes = {
                image: ['jpg', 'jpeg', 'png', 'gif', 'webp'],
                audio: ['mp3', 'wav', 'ogg', 'm4a'],
                video: ['mp4', 'webm', 'mov', 'avi'],
                document: ['pdf'],
            };
            for (const [type, extensions] of Object.entries(mediaTypes)) {
                if (extensions.includes(ext)) return type;
            }
            return null;
        },
        
        // Get icon for media type
        getMediaIcon(type) {
            const icons = {
                image: '🖼️',
                drawing: '✏️',
                audio: '🎵',
                video: '🎬',
                document: '📄',
            };
            return icons[type] || '';
        },
        
        // Open a note or media file (unified handler for sidebar/homepage clicks)
        openItem(path, type = 'note', searchHighlight = '') {
            if (!this.requireProjectForDocumentAction()) return;
            this.showGraph = false;
            // Check if it's a media file by type or extension
            const mediaType = type !== 'note' ? type : this.getMediaType(path);
            if (mediaType && mediaType !== 'note') {
                this.viewMedia(path, mediaType);
            } else {
                this.loadNote(path, true, searchHighlight);
            }
        },
        
        // Tear down the media viewer. Every path that clears currentMedia goes through
        // here: currentMediaType drives the shared toolbar's undo/redo, so a leftover
        // 'drawing' would wire a note's undo button to drawingUndo().
        closeMediaViewer() {
            if (this.currentMediaType === 'drawing') {
                this._drawingDisconnectResizeObserver();
            }
            this.currentMedia = '';
            this.currentMediaType = 'image';
        },
        
        // View a media file (image, audio, video, PDF) in the main pane
        viewMedia(mediaPath, mediaType = null, updateHistory = true) {
            if (!this.requireProjectForDocumentAction()) return;
            if (this.currentMediaType === 'drawing') {
                this._drawingDisconnectResizeObserver();
                this._drawingCancelAutosave();
            }
            // Close mobile sidebar when a media file is selected, same as loadNote
            this.mobileSidebarOpen = false;
            this.showGraph = false; // Ensure graph is closed
            this.currentNote = '';
            this.currentNoteName = '';
            this.noteContent = '';
            this.currentMedia = mediaPath; // Reuse currentMedia for all media
            this.currentMediaType = mediaType || this.getMediaType(mediaPath) || 'image';
            this.shareInfo = null; // Reset share info
            this.viewMode = 'preview'; // Use preview mode to show media
            
            // Update browser tab title
            const fileName = mediaPath.split('/').pop();
            document.title = `${fileName} - ${this.appName}`;
            
            // Expand folder tree to show the media file
            this.expandFolderForNote(mediaPath);
            
            // Update browser URL
            if (updateHistory) {
                // Encode each path segment to handle special characters
                const encodedPath = mediaPath.split('/').map(segment => encodeURIComponent(segment)).join('/');
                window.history.pushState(
                    { mediaPath: mediaPath },
                    '',
                    `/${encodedPath}`
                );
            }
            
            // Drawing: Alpine x-init on the canvas runs only on first mount; switching from one drawing
            // to another keeps currentMediaType === 'drawing', so we must reload the PNG here.
            if (this.currentMediaType === 'drawing') {
                this.$nextTick(() => {
                    this.initDrawingViewer();
                });
            }
        },
        
        // Backward compatibility alias
        viewImage(mediaPath, updateHistory = true) {
            this.viewMedia(mediaPath, 'image', updateHistory);
        },
        
        // Delete a media file (image, audio, video, PDF)
        async deleteMedia(mediaPath) {
            if (!this.requireProjectForDocumentAction()) return;
            const filename = mediaPath.split('/').pop();
            const ok = await this.confirmModalAsk({
                message: this.t('media.confirm_delete', { name: filename }),
            });
            if (!ok) return;
            
            this._optimisticRemoveNote(mediaPath);
            this._rebuildTreeAfterMutation();
            if (this.currentMedia === mediaPath) this.currentMedia = '';
            
            try {
                const response = await fetch(this.projectApiUrl(`/api/notes/${encodeURIComponent(mediaPath)}`), {
                    method: 'DELETE'
                });
                if (!response.ok) throw new Error('Failed to delete media file');
            } catch (error) {
                ErrorHandler.handle('delete media', error);
                await this.loadNotes({ silent: true });
            }
        },
        
        /**
         * Create a blank drawing PNG and open it for editing. Target folder matches
         * "New note" / "New folder" from the same + menu.
         * @param {{docW?: number, docH?: number}} [opts] Intrinsic size in document px.
         */
        async createNewDrawing(opts = {}) {
            if (!this.requireProjectForDocumentAction('drawing')) return false;
            const targetFolder = this.inferredNewItemTargetFolder();
            this.closeDropdown();
            const w = this._drawingClampDim(opts.docW, CONFIG.DRAWING_DEFAULT_DOC_W);
            const h = this._drawingClampDim(opts.docH, CONFIG.DRAWING_DEFAULT_DOC_H);
            const canvas = document.createElement('canvas');
            canvas.width = w;
            canvas.height = h;
            const ctx = canvas.getContext('2d');
            ctx.fillStyle = CONFIG.DRAWING_BACKGROUND;
            ctx.fillRect(0, 0, w, h);
            let blob;
            try {
                blob = await new Promise((resolve, reject) => {
                    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('toBlob failed'))), 'image/png');
                });
            } catch (e) {
                ErrorHandler.handle('create drawing', e);
                return;
            }
            const file = new File([blob], 'drawing.png', { type: 'image/png' });
            try {
                const path = await this.uploadMedia(file, '', {
                    nextToNotes: true,
                    contentFolder: targetFolder,
                });
                // Server returns the final upload path (may differ from
                // 'drawing.png' if it added a timestamp suffix).
                this._optimisticAddNote(path, { type: 'image', size: blob.size });
                this._rebuildTreeAfterMutation();
                this.viewMedia(path, 'drawing');
            } catch (error) {
                ErrorHandler.handle('create drawing', error);
                await this.loadNotes({ silent: true });
            }
        },
        
        _drawingEncodeMediaPath() {
            return this.currentMedia.split('/').map((s) => encodeURIComponent(s)).join('/');
        },

        /**
         * Clamp a dimension to the [MIN, MAX] document-px range. Falls back to `fallback`
         * when value is missing, non-finite or non-positive. Always returns an integer.
         */
        _drawingClampDim(value, fallback) {
            const n = Number(value);
            if (!Number.isFinite(n) || n <= 0) return Math.round(fallback);
            const clamped = Math.min(
                CONFIG.DRAWING_MAX_DOC_DIM,
                Math.max(CONFIG.DRAWING_MIN_DOC_DIM, n)
            );
            return Math.round(clamped);
        },

        /**
         * Convert a pointer event to DOCUMENT-space coordinates (0..drawingDocW, 0..drawingDocH).
         * The mapping is independent of CSS size, DPR and zoom — strokes stored from this
         * function render identically on any device and round-trip cleanly through PNG export.
         */
        _drawingCanvasCoords(event) {
            const canvas = this._drawingCanvasEl;
            if (!canvas) return { x: 0, y: 0 };
            const rect = canvas.getBoundingClientRect();
            if (rect.width <= 0 || rect.height <= 0) return { x: 0, y: 0 };
            return {
                x: ((event.clientX - rect.left) / rect.width)  * this.drawingDocW,
                y: ((event.clientY - rect.top)  / rect.height) * this.drawingDocH,
            };
        },
        
        _drawingDrawOp(ctx, op) {
            if (!op) return;
            if (op.type === 'fill') {
                if (op.bitmap) {
                    ctx.drawImage(op.bitmap, op.x, op.y);
                }
                return;
            }
            if (op.type === 'text') {
                const text = op.text;
                if (typeof text !== 'string' || text === '') return;
                ctx.save();
                ctx.fillStyle = op.color;
                ctx.font = `${op.fontSize}px sans-serif`;
                ctx.textBaseline = 'top';
                ctx.fillText(text, op.x, op.y);
                ctx.restore();
                return;
            }
            if (op.type === 'stroke') {
                const pts = op.points;
                if (!pts || pts.length < 2) return;
                ctx.save();
                ctx.strokeStyle = op.color;
                ctx.lineWidth = op.lineWidth;
                ctx.lineCap = 'round';
                ctx.lineJoin = 'round';
                ctx.beginPath();
                ctx.moveTo(pts[0][0], pts[0][1]);
                for (let i = 1; i < pts.length; i++) {
                    ctx.lineTo(pts[i][0], pts[i][1]);
                }
                ctx.stroke();
                ctx.restore();
                return;
            }
            ctx.save();
            ctx.strokeStyle = op.color;
            ctx.lineWidth = op.lineWidth;
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            if (op.type === 'line') {
                ctx.beginPath();
                ctx.moveTo(op.x1, op.y1);
                ctx.lineTo(op.x2, op.y2);
                ctx.stroke();
            } else if (op.type === 'rect') {
                const nx = op.w < 0 ? op.x + op.w : op.x;
                const ny = op.h < 0 ? op.y + op.h : op.y;
                ctx.strokeRect(nx, ny, Math.abs(op.w), Math.abs(op.h));
            } else if (op.type === 'ellipse') {
                const nx = op.w < 0 ? op.x + op.w : op.x;
                const ny = op.h < 0 ? op.y + op.h : op.y;
                const rw = Math.abs(op.w) / 2;
                const rh = Math.abs(op.h) / 2;
                const cx = nx + rw;
                const cy = ny + rh;
                ctx.beginPath();
                ctx.ellipse(cx, cy, rw, rh, 0, 0, Math.PI * 2);
                ctx.stroke();
            }
            ctx.restore();
        },
        
        /**
         * Repaint the visible canvas. All drawing math runs in DOCUMENT space; a single
         * setTransform call maps (docW, docH) → device pixels by combining the doc→display
         * scale with the device pixel ratio. _drawingDrawOp itself is space-agnostic.
         */
        drawingRedraw() {
            const canvas = this._drawingCanvasEl;
            const ctx = this._drawingCtx;
            if (!canvas || !ctx) return;
            const docW = this.drawingDocW;
            const docH = this.drawingDocH;
            const cssW = this._drawingCssW;
            const cssH = this._drawingCssH;
            const dpr = this._drawingDpr || 1;
            if (!docW || !docH || !cssW || !cssH) return;
            const sx = (cssW / docW) * dpr;
            const sy = (cssH / docH) * dpr;
            ctx.setTransform(sx, 0, 0, sy, 0, 0);
            ctx.clearRect(0, 0, docW, docH);
            ctx.fillStyle = CONFIG.DRAWING_BACKGROUND;
            ctx.fillRect(0, 0, docW, docH);
            if (this._drawingBaseImage && this._drawingBaseImage.complete) {
                ctx.drawImage(this._drawingBaseImage, 0, 0, docW, docH);
            }
            for (const op of this.drawingOps) {
                this._drawingDrawOp(ctx, op);
            }
            if (this.drawingDraft) {
                this._drawingDrawOp(ctx, this.drawingDraft);
            }
        },
        
        _drawingScheduleRedraw() {
            if (this._drawingRaf) return;
            this._drawingRaf = requestAnimationFrame(() => {
                this._drawingRaf = null;
                this.drawingRedraw();
            });
        },

        /**
         * Render current drawing state (background + base image + committed ops) to a fresh
         * off-screen canvas at the given doc size. Used by drawingSave() for a
         * device-independent PNG and by drawingFill() to sample at full resolution.
         * Returns the canvas, or null if no 2D context is available.
         */
        _drawingRenderToOffscreen(docW, docH) {
            const off = document.createElement('canvas');
            off.width = docW;
            off.height = docH;
            const ctx = off.getContext('2d');
            if (!ctx) return null;
            ctx.fillStyle = CONFIG.DRAWING_BACKGROUND;
            ctx.fillRect(0, 0, docW, docH);
            if (this._drawingBaseImage && this._drawingBaseImage.complete) {
                ctx.drawImage(this._drawingBaseImage, 0, 0, docW, docH);
            }
            for (const op of this.drawingOps) {
                this._drawingDrawOp(ctx, op);
            }
            return off;
        },
        
        _drawingDisconnectResizeObserver() {
            if (this._drawingResizeObserver) {
                try {
                    this._drawingResizeObserver.disconnect();
                } catch (_) {
                    /* ignore */
                }
                this._drawingResizeObserver = null;
            }
        },
        
        _drawingCancelAutosave() {
            if (this._drawingAutosaveTimeout) {
                clearTimeout(this._drawingAutosaveTimeout);
                this._drawingAutosaveTimeout = null;
            }
        },
        
        /**
         * Debounced PNG save (same delay as notes). Never runs while the primary button is held
         * (active stroke/shape); pending timers are cleared when a new stroke starts.
         */
        _drawingScheduleAutosave() {
            if (this.currentMediaType !== 'drawing' || !this.currentMedia) return;
            if (this._drawingAutosaveTimeout) {
                clearTimeout(this._drawingAutosaveTimeout);
                this._drawingAutosaveTimeout = null;
            }
            const path = this.currentMedia;
            const pollMs = 150;
            const attemptSave = () => {
                if (this.currentMedia !== path || this.currentMediaType !== 'drawing') {
                    this._drawingAutosaveTimeout = null;
                    return;
                }
                if (this.drawingIsPointerDown) {
                    this._drawingAutosaveTimeout = setTimeout(attemptSave, pollMs);
                    return;
                }
                this._drawingAutosaveTimeout = null;
                this.drawingSave();
            };
            this._drawingAutosaveTimeout = setTimeout(attemptSave, this.autosaveDelayMs);
        },
        
        /**
         * Letterbox (drawingDocW × drawingDocH) inside the available wrap, preserving aspect
         * ratio. Document space stays fixed; only the on-screen viewport scales, so a canvas
         * smaller than the wrap on narrow viewports is intentional.
         */
        _drawingLayoutCanvas() {
            const wrap = this.$refs.drawingCanvasWrap;
            const canvas = this.$refs.drawingCanvas;
            if (!wrap || !canvas || this.currentMediaType !== 'drawing') return;

            // Available area (with sane fallbacks for the brief moment before layout settles).
            let availW = wrap.clientWidth;
            let availH = wrap.clientHeight;
            if (availW < 32) {
                availW = Math.max(320, wrap.parentElement ? wrap.parentElement.clientWidth : 320);
            }
            if (availH < 32) {
                const col = wrap.closest('.flex-1.flex.flex-col') || wrap.closest('.flex-1');
                const h = col ? col.clientHeight : 0;
                availH = h > 64 ? h : Math.max(240, Math.floor((availW || 400) * 0.5));
            }

            // Letterbox the document into the available area.
            const docW = this.drawingDocW;
            const docH = this.drawingDocH;
            const docAspect = docW / docH;
            const wrapAspect = availW / availH;
            let cssW;
            let cssH;
            if (wrapAspect > docAspect) {
                cssH = availH;
                cssW = cssH * docAspect;
            } else {
                cssW = availW;
                cssH = cssW / docAspect;
            }

            const dpr = window.devicePixelRatio || 1;
            canvas.style.width  = `${cssW}px`;
            canvas.style.height = `${cssH}px`;
            // Backing store in device pixels — capped above by availW/availH * dpr, so this
            // never allocates more than the viewport could ever show. Cheap on every device.
            canvas.width  = Math.max(1, Math.round(cssW * dpr));
            canvas.height = Math.max(1, Math.round(cssH * dpr));

            this._drawingCanvasEl = canvas;
            this._drawingCssW = cssW;
            this._drawingCssH = cssH;
            this._drawingDpr = dpr;
            if (!this._drawingCtx) {
                this._drawingCtx = canvas.getContext('2d');
            }
            this.drawingRedraw();
        },
        
        async initDrawingViewer() {
            if (this.currentMediaType !== 'drawing' || !this.currentMedia) return;
            this._drawingDisconnectResizeObserver();
            await this.$nextTick();
            if (this._drawingObjectURL) {
                URL.revokeObjectURL(this._drawingObjectURL);
                this._drawingObjectURL = null;
            }
            const canvas = this.$refs.drawingCanvas;
            const wrap = this.$refs.drawingCanvasWrap;
            if (!canvas || !wrap) return;
            this._drawingCtx = canvas.getContext('2d');
            this._drawingDisposeOps(this.drawingOps);
            this._drawingDisposeOps(this.drawingRedoStack);
            this.drawingOps = [];
            this.drawingRedoStack = [];
            this.drawingDraft = null;
            this.drawingIsPointerDown = false;
            this.drawingTextActive = false;
            this.drawingTextValue = '';
            this._drawingBaseImage = null;
            this.drawingHasRasterFromFile = false;
            // Reset to defaults; replaced by the loaded PNG's natural size below.
            // For drawings created via createNewDrawing() the file already matches the defaults
            // (or the size requested by a future "new drawing" dialog).
            this.drawingDocW = CONFIG.DRAWING_DEFAULT_DOC_W;
            this.drawingDocH = CONFIG.DRAWING_DEFAULT_DOC_H;
            this._drawingLoadToken = Symbol();
            const token = this._drawingLoadToken;
            
            this._drawingResizeObserver = new ResizeObserver(() => {
                if (this.currentMediaType !== 'drawing' || !this.currentMedia) return;
                this._drawingLayoutCanvas();
            });
            this._drawingResizeObserver.observe(wrap);
            
            requestAnimationFrame(() => {
                if (token !== this._drawingLoadToken) return;
                this._drawingLayoutCanvas();
                requestAnimationFrame(() => {
                    if (token !== this._drawingLoadToken) return;
                    this._drawingLayoutCanvas();
                });
            });
            
            try {
                const enc = this._drawingEncodeMediaPath();
                const res = await fetch(this.projectApiUrl(`/api/media/${enc}`), { credentials: 'same-origin' });
                if (!res.ok) throw new Error('Failed to load drawing');
                const blob = await res.blob();
                if (token !== this._drawingLoadToken) return;
                const url = URL.createObjectURL(blob);
                this._drawingObjectURL = url;
                const img = new Image();
                await new Promise((resolve, reject) => {
                    img.onload = resolve;
                    img.onerror = reject;
                    img.src = url;
                });
                if (token !== this._drawingLoadToken) return;
                this._drawingBaseImage = img;
                this.drawingHasRasterFromFile = true;
                // Adopt the PNG's intrinsic size as the document size for this drawing.
                // The PNG itself is the source of truth — no sidecar metadata required.
                this.drawingDocW = this._drawingClampDim(img.naturalWidth, CONFIG.DRAWING_DEFAULT_DOC_W);
                this.drawingDocH = this._drawingClampDim(img.naturalHeight, CONFIG.DRAWING_DEFAULT_DOC_H);
                this._drawingLayoutCanvas();
            } catch (e) {
                if (token !== this._drawingLoadToken) return;
                ErrorHandler.handle('load drawing', e);
                this.drawingHasRasterFromFile = false;
                this._drawingLayoutCanvas();
            }
        },
        
        _drawingRgbToHex(r, g, b) {
            const h = (n) => {
                const s = n.toString(16);
                return s.length === 1 ? `0${s}` : s;
            };
            return `#${h(r)}${h(g)}${h(b)}`;
        },

        _drawingHexToRgb(hex) {
            const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || '');
            if (!m) return { r: 0, g: 0, b: 0 };
            return { r: parseInt(m[1], 16), g: parseInt(m[2], 16), b: parseInt(m[3], 16) };
        },

        /**
         * Release the native bitmap memory backing any 'fill' ops in `ops`. Safe to call on a
         * mixed list (vector ops are skipped). Caller is responsible for clearing the array
         * itself afterwards if needed.
         */
        _drawingDisposeOps(ops) {
            if (!ops) return;
            for (const op of ops) {
                if (op && op.type === 'fill' && op.bitmap && typeof op.bitmap.close === 'function') {
                    try { op.bitmap.close(); } catch (_) { /* ignore */ }
                }
            }
        },

        /**
         * Iterative scanline flood fill on an ImageData buffer. Marks pixels connected to
         * (sx, sy) matching the seed color exactly (4-way). Returns the filled region's
         * bounding box, or null if the seed already equals the fill color so the caller can
         * skip a no-op undo entry. Stack-based, never recurses. If fills ever feel slow:
         * add tolerance, push run-starts only, and use a flat Int32Array stack.
         */
        _drawingFlood(imgData, sx, sy, fillRGB) {
            const { data, width: W, height: H } = imgData;
            if (sx < 0 || sy < 0 || sx >= W || sy >= H) return null;
            const seedIdx = (sy * W + sx) * 4;
            const tR = data[seedIdx];
            const tG = data[seedIdx + 1];
            const tB = data[seedIdx + 2];
            const tA = data[seedIdx + 3];
            if (tR === fillRGB.r && tG === fillRGB.g && tB === fillRGB.b && tA === 255) {
                return null;
            }
            const mask = new Uint8Array(W * H);
            let minX = sx, minY = sy, maxX = sx, maxY = sy;
            const matches = (px, py) => {
                if (mask[py * W + px]) return false;
                const i = (py * W + px) * 4;
                return (
                    data[i] === tR &&
                    data[i + 1] === tG &&
                    data[i + 2] === tB &&
                    data[i + 3] === tA
                );
            };
            const stack = [[sx, sy]];
            while (stack.length) {
                const [x, y] = stack.pop();
                if (!matches(x, y)) continue;
                let lx = x;
                while (lx > 0 && matches(lx - 1, y)) lx--;
                let rx = x;
                while (rx < W - 1 && matches(rx + 1, y)) rx++;
                for (let i = lx; i <= rx; i++) {
                    mask[y * W + i] = 1;
                }
                if (lx < minX) minX = lx;
                if (rx > maxX) maxX = rx;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
                if (y > 0) {
                    for (let i = lx; i <= rx; i++) {
                        if (matches(i, y - 1)) stack.push([i, y - 1]);
                    }
                }
                if (y < H - 1) {
                    for (let i = lx; i <= rx; i++) {
                        if (matches(i, y + 1)) stack.push([i, y + 1]);
                    }
                }
            }
            return { mask, minX, minY, maxX, maxY };
        },

        /**
         * Sample visible canvas color under the pointer; sets drawingColor.
         * Pointer coords come in document space; we map to device pixels via the canvas's
         * actual backing store (which already includes both the doc→display scale and DPR).
         */
        drawingSampleColor(e) {
            const canvas = this._drawingCanvasEl;
            const ctx = this._drawingCtx;
            if (!canvas || !ctx) return;
            const docW = this.drawingDocW;
            const docH = this.drawingDocH;
            if (!docW || !docH) return;
            const { x, y } = this._drawingCanvasCoords(e);
            this.drawingRedraw();
            let ix = Math.floor((x / docW) * canvas.width);
            let iy = Math.floor((y / docH) * canvas.height);
            ix = Math.max(0, Math.min(ix, canvas.width - 1));
            iy = Math.max(0, Math.min(iy, canvas.height - 1));
            const pix = ctx.getImageData(ix, iy, 1, 1).data;
            this.drawingColor = this._drawingRgbToHex(pix[0], pix[1], pix[2]);
        },

        /**
         * Paint-bucket flood fill at the click point. Renders current state to an off-screen
         * canvas at doc resolution, flood-fills from the clicked pixel, and stores only the
         * cropped delta as a 'fill' op so existing undo/redo works unchanged. Cropping keeps
         * memory proportional to filled area, not canvas area.
         */
        async drawingFill(e) {
            if (this.currentMediaType !== 'drawing' || !this.currentMedia) return;
            const docW = this._drawingClampDim(this.drawingDocW, CONFIG.DRAWING_DEFAULT_DOC_W);
            const docH = this._drawingClampDim(this.drawingDocH, CONFIG.DRAWING_DEFAULT_DOC_H);
            if (!docW || !docH) return;
            const { x, y } = this._drawingCanvasCoords(e);
            const sx = Math.floor(x);
            const sy = Math.floor(y);
            if (sx < 0 || sy < 0 || sx >= docW || sy >= docH) return;
            const off = this._drawingRenderToOffscreen(docW, docH);
            if (!off) return;
            const offCtx = off.getContext('2d');
            if (!offCtx) return;
            const imgData = offCtx.getImageData(0, 0, docW, docH);
            const fillRGB = this._drawingHexToRgb(this.drawingColor);
            const result = this._drawingFlood(imgData, sx, sy, fillRGB);
            // Clicked on a pixel that's already the fill color (or out of bounds): no-op.
            if (!result) return;
            const w = result.maxX - result.minX + 1;
            const h = result.maxY - result.minY + 1;
            const overlay = new ImageData(w, h);
            const ovData = overlay.data;
            const { mask } = result;
            for (let py = 0; py < h; py++) {
                const srcRow = (result.minY + py) * docW + result.minX;
                const dstRow = py * w * 4;
                for (let px = 0; px < w; px++) {
                    if (mask[srcRow + px]) {
                        const di = dstRow + px * 4;
                        ovData[di] = fillRGB.r;
                        ovData[di + 1] = fillRGB.g;
                        ovData[di + 2] = fillRGB.b;
                        ovData[di + 3] = 255;
                    }
                }
            }
            let bitmap;
            try {
                bitmap = await createImageBitmap(overlay);
            } catch (err) {
                ErrorHandler.handle('drawing fill', err);
                return;
            }
            // Drawing may have closed (navigation, clear) while createImageBitmap awaited.
            if (this.currentMediaType !== 'drawing' || !this.currentMedia) {
                try { bitmap.close(); } catch (_) { /* ignore */ }
                return;
            }
            this._drawingCancelAutosave();
            this._drawingDisposeOps(this.drawingRedoStack);
            this.drawingRedoStack = [];
            this.drawingOps.push({
                type: 'fill',
                x: result.minX,
                y: result.minY,
                bitmap,
            });
            this.drawingRedraw();
            this._drawingScheduleAutosave();
        },

        /** True when there is a loaded bitmap and/or session strokes to clear away. */
        drawingClearEnabled() {
            if (this.currentMediaType !== 'drawing') return false;
            return !!(this.drawingHasRasterFromFile || (this.drawingOps && this.drawingOps.length > 0));
        },

        /**
         * Replace the in-memory drawing with a blank canvas and schedule save so the file on disk
         * becomes a fresh white PNG (same dimensions as the viewer). Drops the loaded raster.
         */
        async drawingClear() {
            if (this.currentMediaType !== 'drawing' || !this.currentMedia) return;
            if (!this._drawingBaseImage && this.drawingOps.length === 0) return;
            const ok = await this.confirmModalAsk({
                title: this.t('drawing.clear_title'),
                message: this.t('drawing.clear_confirm'),
                danger: true,
                confirmLabel: this.t('drawing.clear'),
            });
            if (!ok) return;
            this._drawingCancelAutosave();
            if (this._drawingObjectURL) {
                try {
                    URL.revokeObjectURL(this._drawingObjectURL);
                } catch (_) {
                    /* ignore */
                }
                this._drawingObjectURL = null;
            }
            this._drawingBaseImage = null;
            this.drawingHasRasterFromFile = false;
            this.drawingDraft = null;
            this.drawingIsPointerDown = false;
            this._drawingDisposeOps(this.drawingOps);
            this._drawingDisposeOps(this.drawingRedoStack);
            this.drawingOps = [];
            this.drawingRedoStack = [];
            this.drawingTextActive = false;
            this.drawingTextValue = '';
            this.drawingRedraw();
            this._drawingScheduleAutosave();
        },

        drawingPointerDown(e) {
            if (this.currentMediaType !== 'drawing' || e.button !== 0) return;
            const canvas = this._drawingCanvasEl;
            if (!canvas) return;
            const tool = this.drawingTool;
            if (tool === 'eyedropper') {
                e.preventDefault();
                this.drawingSampleColor(e);
                return;
            }
            if (tool === 'fill') {
                e.preventDefault();
                this.drawingFill(e);
                return;
            }
            if (tool === 'text') {
                e.preventDefault();
                this.drawingTextStart(e);
                return;
            }
            this._drawingCancelAutosave();
            canvas.setPointerCapture(e.pointerId);
            this._drawingPointerId = e.pointerId;
            const { x, y } = this._drawingCanvasCoords(e);
            this.drawingIsPointerDown = true;
            this._drawingDisposeOps(this.drawingRedoStack);
            this.drawingRedoStack = [];
            const lw = this.drawingLineWidth;
            const color = tool === 'eraser' ? CONFIG.DRAWING_BACKGROUND : this.drawingColor;
            if (tool === 'freehand' || tool === 'eraser') {
                this.drawingDraft = { type: 'stroke', color, lineWidth: lw, points: [[x, y]] };
            } else if (tool === 'line') {
                this.drawingDraft = { type: 'line', color, lineWidth: lw, x1: x, y1: y, x2: x, y2: y };
            } else if (tool === 'rect') {
                this.drawingDraft = { type: 'rect', color, lineWidth: lw, x, y, w: 0, h: 0 };
            } else if (tool === 'ellipse') {
                this.drawingDraft = { type: 'ellipse', color, lineWidth: lw, x, y, w: 0, h: 0 };
            }
            this.drawingRedraw();
        },
        
        drawingPointerMove(e) {
            if (!this.drawingIsPointerDown || this.currentMediaType !== 'drawing') return;
            const { x, y } = this._drawingCanvasCoords(e);
            const d = this.drawingDraft;
            if (!d) return;
            if (d.type === 'stroke') {
                const pts = d.points;
                const last = pts[pts.length - 1];
                const dx = x - last[0];
                const dy = y - last[1];
                if (dx * dx + dy * dy < 1) return;
                pts.push([x, y]);
                this._drawingScheduleRedraw();
                return;
            }
            if (d.type === 'line') {
                d.x2 = x;
                d.y2 = y;
            } else if (d.type === 'rect' || d.type === 'ellipse') {
                d.w = x - d.x;
                d.h = y - d.y;
            }
            this._drawingScheduleRedraw();
        },
        
        drawingPointerUp(e) {
            if (!this.drawingIsPointerDown || this.currentMediaType !== 'drawing') return;
            const canvas = this._drawingCanvasEl;
            if (canvas && this._drawingPointerId === e.pointerId) {
                try {
                    canvas.releasePointerCapture(e.pointerId);
                } catch (_) {
                    /* ignore */
                }
            }
            this._drawingPointerId = null;
            this.drawingIsPointerDown = false;
            const d = this.drawingDraft;
            this.drawingDraft = null;
            if (!d) {
                this.drawingRedraw();
                return;
            }
            if (d.type === 'stroke') {
                if (!d.points || d.points.length < 2) {
                    this.drawingRedraw();
                    return;
                }
                this.drawingOps.push({
                    type: 'stroke',
                    color: d.color,
                    lineWidth: d.lineWidth,
                    points: d.points.slice(),
                });
            } else if (d.type === 'line') {
                const dx = d.x2 - d.x1;
                const dy = d.y2 - d.y1;
                if (dx * dx + dy * dy < 4) {
                    this.drawingRedraw();
                    return;
                }
                this.drawingOps.push({
                    type: 'line',
                    color: d.color,
                    lineWidth: d.lineWidth,
                    x1: d.x1,
                    y1: d.y1,
                    x2: d.x2,
                    y2: d.y2,
                });
            } else if (d.type === 'rect' || d.type === 'ellipse') {
                if (Math.abs(d.w) < 2 && Math.abs(d.h) < 2) {
                    this.drawingRedraw();
                    return;
                }
                this.drawingOps.push({
                    type: d.type,
                    color: d.color,
                    lineWidth: d.lineWidth,
                    x: d.x,
                    y: d.y,
                    w: d.w,
                    h: d.h,
                });
            }
            this.drawingRedraw();
            this._drawingScheduleAutosave();
        },
        
        drawingUndo() {
            if (this.drawingOps.length === 0) return;
            this.drawingRedoStack.push(this.drawingOps.pop());
            this.drawingRedraw();
            this._drawingScheduleAutosave();
        },
        
        drawingRedo() {
            if (this.drawingRedoStack.length === 0) return;
            this.drawingOps.push(this.drawingRedoStack.pop());
            this.drawingRedraw();
            this._drawingScheduleAutosave();
        },
        
        /**
         * Text tool — single-line, commit-once. Clicking spawns a floating input at the click
         * point; Enter or blur rasterizes it into a 'text' op (drawn in DOC space via
         * ctx.fillText so it scales with the canvas). Esc cancels. One op per commit, so
         * undo/redo needs no special handling.
         */
        drawingTextStart(e) {
            const canvas = this._drawingCanvasEl;
            if (!canvas) return;
            // If a previous input was still open (e.g. mobile pointerdown before blur fires),
            // commit it first so we never lose typed text.
            if (this.drawingTextActive) {
                this.drawingTextCommit();
            }
            // CSS coords are stored relative to the WRAP (the input's offset parent), not the
            // canvas: the wrap is a flex container that centers the canvas, so when the canvas
            // is narrower than the wrap there are gutters on either side that would otherwise
            // shift the floating input away from the click point.
            const wrap = this.$refs.drawingCanvasWrap || canvas.parentElement;
            const wrapRect = wrap.getBoundingClientRect();
            const { x: docX, y: docY } = this._drawingCanvasCoords(e);
            this.drawingTextDocX = docX;
            this.drawingTextDocY = docY;
            this.drawingTextCssX = e.clientX - wrapRect.left;
            this.drawingTextCssY = e.clientY - wrapRect.top;
            this.drawingTextDocFontSize = Math.max(14, this.drawingLineWidth * 6);
            this.drawingTextValue = '';
            this.drawingTextActive = true;
            this.drawingDraft = null;
            this.$nextTick(() => {
                const el = document.getElementById('drawing-text-input');
                if (!el) return;
                // Wipe any leftover text from a previous session before focusing — contenteditable
                // doesn't auto-clear from setting drawingTextValue alone.
                el.textContent = '';
                el.focus();
            });
        },
        
        /**
         * Normalize text-tool input: ctx.fillText renders line breaks as tofu, and Firefox
         * treats contenteditable="plaintext-only" as "true" so pasted newlines sneak into
         * textContent. Length is clamped so a giant paste can't bloat the op.
         */
        _drawingTextSanitize(s) {
            if (typeof s !== 'string' || s.length === 0) return '';
            const collapsed = s.replace(/[\r\n\t\v\f]+/g, ' ');
            return collapsed.length > 1024 ? collapsed.slice(0, 1024) : collapsed;
        },
        
        /**
         * Live preview for the text tool. The contenteditable div is transparent, so what the
         * user sees is drawingRedraw painting from drawingDraft — routing in-progress text
         * through the same ctx.fillText path as the commit guarantees zero pixel drift.
         */
        drawingTextOnInput(e) {
            if (!this.drawingTextActive) return;
            const text = this._drawingTextSanitize(e.target.textContent || '');
            this.drawingTextValue = text;
            if (text.length === 0) {
                this.drawingDraft = null;
            } else {
                this.drawingDraft = {
                    type: 'text',
                    color: this.drawingColor,
                    x: this.drawingTextDocX,
                    y: this.drawingTextDocY,
                    text,
                    fontSize: this.drawingTextDocFontSize,
                };
            }
            this._drawingScheduleRedraw();
        },
        
        drawingTextCommit() {
            if (!this.drawingTextActive) return;
            // Read straight from the DOM so we capture the very last keystroke even if the
            // @input event hasn't fired yet (it usually has, but Enter can race it).
            const el = document.getElementById('drawing-text-input');
            const raw = el ? (el.textContent || '') : (this.drawingTextValue || '');
            const text = this._drawingTextSanitize(raw).trim();
            const docX = this.drawingTextDocX;
            const docY = this.drawingTextDocY;
            const fontSize = this.drawingTextDocFontSize;
            const color = this.drawingColor;
            this.drawingTextActive = false;
            this.drawingTextValue = '';
            this.drawingDraft = null;
            if (el) el.textContent = '';
            if (!text) {
                this.drawingRedraw();
                return;
            }
            this._drawingDisposeOps(this.drawingRedoStack);
            this.drawingRedoStack = [];
            this.drawingOps.push({
                type: 'text',
                color,
                x: docX,
                y: docY,
                text,
                fontSize,
            });
            this.drawingRedraw();
            this._drawingScheduleAutosave();
        },
        
        drawingTextCancel() {
            if (!this.drawingTextActive) return;
            this.drawingTextActive = false;
            this.drawingTextValue = '';
            this.drawingDraft = null;
            const el = document.getElementById('drawing-text-input');
            if (el) el.textContent = '';
            this.drawingRedraw();
        },
        
        /**
         * Persist the flattened canvas to disk (Ctrl+S, autosave). Same feedback as saveNote:
         * header "Saved" only — never clears stroke undo/redo or reloads the image; stacks reset when
         * opening another drawing via initDrawingViewer().
         */
        async drawingSave() {
            if (!this.currentMedia || this.currentMediaType !== 'drawing') return;
            // Commit any in-progress text BEFORE the in-flight guard so the typed value
            // makes it into drawingOps before the next line wipes drawingDraft. Otherwise
            // Ctrl+S (or autosave) mid-typing would silently drop whatever the user just
            // typed from the saved PNG. drawingTextCommit will trigger another autosave,
            // but that's harmless — the next save just re-uploads the same bytes.
            if (this.drawingTextActive) {
                this.drawingTextCommit();
            }
            if (this._drawingSaveInFlight) {
                this._drawingSaveQueued = true;
                return;
            }
            this._drawingSaveInFlight = true;
            try {
                this._drawingCancelAutosave();
                this.drawingDraft = null;
                this.drawingIsPointerDown = false;
                // Render onto an off-screen canvas at the exact document size. This makes the
                // exported PNG byte-deterministic across devices: same ops, same dimensions →
                // identical bytes regardless of DPR, window size, or zoom level. The off-screen
                // canvas is allocated per save (microseconds for 1600×1000) so dimension changes
                // from a future "resize drawing" feature can never leak between saves.
                const docW = this._drawingClampDim(this.drawingDocW, CONFIG.DRAWING_DEFAULT_DOC_W);
                const docH = this._drawingClampDim(this.drawingDocH, CONFIG.DRAWING_DEFAULT_DOC_H);
                const off = this._drawingRenderToOffscreen(docW, docH);
                if (!off) return;
                // Keep the visible canvas in sync (cosmetic; UI doesn't have to wait for the upload).
                this.drawingRedraw();
                const blob = await new Promise((resolve, reject) => {
                    off.toBlob((b) => (b ? resolve(b) : reject(new Error('toBlob failed'))), 'image/png');
                });
                this.isSaving = true;
                try {
                    const enc = this._drawingEncodeMediaPath();
                    const res = await fetch(this.projectApiUrl(`/api/media/${enc}`), {
                        method: 'PUT',
                        body: blob,
                        headers: { 'Content-Type': 'image/png' },
                        credentials: 'same-origin',
                    });
                    if (!res.ok) {
                        const err = await res.json().catch(() => ({}));
                        let detail = err.detail;
                        if (Array.isArray(detail)) {
                            detail = detail.map((d) => d.msg || d).join(', ');
                        }
                        throw new Error(detail || res.statusText);
                    }
                    // Drawing file already in this.notes — only metadata changed
                    // (size/mtime). Bump locally instead of a full /api/notes scan.
                    const rec = this.notes.find(n => n.path === this.currentMedia);
                    if (rec) {
                        rec.size = blob.size;
                        rec.modified = this._isoNow();
                    }
                    this.lastSaved = true;
                    setTimeout(() => {
                        this.lastSaved = false;
                    }, CONFIG.SAVE_INDICATOR_DURATION);
                } catch (error) {
                    ErrorHandler.handle('save drawing', error);
                } finally {
                    this.isSaving = false;
                }
            } finally {
                this._drawingSaveInFlight = false;
                if (this._drawingSaveQueued) {
                    this._drawingSaveQueued = false;
                    queueMicrotask(() => {
                        if (this.currentMedia && this.currentMediaType === 'drawing') {
                            this.drawingSave();
                        }
                    });
                }
            }
        },
        
        // Single click entry point for the preview pane.
        handlePreviewClick(event) {
            if (this.toggleTaskFromPreview(event)) return;
            this.handleInternalLink(event);
        },

        /**
         * The checkbox a click should toggle: the box itself, or the one belonging to
         * the task item whose text was clicked. Returns null when the click was meant
         * for something else — following a link, playing a video, selecting text.
         */
        _taskBoxForClick(event) {
            const target = event.target;
            if (!target || !target.closest) return null;

            if (target.tagName === 'INPUT' && target.type === 'checkbox') return target;

            // Anything with its own click behaviour, plus code blocks, which people
            // click to read and copy rather than to tick something off.
            if (target.closest('a, img, video, audio, iframe, pre, button, label, summary')) return null;

            // detail > 1 is the second half of a double-click, which is someone
            // selecting a word rather than aiming at the item.
            if (event.detail !== 1) return null;
            const selection = window.getSelection();
            if (selection && !selection.isCollapsed) return null;

            const item = target.closest('li');
            if (!item) return null;

            // First box in document order belongs to this item unless it sits in a
            // nested one, which is the case when a plain bullet has task children.
            const box = item.querySelector('input[type="checkbox"][data-task-index]');
            return box && box.closest('li') === item ? box : null;
        },

        /**
         * Every task in the note to the opposite of the clicked one, so ticking one box
         * off a mixed list ticks the rest. A single assignment, so one Ctrl+Z undoes it.
         */
        _toggleAllTasksFromPreview(box) {
            const index = parseInt(box.getAttribute('data-task-index'), 10);
            if (!Number.isInteger(index)) return false;

            const taskLines = this._scanTaskLines(this.noteContent);
            const clickedLine = taskLines[index];
            if (clickedLine === undefined) return false;

            const lines = this.noteContent.split('\n');
            const clicked = lines[clickedLine].match(TASK_ITEM_RE);
            if (!clicked) return false;

            // Intent comes from the source, not the DOM: clicking the box has already
            // flipped the input, clicking the text next to it has not.
            const nextState = clicked[2] === ' ' ? 'x' : ' ';
            let changed = 0;

            for (const lineIdx of taskLines) {
                const updated = lines[lineIdx].replace(TASK_ITEM_RE, (m, prefix) => prefix + nextState);
                if (updated !== lines[lineIdx]) {
                    lines[lineIdx] = updated;
                    changed++;
                }
            }
            if (!changed) return true;

            this.noteContent = lines.join('\n');
            this.autoSave();
            this.toast(
                this.t(nextState === 'x' ? 'editor.tasks_all_checked' : 'editor.tasks_all_unchecked',
                    { changed, total: taskLines.length })
            );
            return true;
        },

        /** Tick/untick the clicked task item in the source. True when it was a task. */
        toggleTaskFromPreview(event) {
            const box = this._taskBoxForClick(event);
            if (!box) return false;

            // Ctrl (Cmd on a Mac) applies the change to every task in the note. Ctrl
            // leaves the text selection alone, unlike Shift, so the guards in
            // _taskBoxForClick hold for the box and the item text alike.
            if (event.ctrlKey || event.metaKey) return this._toggleAllTasksFromPreview(box);

            const index = parseInt(box.getAttribute('data-task-index'), 10);
            if (!Number.isInteger(index)) return false;

            // Rescanned per click: the note can change between render and click.
            const lineIdx = this._scanTaskLines(this.noteContent)[index];
            if (lineIdx === undefined) return false;

            const lines = this.noteContent.split('\n');
            const toggled = lines[lineIdx].replace(
                TASK_ITEM_RE,
                (match, prefix, state) => prefix + (state === ' ' ? 'x' : ' ')
            );
            if (toggled === lines[lineIdx]) return false;

            lines[lineIdx] = toggled;
            this.noteContent = lines.join('\n');
            this.autoSave();
            return true;
        },

        // Handle clicks on internal links in preview
        handleInternalLink(event) {
            // Check if clicked element is a link
            const link = event.target.closest('a');
            if (!link) return;
            
            const href = link.getAttribute('href');
            if (!href) return;
            
            // Check if it's an external link or API path (media files, etc.)
            // Safe external protocols: http, https, mailto, tel, ssh, ftp, sftp, and app deep links
            const externalProtocols = ['http://', 'https://', '//', 'mailto:', 'tel:', 'ssh:', 'ftp:', 'sftp:', 'slack:', 'discord:', 'teams:', 'vscode:', 'zoom:', 'whatsapp:', 'telegram:', 'signal:', 'spotify:', 'steam:', 'magnet:', '/api/'];
            if (externalProtocols.some(p => href.startsWith(p))) {
                return; // Let external links and API paths work normally
            }
            
            // Prevent default navigation for internal links
            event.preventDefault();
            
            // Parse href into note path and anchor (e.g., "note.md#section" -> notePath="note.md", anchor="section")
            const decodedHref = decodeURIComponent(href);
            const hashIndex = decodedHref.indexOf('#');
            const rawPath = hashIndex !== -1 ? decodedHref.substring(0, hashIndex) : decodedHref;
            const anchor = hashIndex !== -1 ? decodedHref.substring(hashIndex + 1) : null;

            // Root-relative hrefs like /folder/note are vault paths with a slash bolted
            // on, and vault paths carry none. Protocol-relative //host already returned
            // above as external, so nothing here can be a host.
            const notePath = rawPath.replace(/^\/+/, '');
            
            // If it's just an anchor link (#heading), scroll within current note
            if (!notePath && anchor) {
                this.scrollToAnchor(anchor);
                return;
            }
            
            // Skip if no path
            if (!notePath) return;
            
            // Find the note by path (try exact match first, then with .md extension)
            let targetNote = this.notes.find(n => 
                n.path === notePath || 
                n.path === notePath + '.md'
            );
            
            if (!targetNote && this.currentNote) {
                // Resolve href relative to the current note's folder (standard
                // markdown behavior). Fixes `[X](sibling.md)` inside a subfolder
                // note — the vault-root exact match above misses it. Issue #262.
                const resolved = this.resolveMarkdownMediaPathForNote(this.currentNote, notePath);
                if (resolved && resolved !== notePath) {
                    const resolvedLower = resolved.toLowerCase();
                    targetNote = this.notes.find(n =>
                        n.path === resolved ||
                        n.path === resolved + '.md' ||
                        n.path.toLowerCase() === resolvedLower ||
                        n.path.toLowerCase() === resolvedLower + '.md'
                    );
                }
            }
            
            if (!targetNote) {
                // Try to find by name (in case link uses just the note name without path).
                // n.name stores the stem (no .md), so also compare against notePath
                // with any .md suffix stripped — otherwise `[X](FILE.md)` never
                // matches the "FILE" name. Issue #262.
                const notePathStem = notePath.replace(/\.md$/i, '');
                const notePathStemLower = notePathStem.toLowerCase();
                targetNote = this.notes.find(n => 
                    n.name === notePath || 
                    n.name === notePathStem ||
                    n.name.toLowerCase() === notePath.toLowerCase() ||
                    n.name.toLowerCase() === notePathStemLower
                );
            }
            
            if (!targetNote) {
                // Last resort: case-insensitive path matching
                targetNote = this.notes.find(n => 
                    n.path.toLowerCase() === notePath.toLowerCase() ||
                    n.path.toLowerCase() === (notePath + '.md').toLowerCase()
                );
            }
            
            if (targetNote) {
                // Load the note, then scroll to anchor if present
                this.loadNote(targetNote.path).then(() => {
                    if (anchor) {
                        // Small delay to ensure content is rendered
                        setTimeout(() => this.scrollToAnchor(anchor), 100);
                    }
                });
            } else {
                this.confirmModalAsk({
                    message: this.t('notes.create_from_link', { path: notePath }),
                    danger: false,
                    title: this.t('sidebar.new_note'),
                    confirmLabel: this.t('common.create'),
                }).then((ok) => {
                    if (ok) this.createNote(null, notePath);
                });
            }
        },
        
        // Scroll to an anchor (heading) by slug - reuses outline data
        scrollToAnchor(anchor) {
            // Normalize the anchor (GitHub-style slug)
            const targetSlug = anchor
                .toLowerCase()
                .replace(/[^\w\s-]/g, '')
                .replace(/\s+/g, '-')
                .replace(/-+/g, '-');
            
            // Find matching heading in outline
            const heading = this.outline.find(h => h.slug === targetSlug);
            
            if (heading) {
                this.scrollToHeading(heading);
            } else {
                // Fallback: try to find heading by exact text match
                const headingByText = this.outline.find(h => 
                    h.text.toLowerCase().replace(/\s+/g, '-') === anchor.toLowerCase()
                );
                if (headingByText) {
                    this.scrollToHeading(headingByText);
                }
            }
        },
        
        
        cancelDrag() {
            // Cancel any active drag operation (triggered by ESC key)
            this.draggedItem = null;
            this.dropTarget = null;
            this.dragOverFolder = null;
            // Reset styles - only query elements with drag-over class (more efficient)
            document.querySelectorAll('.legacy-folder-item').forEach(el => el.style.opacity = '1');
            document.querySelectorAll('.legacy-note-item').forEach(el => el.style.opacity = '1');
            document.querySelectorAll('.drag-over').forEach(el => el.classList.remove('drag-over'));
        },
        
        async onFolderDrop(targetFolderPath) {
            // Ignore if we're dropping into the editor
            if (this.dropTarget === 'editor') {
                return;
            }
            if (!this.requireProjectForDocumentAction()) return;
            
            // Capture dragged item info immediately (ondragend may clear it)
            if (!this.draggedItem) return;
            const { path: draggedPath, type: draggedType } = this.draggedItem;
            
            // Determine item category for endpoint selection
            const isFolder = draggedType === 'folder';
            const isNote = draggedType === 'note';
            const isMedia = !isFolder && !isNote; // image, audio, video, document
            
            // Handle folder drop
            if (isFolder) {
                // Prevent dropping folder into itself or its subfolders
                if (targetFolderPath === draggedPath || 
                    targetFolderPath.startsWith(draggedPath + '/')) {
                    this.toast(this.t('folders.cannot_move_into_self'), { type: 'warning' });
                    return;
                }
                
                const folderName = draggedPath.split('/').pop();
                const newPath = targetFolderPath ? `${targetFolderPath}/${folderName}` : folderName;
                
                if (newPath === draggedPath) return;
                
                const oldPrefix = draggedPath + '/';
                const newPrefix = newPath + '/';
                const wasExpanded = this.expandedFolders.has(draggedPath);
                
                this._optimisticRenameFolderTree(draggedPath, newPath);
                this._rebuildTreeAfterMutation();
                
                const favoritesInFolder = this.favorites.filter(f => f.startsWith(oldPrefix));
                if (favoritesInFolder.length > 0) {
                    const newFavorites = this.favorites.map(f =>
                        f.startsWith(oldPrefix) ? newPrefix + f.substring(oldPrefix.length) : f
                    );
                    this.favorites = newFavorites;
                    this.favoritesSet = new Set(newFavorites);
                    this.saveFavorites();
                }
                if (wasExpanded) {
                    this.expandedFolders.delete(draggedPath);
                    this.expandedFolders.add(newPath);
                    this.saveExpandedFolders();
                }
                if (this.currentNote && this.currentNote.startsWith(oldPrefix)) {
                    this.currentNote = newPrefix + this.currentNote.substring(oldPrefix.length);
                }
                
                try {
                    const response = await fetch(this.projectApiUrl('/api/folders/move'), {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ oldPath: draggedPath, newPath })
                    });
                    if (!response.ok) {
                        const errorData = await response.json().catch(() => ({}));
                        throw new Error(errorData.detail || this.t('move.failed_folder'));
                    }
                    await this.loadSharedNotePaths();
                } catch (error) {
                    console.error('Failed to move folder:', error);
                    this.toast(error.message || this.t('move.failed_folder'), { type: 'error' });
                    await this.loadNotes({ silent: true });
                }
                return;
            }
            
            // Handle note or media drop into folder
            const item = this.notes.find(n => n.path === draggedPath);
            if (!item) return;
            
            const filename = draggedPath.split('/').pop();
            const newPath = targetFolderPath ? `${targetFolderPath}/${filename}` : filename;
            
            if (newPath === draggedPath) return;
            
            const wasFavorited = isNote && this.favoritesSet.has(draggedPath);
            const wasCurrentNote = this.currentNote === draggedPath;
            const wasCurrentMedia = this.currentMedia === draggedPath;
            
            this._optimisticRenameNote(draggedPath, newPath);
            this._rebuildTreeAfterMutation();
            
            if (wasFavorited) {
                this.favorites = this.favorites.map(f => f === draggedPath ? newPath : f);
                this.favoritesSet = new Set(this.favorites);
                this.saveFavorites();
            }
            if (wasCurrentNote) this.currentNote = newPath;
            if (wasCurrentMedia) this.currentMedia = newPath;
            
            try {
                const endpoint = isMedia ? '/api/media/move' : '/api/notes/move';
                const response = await fetch(this.projectApiUrl(endpoint), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ oldPath: draggedPath, newPath })
                });
                if (!response.ok) {
                    const errorData = await response.json().catch(() => ({}));
                    const errorKey = isMedia ? 'move.failed_media' : 'move.failed_note';
                    throw new Error(errorData.detail || this.t(errorKey));
                }
                if (isNote) await this.loadSharedNotePaths();
            } catch (error) {
                console.error(`Failed to move ${isMedia ? 'media' : 'note'}:`, error);
                this.toast(error.message || this.t(isMedia ? 'move.failed_media' : 'move.failed_note'), { type: 'error' });
                await this.loadNotes({ silent: true });
            }
        },
        
        
        // Load a specific note
        async loadNote(notePath, updateHistory = true, searchQuery = '') {
            if (!this.requireProjectForDocumentAction()) return;
            try {
                // A note switch is another explicit boundary for a rule
                // document. Finish its pending structured import before the
                // current-note pointer changes, so the save cannot land on the
                // newly selected file.
                if (this.currentNote && this.storyRuleSyncPending) {
                    await this.flushStoryRuleSync();
                }
                // Close mobile sidebar when a note is selected
                this.mobileSidebarOpen = false;

                const response = await fetch(this.projectApiUrl(`/api/notes/${notePath}`));
                
                // Check if note exists
                if (!response.ok) {
                    if (response.status === 404) {
                        // Note not found - silently redirect to home
                        window.history.replaceState({ homepageFolder: this.selectedHomepageFolder || '' }, '', '/');
                        this.currentNote = '';
                        this.noteContent = '';
                        this.closeMediaViewer();
                        document.title = this.appName;
                        return;
                    }
                    throw new Error(`HTTP error! status: ${response.status}`);
                }
                
                const data = await response.json();

                this.currentNote = notePath;
                this.storyRuleSyncPending = false;
                this.storyRuleCompositionActive = false;
                this.syncStoryChapterToCurrentNote(notePath);
                this._lastRenderedContent = ''; // Clear render cache for new note
                this._lastRenderedNote = '';
                this._cachedRenderedHTML = '';
                this._initializedVideoSources = new Set(); // Clear video cache for new note
                this.noteContent = data.content;
                // Direct URL navigation reaches loadNote without going through
                // openStoryChapter. Refresh after the chapter binding and body
                // are both current so semantic decorations are ready on first paint.
                await this.refreshStorySemantics();
                // Note: scroll restoration happens later in the post-$nextTick block below
                // (where the existing scrollToTop call used to live), via _restoreNoteScroll().
                // Doing it there means a single, unified restore path instead of two racing
                // ones. See the post-$nextTick block for the full timing rationale.
                this.currentNoteName = notePath.split('/').pop().replace('.md', '');
                this.closeMediaViewer(); // Clear image viewer when loading a note
                this.shareInfo = null; // Reset share info for new note
                
                // Update browser tab title
                document.title = `${this.currentNoteName} - ${this.appName}`;
                this.lastSaved = false;
                
                // Extract outline for TOC panel
                this.extractOutline(data.content);

                // Store backlinks from API response
                this.backlinks = data.backlinks || [];

                // Initialize undo/redo history for this note (with cursor at start)
                this.undoHistory = [{ content: data.content, cursorPos: 0 }];
                this.redoHistory = [];
                this.hasPendingHistoryChanges = false;
                
                // Update browser URL and history
                if (updateHistory) {
                    // Encode the path properly (spaces become %20, etc.)
                    const pathWithoutExtension = notePath.replace('.md', '');
                    // Encode each path segment to handle special characters
                    const encodedPath = pathWithoutExtension.split('/').map(segment => encodeURIComponent(segment)).join('/');
                    let url = `/${encodedPath}`;
                    // Add search query parameter if present
                    if (searchQuery) {
                        url += `?search=${encodeURIComponent(searchQuery)}`;
                    }
                    window.history.pushState(
                        { 
                            notePath: notePath, 
                            searchQuery: searchQuery,
                            homepageFolder: this.selectedHomepageFolder || '' // Save current folder state
                        },
                        '',
                        url
                    );
                }
                
                // Calculate stats if plugin enabled
                if (this.statsPluginEnabled) {
                    this.calculateStats();
                }
                
                // Parse frontmatter metadata
                this.parseMetadata();
                
                // Store search query for highlighting
                if (searchQuery) {
                    this.currentSearchHighlight = searchQuery;
                } else {
                    // Clear highlights if no search query
                    this.currentSearchHighlight = '';
                }
                
                // Expand folder tree to show the loaded note
                this.expandFolderForNote(notePath);
                
                // Use $nextTick twice to ensure Alpine.js has time to:
                // 1. First tick: expand folders and update DOM
                // 2. Second tick: highlight the note and setup everything else
                this.$nextTick(() => {
                    this.$nextTick(() => {
                        this.refreshDOMCache();
                        this.setupScrollSync();
                        // First pass: editor is ready (textarea reflows synchronously). Preview
                        // may still have scrollHeight=0 because the markdown render pipeline
                        // (marked + MathJax + Mermaid + syntax highlighting) is async.
                        this._restoreNoteScroll();
                        // Second pass on a later frame: by now the preview pane has typically
                        // rendered and laid out, so its scrollTop write actually sticks. The
                        // helper is idempotent — re-running for the editor is a no-op.
                        requestAnimationFrame(() => {
                            requestAnimationFrame(() => {
                                this._restoreNoteScroll();
                            });
                        });

                        // Apply or clear search highlighting
                        if (searchQuery) {
                            // Pass true to focus editor when loading from search result
                            this.highlightSearchTerm(searchQuery, true);
                        } else {
                            this.clearSearchHighlights();
                        }
                        
                        // Scroll note into view in sidebar if needed
                        this.scrollNoteIntoView(notePath);
                    });
                });
                
            } catch (error) {
                ErrorHandler.handle('load note', error);
            }
        },
        
        // Load item (note or media) from URL path
        loadItemFromURL() {
            if (!this.storyProjectReady()) {
                if (window.location.pathname !== '/') {
                    window.history.replaceState({ homepageFolder: '' }, '', '/');
                }
                return;
            }
            // Get path from URL (e.g., /folder/note or /folder/image.png)
            let path = window.location.pathname;
            
            // Strip .md extension if present (for MKdocs/Zensical integration)
            if (path.toLowerCase().endsWith('.md')) {
                path = path.slice(0, -3);
                // Update URL bar to show clean path without .md
                window.history.replaceState(null, '', path);
            }
            
            // Skip if root path or static assets
            if (path === '/' || path.startsWith('/static/') || path.startsWith('/api/')) {
                return;
            }
            
            // Remove leading slash and decode URL encoding (e.g., %20 -> space)
            const decodedPath = decodeURIComponent(path.substring(1));
            
            // Check if this is a media file (image, audio, video, PDF)
            const matchedItem = this.notes.find(n => n.path === decodedPath);
            
            if (matchedItem && matchedItem.type !== 'note') {
                // It's a media file, view it
                this.viewMedia(decodedPath, matchedItem.type, false); // false = don't update history
            } else {
                // It's a note, add .md extension and load it
                const notePath = decodedPath + '.md';
                
                // Parse query string for search parameter
                const urlParams = new URLSearchParams(window.location.search);
                const searchParam = urlParams.get('search');
                
                // Try to load the note directly - the backend will handle 404 if it doesn't exist
                // This is more robust than checking the frontend notes list
                this.loadNote(notePath, false, searchParam || '');
                
                // If there's a search parameter, populate the search box and trigger search
                if (searchParam) {
                    this.searchQuery = searchParam;
                    // Trigger search to populate results list
                    this.searchNotes();
                }
            }
        },
        
        // Highlight search term in editor and preview
        highlightSearchTerm(query, focusEditor = false) {
            if (!query || !query.trim()) {
                this.clearSearchHighlights();
                return;
            }
            
            const searchTerm = query.trim();
            
            // Highlight in editor (textarea)
            this.highlightInEditor(searchTerm, focusEditor);
            
            // Highlight in preview (rendered HTML)
            this.highlightInPreview(searchTerm);
        },
        
        // Highlight search term in the editor textarea
        highlightInEditor(searchTerm, shouldFocus = false) {
            const editor = this._domCache.editor || document.getElementById('editor');
            if (!editor) return;
            
            // For textarea, we can't directly highlight text, but we can scroll to first match
            const content = editor.value;
            const lowerContent = content.toLowerCase();
            const lowerTerm = searchTerm.toLowerCase();
            const index = lowerContent.indexOf(lowerTerm);
            
            if (index !== -1) {
                // Calculate line number to scroll to
                const textBefore = content.substring(0, index);
                const lineNumber = textBefore.split('\n').length;
                
                // Scroll to approximate position
                const lineHeight = 20; // Approximate line height in pixels
                editor.scrollTop = (lineNumber - 5) * lineHeight; // Scroll a bit above to show context
                
                // Only focus and select if explicitly requested (e.g., from search result click)
                if (shouldFocus) {
                    editor.focus();
                    editor.setSelectionRange(index, index + searchTerm.length);
                    
                    // Blur immediately so the selection stays visible but editor isn't focused
                    setTimeout(() => editor.blur(), 100);
                }
            }
        },
        
        // Highlight search term in the preview pane
        highlightInPreview(searchTerm) {
            const preview = document.querySelector('.markdown-preview');
            if (!preview) return;
            
            // Remove existing highlights
            this.clearSearchHighlights();
            
            // Create a tree walker to find all text nodes
            const walker = document.createTreeWalker(
                preview,
                NodeFilter.SHOW_TEXT,
                null,
                false
            );
            
            const textNodes = [];
            let node;
            while (node = walker.nextNode()) {
                // Skip code blocks and pre tags
                if (node.parentElement.tagName === 'CODE' || 
                    node.parentElement.tagName === 'PRE') {
                    continue;
                }
                textNodes.push(node);
            }
            
            const lowerTerm = searchTerm.toLowerCase();
            let matchIndex = 0;
            
            // Highlight matches in text nodes
            textNodes.forEach(textNode => {
                const text = textNode.textContent;
                const lowerText = text.toLowerCase();
                
                if (lowerText.includes(lowerTerm)) {
                    const fragment = document.createDocumentFragment();
                    let lastIndex = 0;
                    let index;
                    
                    while ((index = lowerText.indexOf(lowerTerm, lastIndex)) !== -1) {
                        // Add text before match
                        if (index > lastIndex) {
                            fragment.appendChild(
                                document.createTextNode(text.substring(lastIndex, index))
                            );
                        }
                        
                        // Add highlighted match
                        const mark = document.createElement('mark');
                        mark.className = 'search-highlight';
                        mark.setAttribute('data-match-index', matchIndex);
                        mark.textContent = text.substring(index, index + searchTerm.length);
                        
                        // First match is active (styled via CSS)
                        if (matchIndex === 0) {
                            mark.classList.add('active-match');
                        }
                        
                        fragment.appendChild(mark);
                        matchIndex++;
                        
                        lastIndex = index + searchTerm.length;
                    }
                    
                    // Add remaining text
                    if (lastIndex < text.length) {
                        fragment.appendChild(
                            document.createTextNode(text.substring(lastIndex))
                        );
                    }
                    
                    // Replace text node with highlighted fragment
                    textNode.parentNode.replaceChild(fragment, textNode);
                }
            });
            
            // Update total matches and reset current index
            this.totalMatches = matchIndex;
            this.currentMatchIndex = matchIndex > 0 ? 0 : -1;
            
            // Scroll to first match
            if (this.totalMatches > 0) {
                this.scrollToMatch(0);
            }
        },
        
        // Navigate to next search match
        nextMatch() {
            if (this.totalMatches === 0) return;
            
            this.currentMatchIndex = (this.currentMatchIndex + 1) % this.totalMatches;
            this.scrollToMatch(this.currentMatchIndex);
        },
        
        // Navigate to previous search match
        previousMatch() {
            if (this.totalMatches === 0) return;
            
            this.currentMatchIndex = (this.currentMatchIndex - 1 + this.totalMatches) % this.totalMatches;
            this.scrollToMatch(this.currentMatchIndex);
        },
        
        // Scroll to a specific match index
        scrollToMatch(index) {
            const preview = document.querySelector('.markdown-preview');
            if (!preview) return;
            
            const allMatches = preview.querySelectorAll('mark.search-highlight');
            if (index < 0 || index >= allMatches.length) return;
            
            // Update styling - make current match prominent (via CSS class)
            allMatches.forEach((mark, i) => {
                mark.classList.toggle('active-match', i === index);
            });
            
            // Scroll to the match
            const targetMatch = allMatches[index];
            const previewContainer = this._domCache.previewContainer;
            if (previewContainer && targetMatch) {
                const elementTop = targetMatch.offsetTop;
                previewContainer.scrollTop = elementTop - 100; // Scroll with some offset
            }
        },
        
        // Clear search highlights
        clearSearchHighlights() {
            const preview = document.querySelector('.markdown-preview');
            if (!preview) return;
            
            const highlights = preview.querySelectorAll('mark.search-highlight');
            highlights.forEach(mark => {
                const text = document.createTextNode(mark.textContent);
                mark.parentNode.replaceChild(text, mark);
            });
            
            // Normalize text nodes to merge adjacent text nodes
            preview.normalize();
            
            // Reset match counters
            this.totalMatches = 0;
            this.currentMatchIndex = -1;
        },
        
        // =====================================================
        // DROPDOWN MENU SYSTEM
        // =====================================================
        
        // Shift+click always forces the chooser regardless of newButtonAction.
        toggleNewDropdown(event) {
            const wantsChooser =
                (event && event.shiftKey) ||
                !this.newButtonAction ||
                this.newButtonAction === 'chooser';
            
            if (wantsChooser) {
                this._openNewDropdownChooser(event);
                return;
            }
            
            switch (this.newButtonAction) {
                case 'chapter':  this.createChapterNote();    break;
                case 'project':  this.openStoryProjectCreator(); break;
                case 'note':     this.createNote();         break;
                case 'folder':   this.createFolder();       break;
                case 'template': this.openTemplateModal();  break;
                case 'drawing':  this.createNewDrawing();   break;
                default:         this._openNewDropdownChooser(event);
            }
        },
        
        _openNewDropdownChooser(event) {
            this.showNewDropdown = true;
            
            if (event && event.target) {
                const rect = event.target.getBoundingClientRect();
                let top = rect.bottom + 4;
                let left = rect.left;
                
                const dropdownWidth = 200;
                const dropdownHeight = 330;
                if (left + dropdownWidth > window.innerWidth) {
                    left = rect.right - dropdownWidth;
                }
                if (top + dropdownHeight > window.innerHeight) {
                    top = rect.top - dropdownHeight - 4;
                }
                
                this.dropdownPosition = { top, left };
            }
        },
        
        openTemplateModal() {
            if (!this.requireProjectForDocumentAction('template')) return;
            this.showNewDropdown = false;
            this.mobileSidebarOpen = false;
            const hasLastUsed = !!this.lastUsedTemplate &&
                this.availableTemplates.some(t => t.name === this.lastUsedTemplate);
            this.selectedTemplate = hasLastUsed ? this.lastUsedTemplate : '';
            this.newTemplateNoteName = this.autoFillNoteTitle ? this._autoTitleTimestamp() : '';
            this.showTemplateModal = true;
            // Only steal focus when the modal is one-Enter-away from submission.
            if (hasLastUsed) {
                this.$nextTick(() => {
                    const el = document.getElementById('template-note-name-input');
                    if (el) {
                        el.focus();
                        el.select();
                    }
                });
            }
        },
        
        closeDropdown() {
            this.showNewDropdown = false;
            this.dropdownTargetFolder = null; // Reset folder context
        },
        
        /**
         * Parent folder for new note/folder/drawing from the + menu when no explicit path is passed.
         * Same rules as the create-name modal: '' = vault root; otherwise a folder path (e.g. folder1/sub).
         */
        inferredNewItemTargetFolder() {
            if (this.dropdownTargetFolder !== null && this.dropdownTargetFolder !== undefined) {
                return this.dropdownTargetFolder;
            }
            // An open document is the strongest context: it lets the global
            // + New action keep creating beside the chapter currently being
            // edited, even when the note was opened from the tree or search.
            if (this.currentNote) {
                return this._folderFromPath(this.currentNote);
            }
            return this.selectedHomepageFolder || '';
        },
        
        // =====================================================
        // UNIFIED CREATION FUNCTIONS (reusable from anywhere)
        // =====================================================
        
        // Switch to split view (if in preview-only mode) and focus editor for new notes
        focusEditorForNewNote() {
            // Only switch if in preview-only mode - don't disturb edit or split mode
            if (this.viewMode === 'preview') {
                this.viewMode = 'split';
                this.saveViewMode();
            }
            // Focus the editor after a short delay to ensure DOM is updated
            this.$nextTick(() => {
                const editor = document.getElementById('note-editor');
                if (editor) editor.focus();
            });
        },
        
        async createNote(folderPath = null, directPath = null) {
            if (!this.requireProjectForDocumentAction('note')) return false;
            if (directPath) {
                const notePath = directPath.endsWith('.md') ? directPath : `${directPath}.md`;
                const existingNote = this.notes.find(note => note.path === notePath);
                if (existingNote) {
                    this.toast(this.t('notes.already_exists', { name: notePath }), { type: 'warning' });
                    return;
                }
                await this._finalizeCreateNote(notePath);
                return;
            }
            const explicitTarget = folderPath !== null && folderPath !== undefined ? folderPath : undefined;
            this.openCreateNameModal('note', explicitTarget);
        },
        
        /**
         * @param {'note'|'folder'|'chapter'} kind
         * @param {string|undefined} explicitTargetFolder - if set, use as parent folder context ("" = root)
         */
        openCreateNameModal(kind, explicitTargetFolder = undefined) {
            if (!this.requireProjectForDocumentAction(kind)) return false;
            const targetFolder =
                explicitTargetFolder !== undefined ? explicitTargetFolder : this.inferredNewItemTargetFolder();
            this.closeDropdown();
            this.mobileSidebarOpen = false;
            this.createNameModalKind = kind;
            this.createNameModalTargetFolder = targetFolder;
            this.createNameModalInput =
                (kind === 'note' && this.autoFillNoteTitle) ? this._autoTitleTimestamp() : '';
            this.showCreateNameModal = true;
            this.$nextTick(() => {
                const el = document.getElementById('create-name-modal-input') || document.getElementById('legacy-create-name-modal-input');
                if (el) {
                    el.focus();
                    el.select();
                }
            });
            return true;
        },
        
        // Zettelkasten-style yyyymmddHHMMSS in local time.
        _autoTitleTimestamp() {
            const d = new Date();
            const pad = (n) => String(n).padStart(2, '0');
            return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}` +
                   `${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
        },
        
        closeCreateNameModal() {
            this.showCreateNameModal = false;
            this.createNameModalInput = '';
        },
        
        cancelCreateNameModal() {
            this.closeCreateNameModal();
        },
        
        createNameModalHelpText() {
            const tf = this.createNameModalTargetFolder;
            if (this.createNameModalKind === 'chapter') {
                return this.t('story.new_chapter_help', { folder: tf || this.projectRoot?.id || this.storyProjectId });
            }
            if (this.createNameModalKind === 'note') {
                return tf
                    ? this.t('notes.prompt_name_in_folder', { folder: tf })
                    : this.t('notes.prompt_name_with_path');
            }
            return tf
                ? this.t('folders.prompt_name_in_folder', { folder: tf })
                : this.t('folders.prompt_name_with_path');
        },
        
        createNameModalTitle() {
            if (this.createNameModalKind === 'chapter') return this.t('story.new_chapter');
            return this.createNameModalKind === 'note'
                ? this.t('sidebar.new_note')
                : this.t('sidebar.new_folder');
        },
        
        createNameModalLabel() {
            if (this.createNameModalKind === 'chapter') return this.t('story.chapter_title');
            return this.createNameModalKind === 'note'
                ? this.t('notes.prompt_name')
                : this.t('folders.prompt_name');
        },
        
        async submitCreateNameModal() {
            const rawName = (this.createNameModalInput || '').trim();
            if (!rawName) {
                this.closeCreateNameModal();
                return;
            }
            const targetFolder = this.createNameModalTargetFolder;
            const kind = this.createNameModalKind;
            
            if (kind === 'note' || kind === 'chapter') {
                const validation = targetFolder
                    ? FilenameValidator.validateFilename(rawName)
                    : FilenameValidator.validatePath(rawName);
                if (!validation.valid) {
                    this.toast(this.getValidationErrorMessage(validation, 'note'), { type: 'warning' });
                    return;
                }
                const validatedName = validation.sanitized;
                const fileName = validatedName.toLowerCase().endsWith('.md')
                    ? validatedName
                    : `${validatedName}.md`;
                const notePath = targetFolder
                    ? `${targetFolder}/${fileName}`
                    : fileName;
                const existingNote = this.notes.find(note => note.path === notePath);
                if (existingNote) {
                    this.toast(this.t('notes.already_exists', { name: notePath }), { type: 'warning' });
                    return;
                }
                const ok = kind === 'chapter'
                    ? await this._finalizeCreateChapter(notePath, validatedName.replace(/\.md$/i, ''))
                    : await this._finalizeCreateNote(notePath);
                if (ok) this.closeCreateNameModal();
                return;
            }
            
            const validation = targetFolder
                ? FilenameValidator.validateFilename(rawName)
                : FilenameValidator.validatePath(rawName);
            if (!validation.valid) {
                this.toast(this.getValidationErrorMessage(validation, 'folder'), { type: 'warning' });
                return;
            }
            const validatedName = validation.sanitized;
            const folderPath = targetFolder ? `${targetFolder}/${validatedName}` : validatedName;
            const existingFolder = this.allFolders.find(folder => folder === folderPath);
            if (existingFolder) {
                this.toast(this.t('folders.already_exists', { name: validatedName }), { type: 'warning' });
                return;
            }
            const ok = await this._finalizeCreateFolder(folderPath, targetFolder);
            if (ok) this.closeCreateNameModal();
        },
        
        async _finalizeCreateNote(notePath) {
            // Optimistic add — sidebar reflects the new note instantly. Server
            // confirms; on failure we resync silently.
            this._optimisticAddNote(notePath, { content: '' });
            const folderPart = notePath.includes('/') ? notePath.substring(0, notePath.lastIndexOf('/')) : '';
            if (folderPart) this.expandedFolders.add(folderPart);
            this._rebuildTreeAfterMutation();
            
            try {
                const response = await fetch(this.projectApiUrl(`/api/notes/${notePath}`), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ content: '' })
                });
                if (!response.ok) throw new Error('Server returned error');
                await this.loadNote(notePath);
                this.focusEditorForNewNote();
                return true;
            } catch (error) {
                ErrorHandler.handle('create note', error);
                await this.loadNotes({ silent: true });
                return false;
            }
        },

        async _finalizeCreateChapter(notePath, title) {
            try {
                const chapter = await this.storyRequest('chapters', {
                    method: 'POST',
                    body: JSON.stringify({
                        note_path: notePath,
                        title: title || notePath.split('/').pop().replace(/\.md$/i, ''),
                        status: 'planned',
                        content: ''
                    })
                });
                this.storyChapters = [...this.storyChapters, chapter]
                    .sort((a, b) => String(a.updated_at || '').localeCompare(String(b.updated_at || '')) || a.id.localeCompare(b.id));
                this.storyCurrentChapterId = chapter.id;
                this.storySemanticAnalysis = null;
                this.storySemanticError = '';
                this.storyError = '';
                await this.loadNotes({ silent: true });
                await this.loadNote(notePath);
                this.focusEditorForNewNote();
                this.toast(this.t('story.chapter_created'), { type: 'success' });
                return true;
            } catch (error) {
                this.storyError = error.message || this.storyLabel('error_bind_chapter');
                this.toast(this.storyError, { type: 'error' });
                await this.loadNotes({ silent: true });
                return false;
            }
        },
        
        async _finalizeCreateFolder(folderPath, targetFolder) {
            this._optimisticAddFolder(folderPath);
            if (targetFolder) this.expandedFolders.add(targetFolder);
            this.expandedFolders.add(folderPath);
            this._rebuildTreeAfterMutation();
            
            try {
                const response = await fetch(this.projectApiUrl('/api/folders'), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: folderPath })
                });
                if (!response.ok) throw new Error('Server returned error');
                this.goToHomepageFolder(folderPath);
                return true;
            } catch (error) {
                ErrorHandler.handle('create folder', error);
                await this.loadNotes({ silent: true });
                return false;
            }
        },
        
        async createFolder(parentPath = null) {
            if (!this.requireProjectForDocumentAction('folder')) return false;
            const explicitTarget = parentPath !== null && parentPath !== undefined ? parentPath : undefined;
            this.openCreateNameModal('folder', explicitTarget);
        },
        
        renameFolder(folderPath, currentName) {
            if (!this.requireProjectForDocumentAction()) return;
            this.renameFolderPath = folderPath;
            this.renameFolderOldName = currentName;
            this.renameFolderInput = currentName;
            this.showRenameFolderModal = true;
            this.mobileSidebarOpen = false;
            this.$nextTick(() => {
                const el = document.getElementById('rename-folder-modal-input');
                if (el) {
                    el.focus();
                    el.select();
                }
            });
        },
        
        closeRenameFolderModal() {
            this.showRenameFolderModal = false;
            this.renameFolderPath = '';
            this.renameFolderOldName = '';
            this.renameFolderInput = '';
        },
        
        cancelRenameFolderModal() {
            this.closeRenameFolderModal();
        },
        
        /**
         * Theme-styled confirm dialog (replaces window.confirm).
         * @param {{ message: string, title?: string, danger?: boolean, confirmLabel?: string, cancelLabel?: string }} options
         * @returns {Promise<boolean>}
         */
        confirmModalAsk(options = {}) {
            const { message, title, danger = true, confirmLabel, cancelLabel } = options;
            return new Promise((resolve) => {
                this.confirmModalTitle = title || this.t('common.confirm_title');
                this.confirmModalMessage = message || '';
                this.confirmModalDanger = danger;
                this.confirmModalConfirmLabel = confirmLabel
                    || (danger ? this.t('common.delete') : this.t('common.ok'));
                this.confirmModalCancelLabel = cancelLabel || this.t('common.cancel');
                this._confirmModalResolve = resolve;
                this.showConfirmModal = true;
                this.mobileSidebarOpen = false;
            });
        },
        
        confirmModalConfirm() {
            this._confirmModalFinish(true);
        },
        
        confirmModalCancel() {
            this._confirmModalFinish(false);
        },
        
        _confirmModalFinish(ok) {
            if (!this._confirmModalResolve) return;
            this.showConfirmModal = false;
            const fn = this._confirmModalResolve;
            this._confirmModalResolve = null;
            fn(!!ok);
        },
        
        async submitRenameFolderModal() {
            const folderPath = this.renameFolderPath;
            const currentName = this.renameFolderOldName;
            const newName = (this.renameFolderInput || '').trim();
            if (!newName || newName === currentName) {
                this.closeRenameFolderModal();
                return;
            }
            
            const validation = FilenameValidator.validateFilename(newName);
            if (!validation.valid) {
                this.toast(this.getValidationErrorMessage(validation, 'folder'), { type: 'warning' });
                return;
            }
            
            const validatedName = validation.sanitized;
            const pathParts = folderPath.split('/');
            pathParts[pathParts.length - 1] = validatedName;
            const newPath = pathParts.join('/');
            
            const ok = await this._finalizeRenameFolder(folderPath, newPath);
            if (ok) this.closeRenameFolderModal();
        },
        
        async _finalizeRenameFolder(folderPath, newPath) {
            const folderPrefix = folderPath + '/';
            const newFolderPrefix = newPath + '/';
            
            // Optimistic cascade: rewrite folder + every nested folder + every
            // note path. Sidebar reflects the rename instantly.
            this._optimisticRenameFolderTree(folderPath, newPath);
            this._rebuildTreeAfterMutation();
            
            if (this.expandedFolders.has(folderPath)) {
                this.expandedFolders.delete(folderPath);
                this.expandedFolders.add(newPath);
            }
            const newFavorites = this.favorites.map(f =>
                f.startsWith(folderPrefix) ? newFolderPrefix + f.substring(folderPrefix.length) : f
            );
            if (JSON.stringify(newFavorites) !== JSON.stringify(this.favorites)) {
                this.favorites = newFavorites;
                this.favoritesSet = new Set(newFavorites);
                this.saveFavorites();
            }
            if (this.currentNote && this.currentNote.startsWith(folderPrefix)) {
                this.currentNote = newFolderPrefix + this.currentNote.substring(folderPrefix.length);
            }
            
            try {
                const response = await fetch(this.projectApiUrl('/api/folders/rename'), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ oldPath: folderPath, newPath: newPath })
                });
                if (!response.ok) throw new Error('Server returned error');
                return true;
            } catch (error) {
                ErrorHandler.handle('rename folder', error);
                await this.loadNotes({ silent: true });
                return false;
            }
        },
        
        // Delete folder (cascade: every nested folder + note)
        async deleteFolder(folderPath, folderName) {
            if (!this.requireProjectForDocumentAction()) return;
            const ok = await this.confirmModalAsk({
                message: this.t('folders.confirm_delete', { name: folderName }),
            });
            if (!ok) return;
            
            const folderPrefix = folderPath + '/';
            
            this._optimisticRemoveFolderTree(folderPath);
            this._rebuildTreeAfterMutation();
            
            this.expandedFolders.delete(folderPath);
            const newFavorites = this.favorites.filter(f => !f.startsWith(folderPrefix));
            if (newFavorites.length !== this.favorites.length) {
                this.favorites = newFavorites;
                this.favoritesSet = new Set(newFavorites);
                this.saveFavorites();
            }
            if (this.currentNote && this.currentNote.startsWith(folderPrefix)) {
                this.currentNote = '';
                this.noteContent = '';
                document.title = this.appName;
            }
            
            try {
                const response = await fetch(this.projectApiUrl(`/api/folders/${encodeURIComponent(folderPath)}`), {
                    method: 'DELETE',
                    headers: { 'Content-Type': 'application/json' }
                });
                if (!response.ok) throw new Error('Server returned error');
                this.loadTagsDebounced();
            } catch (error) {
                ErrorHandler.handle('delete folder', error);
                await this.loadNotes({ silent: true });
            }
        },
        
        // Auto-save with debounce
        autoSave() {
            if (this.saveTimeout) {
                clearTimeout(this.saveTimeout);
            }
            
            this.lastSaved = false;
            
            // Push to undo history (but not during undo/redo operations)
            if (!this.isUndoRedo) {
                this.pushToHistory();
            }
            
            // Calculate stats in real-time if plugin enabled
            if (this.statsPluginEnabled) {
                this.calculateStats();
            }
            
            // Parse metadata in real-time
            this.parseMetadata();
            
            // Update outline (TOC) in real-time
            this.extractOutline(this.noteContent);

            const storyRuleModule = this.storyRuleModuleForPath(this.currentNote);
            if (storyRuleModule) {
                this.storyRuleSyncPending = true;
            }
            
            this.saveTimeout = setTimeout(() => {
                // Commit to undo history when autosave triggers (same debounce timing)
                if (this.hasPendingHistoryChanges) {
                    this.commitToHistory();
                }
                // Keep the author's draft safe on disk. Rule documents are
                // imported into structured Story state only on explicit save
                // or blur (see flushStoryRuleSync()).
                this.saveNote({ syncStoryRules: !storyRuleModule });
            }, this.autosaveDelayMs);
        },

        editorCompositionStart() {
            this.storyRuleCompositionActive = true;
        },

        editorCompositionEnd() {
            this.storyRuleCompositionActive = false;
            // Some browsers dispatch blur before compositionend. If focus has
            // already left the editor, finish the pending import now.
            if (document.activeElement?.id !== 'note-editor') {
                this.flushStoryRuleSync();
            }
        },

        async flushStoryRuleSync() {
            if (this.storyRuleCompositionActive) return;
            if (!this.currentNote || !this.storyRuleModuleForPath(this.currentNote)) return;
            if (!this.storyRuleSyncPending) return;
            if (this.storyRuleSyncPromise) return this.storyRuleSyncPromise;

            if (this.saveTimeout) {
                clearTimeout(this.saveTimeout);
                this.saveTimeout = null;
            }
            if (this.hasPendingHistoryChanges) {
                this.commitToHistory();
            }
            this.storyRuleSyncPromise = this.saveNote({ syncStoryRules: true });
            try {
                await this.storyRuleSyncPromise;
            } finally {
                this.storyRuleSyncPromise = null;
            }
        },
        
        // Mark that we have pending changes (called on each keystroke)
        pushToHistory() {
            this.hasPendingHistoryChanges = true;
        },
        
        // Immediately commit pending changes to history (call before undo/redo)
        flushHistory() {
            if (this.hasPendingHistoryChanges) {
                this.commitToHistory();
            }
        },
        
        // Actually commit to undo history (internal)
        commitToHistory() {
            const editor = document.getElementById('note-editor');
            const cursorPos = editor ? editor.selectionStart : 0;
            
            // Only push if content actually changed from last history entry
            if (this.undoHistory.length > 0 && 
                this.undoHistory[this.undoHistory.length - 1].content === this.noteContent) {
                this.hasPendingHistoryChanges = false;
                return;
            }
            
            this.undoHistory.push({ content: this.noteContent, cursorPos });
            
            // Limit history size
            if (this.undoHistory.length > this.maxHistorySize) {
                this.undoHistory.shift();
            }
            
            // Clear redo history when new change is made
            this.redoHistory = [];
            this.hasPendingHistoryChanges = false;
        },
        
        // Undo last change
        undo() {
            if (!this.currentNote) return;
            
            // Flush any pending history changes first (so we don't lose unsaved edits)
            this.flushHistory();
            
            if (this.undoHistory.length <= 1) return;
            
            const editor = document.getElementById('note-editor');
            
            // Pop current state to redo history
            const currentState = this.undoHistory.pop();
            this.redoHistory.push(currentState);
            
            // Get previous state
            const previousState = this.undoHistory[this.undoHistory.length - 1];
            
            // Apply previous state
            this.isUndoRedo = true;
            this.noteContent = previousState.content;
            
            // Recalculate stats with new content
            if (this.statsPluginEnabled) {
                this.calculateStats();
            }
            
            // Restore cursor position from the state we're going back to
            this.$nextTick(() => {
                this.saveNote();
                this.isUndoRedo = false;
                if (editor) {
                    setTimeout(() => {
                        const newPos = Math.min(previousState.cursorPos, this.noteContent.length);
                        editor.setSelectionRange(newPos, newPos);
                        editor.focus();
                    }, 0);
                }
            });
        },
        
        // Redo last undone change
        redo() {
            if (!this.currentNote) return;
            
            // Flush any pending history changes first
            this.flushHistory();
            
            if (this.redoHistory.length === 0) return;
            
            const editor = document.getElementById('note-editor');
            
            // Pop from redo history
            const nextState = this.redoHistory.pop();
            
            // Push to undo history
            this.undoHistory.push(nextState);
            
            // Apply next state
            this.isUndoRedo = true;
            this.noteContent = nextState.content;
            
            // Recalculate stats with new content
            if (this.statsPluginEnabled) {
                this.calculateStats();
            }
            
            // Restore cursor position from the state we're going forward to
            this.$nextTick(() => {
                this.saveNote();
                this.isUndoRedo = false;
                if (editor) {
                    setTimeout(() => {
                        const newPos = Math.min(nextState.cursorPos, this.noteContent.length);
                        editor.setSelectionRange(newPos, newPos);
                        editor.focus();
                    }, 0);
                }
            });
        },
        
        // Markdown formatting helpers
        // Trim trailing whitespace from double-click word selections.
        // No-op on browsers that already exclude it (Firefox, Safari).
        trimSelectionTrailingSpace(event) {
            const editor = event && event.target;
            if (!editor) return;
            const start = editor.selectionStart;
            let end = editor.selectionEnd;
            if (start >= end) return;
            const text = editor.value;
            while (end > start && /\s/.test(text.charAt(end - 1))) end--;
            if (end !== editor.selectionEnd) {
                editor.setSelectionRange(start, end);
            }
        },

        wrapSelection(before, after, placeholder) {
            const editor = document.getElementById('note-editor');
            if (!editor) return;
            
            const start = editor.selectionStart;
            const end = editor.selectionEnd;
            const selectedText = this.noteContent.substring(start, end);

            // Push edge whitespace OUTSIDE inline wrappers — "**house **" is
            // invalid per CommonMark. Block wrappers (with \n) keep it intact.
            const isInline = !before.includes('\n') && !after.includes('\n');
            let leading = '', trailing = '', core = selectedText;
            if (isInline && selectedText) {
                const m = selectedText.match(/^(\s*)([\s\S]*?)(\s*)$/);
                leading = m[1];
                core = m[2];
                trailing = m[3];
            }
            const textToWrap = core || placeholder;
            
            // Build the new text
            const newText = leading + before + textToWrap + after + trailing;
            
            // Update content
            this.noteContent = this.noteContent.substring(0, start) + newText + this.noteContent.substring(end);
            
            this.$nextTick(() => {
                const coreStart = start + leading.length + before.length;
                const coreEnd = coreStart + textToWrap.length;
                editor.setSelectionRange(coreStart, coreEnd);
                editor.focus();
            });
            
            // Trigger autosave
            this.autoSave();
        },
        
        insertLink() {
            const editor = document.getElementById('note-editor');
            if (!editor) return;
            
            const start = editor.selectionStart;
            const end = editor.selectionEnd;
            const selectedText = this.noteContent.substring(start, end);
            
            // If text is selected, use it as link text; otherwise use placeholder
            const linkText = selectedText || 'link text';
            const linkUrl = 'url';
            
            // Build the markdown link
            const newText = `[${linkText}](${linkUrl})`;
            
            // Update content
            this.noteContent = this.noteContent.substring(0, start) + newText + this.noteContent.substring(end);
            
            // Set cursor position to select the URL part for easy editing
            this.$nextTick(() => {
                const urlStart = start + linkText.length + 3; // After "[linkText]("
                const urlEnd = urlStart + linkUrl.length;
                editor.setSelectionRange(urlStart, urlEnd);
                editor.focus();
            });
            
            // Trigger autosave
            this.autoSave();
        },
        
        // Insert a markdown table placeholder
        insertTable() {
            const editor = document.getElementById('note-editor');
            if (!editor) return;
            
            const cursorPos = editor.selectionStart;
            
            // Basic 3x3 table placeholder
            const table = `| Header 1 | Header 2 | Header 3 |
|----------|----------|----------|
| Cell 1   | Cell 2   | Cell 3   |
| Cell 4   | Cell 5   | Cell 6   |
`;
            
            // Add newline before if not at start of line
            const textBefore = this.noteContent.substring(0, cursorPos);
            const needsNewlineBefore = textBefore.length > 0 && !textBefore.endsWith('\n');
            const prefix = needsNewlineBefore ? '\n\n' : '';
            
            // Insert the table
            this.noteContent = textBefore + prefix + table + this.noteContent.substring(cursorPos);
            
            // Position cursor at first header for easy editing
            this.$nextTick(() => {
                const newPos = cursorPos + prefix.length + 2; // After "| "
                editor.setSelectionRange(newPos, newPos + 8); // Select "Header 1"
                editor.focus();
            });
            
            // Trigger autosave
            this.autoSave();
        },
        
        // Format selected text or insert formatting at cursor
        formatText(type) {
            // Simple wrap cases - reuse wrapSelection()
            const wrapFormats = {
                'bold': ['**', '**', 'bold'],
                'italic': ['*', '*', 'italic'],
                'strikethrough': ['~~', '~~', 'strikethrough'],
                'code': ['`', '`', 'code']
            };
            
            if (wrapFormats[type]) {
                const [before, after, placeholder] = wrapFormats[type];
                this.wrapSelection(before, after, placeholder);
                return;
            }
            
            // Special cases that need custom handling
            switch (type) {
                case 'heading':
                    this.insertLinePrefix('## ', 'Heading');
                    break;
                case 'quote':
                    this.insertLinePrefix('> ', 'quote');
                    break;
                case 'bullet':
                    this.insertLinePrefix('- ', 'item');
                    break;
                case 'numbered':
                    this.insertLinePrefix('1. ', 'item');
                    break;
                case 'checkbox':
                    this.insertLinePrefix('- [ ] ', 'task');
                    break;
                case 'link':
                    this.insertLink();
                    break;
                case 'image':
                    this.wrapSelection('![', '](image-url)', 'alt text');
                    break;
                case 'codeblock':
                    this.wrapSelection('```\n', '\n```', 'code');
                    break;
                case 'table':
                    this.insertTable();
                    break;
            }
        },
        
        // Insert a line prefix (for headings, lists, quotes)
        insertLinePrefix(prefix, placeholder) {
            const editor = document.getElementById('note-editor');
            if (!editor) return;
            
            const start = editor.selectionStart;
            const end = editor.selectionEnd;
            const selectedText = this.noteContent.substring(start, end);
            const beforeText = this.noteContent.substring(0, start);
            const afterText = this.noteContent.substring(end);
            
            // Check if at start of line
            const atLineStart = beforeText.endsWith('\n') || beforeText === '';
            const newline = atLineStart ? '' : '\n';
            
            let replacement;
            if (selectedText) {
                // Prefix each line of selection
                replacement = newline + selectedText.split('\n').map((line, i) => {
                    // For numbered lists, increment the number
                    if (prefix === '1. ') return `${i + 1}. ${line}`;
                    return prefix + line;
                }).join('\n');
            } else {
                replacement = newline + prefix + placeholder;
            }
            
            this.noteContent = beforeText + replacement + afterText;
            
            this.$nextTick(() => {
                if (selectedText) {
                    editor.setSelectionRange(start + newline.length, start + replacement.length);
                } else {
                    const placeholderStart = start + newline.length + prefix.length;
                    editor.setSelectionRange(placeholderStart, placeholderStart + placeholder.length);
                }
                editor.focus();
            });
            
            this.autoSave();
        },
        
        // Save current note
        async saveNote({ syncStoryRules = true } = {}) {
            if (!this.currentNote || !this.requireProjectForDocumentAction()) return;
            
            this.isSaving = true;
            const savedStoryRuleModule = this.storyRuleModuleForPath(this.currentNote);
            
            try {
            const response = await fetch(this.projectApiUrl(`/api/notes/${this.currentNote}`), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        content: this.noteContent,
                        ...(savedStoryRuleModule ? { sync_story_rules: syncStoryRules } : {})
                    })
                });
                
                if (response.ok) {
                    let savedPayload = null;
                    try {
                        savedPayload = await response.json();
                    } catch (_) {
                        // Older/local API responses may not include JSON. The
                        // file save itself is still successful in that case.
                    }
                    this.lastSaved = true;
                    
                    // Update only the modified timestamp for the current note (no full reload needed)
                    const note = this.notes.find(n => n.path === this.currentNote);
                    if (note) {
                        note.modified = new Date().toISOString();
                        note.size = new Blob([this.noteContent]).size;
                        
                        // Parse tags from content
                        note.tags = this.parseTagsFromContent(this.noteContent);
                    }
                    
                    // Reload tags to update sidebar counts (debounced to prevent spam)
                    this.loadTagsDebounced();

                    // Rule documents are ordinary Markdown sources. Keep the
                    // visible story panel synchronized when the author edits
                    // one in the native editor instead of requiring a panel
                    // reopen or a full page reload.
                    if (savedStoryRuleModule) {
                        if (savedPayload?.story_sync?.status === 'synced') {
                            this.storyRuleSyncPending = false;
                            // The backend has reconciled the author document
                            // into Story state. Reload the structured lists and
                            // graph as well as the parsed Markdown view so the
                            // side panels never show a stale split-brain state.
                            await Promise.allSettled([
                                this.loadStoryState(),
                                this.loadStoryData()
                            ]);
                        } else if (savedPayload?.story_sync?.status === 'deferred') {
                            this.storyRuleSyncPending = true;
                        } else if (syncStoryRules) {
                            await this.loadStoryRules();
                        }
                    }

                    // A chapter is still the current Markdown document. The
                    // adapter records revision metadata after the note write;
                    // it never introduces a second editor or body store.
                    if (this.storyCurrentChapterId) {
                        await this.syncCurrentStoryChapter();
                    }
                    
                    // Rebuild folder tree if tag filters are active
                    if (this.selectedTags.length > 0) {
                        this.buildFolderTree();
                    }
                    
                    // Hide "saved" indicator
                    setTimeout(() => {
                        this.lastSaved = false;
                    }, CONFIG.SAVE_INDICATOR_DURATION);
                    return true;
                } else {
                    ErrorHandler.handle('save note', new Error('Server returned error'));
                    return false;
                }
            } catch (error) {
                ErrorHandler.handle('save note', error);
                return false;
            } finally {
                this.isSaving = false;
            }
        },
        
        // Rename current note
        async renameNote() {
            if (!this.currentNote || !this.requireProjectForDocumentAction()) return;
            
            const oldPath = this.currentNote;
            const newName = this.currentNoteName.trim();
            
            if (!newName) {
                this.toast(this.t('notes.empty_name'), { type: 'warning' });
                return;
            }
            
            // Validate the new name (single segment, no path separators)
            const validation = FilenameValidator.validateFilename(newName);
            if (!validation.valid) {
                this.toast(this.getValidationErrorMessage(validation, 'note'), { type: 'warning' });
                // Reset the name in the UI
                this.currentNoteName = oldPath.split('/').pop().replace('.md', '');
                return;
            }
            
            const validatedName = validation.sanitized;
            const folder = oldPath.split('/').slice(0, -1).join('/');
            const newPath = folder ? `${folder}/${validatedName}.md` : `${validatedName}.md`;
            
            if (oldPath === newPath) return;
            
            // Check if a note with the new name already exists
            const existingNote = this.notes.find(n => n.path.toLowerCase() === newPath.toLowerCase());
            if (existingNote) {
                this.toast(this.t('notes.already_exists', { name: validatedName }), { type: 'warning' });
                // Reset the name in the UI
                this.currentNoteName = oldPath.split('/').pop().replace('.md', '');
                return;
            }
            
            // Optimistic rename: rewrite local path now + favorites + current
            // note pointer + URL. POST new content, then DELETE old.
            this._optimisticRenameNote(oldPath, newPath);
            this._rebuildTreeAfterMutation();
            
            if (this.favoritesSet.has(oldPath)) {
                this.favorites = this.favorites.map(f => f === oldPath ? newPath : f);
                this.favoritesSet = new Set(this.favorites);
                this.saveFavorites();
            }
            this.currentNote = newPath;
            
            try {
                const response = await fetch(this.projectApiUrl(`/api/notes/${newPath}`), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ content: this.noteContent })
                });
                if (!response.ok) throw new Error('Server returned error');
                await fetch(this.projectApiUrl(`/api/notes/${oldPath}`), { method: 'DELETE' });
            } catch (error) {
                ErrorHandler.handle('rename note', error);
                await this.loadNotes({ silent: true });
            }
        },
        
        // Delete current note
        async deleteCurrentNote() {
            if (!this.currentNote) return;
            
            // Just call deleteNote with current note details
            await this.deleteNote(this.currentNote, this.currentNoteName);
        },
        
        // Delete any note from sidebar
        async deleteNote(notePath, noteName) {
            if (!this.requireProjectForDocumentAction()) return;
            const ok = await this.confirmModalAsk({
                message: this.t('notes.confirm_delete', { name: noteName }),
            });
            if (!ok) return;
            
            // Optimistic: remove locally + clear current note + drop favorite
            // before the network round-trip. Sidebar refreshes in <1ms on any
            // vault size. On error we resync silently from disk.
            this._optimisticRemoveNote(notePath);
            this._rebuildTreeAfterMutation();
            
            if (this.favoritesSet.has(notePath)) {
                this.favorites = this.favorites.filter(f => f !== notePath);
                this.favoritesSet = new Set(this.favorites);
                this.saveFavorites();
            }
            
            if (this.currentNote === notePath) {
                this.currentNote = '';
                this.noteContent = '';
                this.currentNoteName = '';
                this._lastRenderedContent = '';
                this._lastRenderedNote = '';
                this._cachedRenderedHTML = '';
                document.title = this.appName;
                window.history.replaceState({}, '', '/');
            }
            
            try {
                const response = await fetch(this.projectApiUrl(`/api/notes/${notePath}`), { method: 'DELETE' });
                if (!response.ok) throw new Error('Server returned error');
                this.loadTagsDebounced();
            } catch (error) {
                ErrorHandler.handle('delete note', error);
                await this.loadNotes({ silent: true });
            }
        },
        
        // Search notes
        // Whether the query is worth sending. A single character matches most of
        // a vault and can't use the search index, so it reads every note to
        // answer something nobody wants — the sidebar shows its hint instead.
        isSearchable() {
            return this.searchQuery.trim().length >= CONFIG.SEARCH_MIN_QUERY_LENGTH;
        },

        debouncedSearchNotes() {
            if (this.searchDebounceTimeout) {
                clearTimeout(this.searchDebounceTimeout);
            }

            const hasTextSearch = this.isSearchable();
            if (!hasTextSearch) {
                this.isSearching = false;
                this.searchNotes();
                return;
            }

            this.isSearching = true;
            this.searchResults = [];

            this.searchDebounceTimeout = setTimeout(() => {
                this.searchNotes();
            }, CONFIG.SEARCH_DEBOUNCE_DELAY);
        },

        // Search notes by text (calls unified filter logic)
        async searchNotes() {
            await this.applyFilters();
        },
        
        loadExternalScript(src, key) {
            const cache = window.__storyideScriptPromises || (window.__storyideScriptPromises = {});
            if (cache[key]) return cache[key];
            cache[key] = new Promise((resolve, reject) => {
                const existing = document.querySelector(`script[data-storyide-script="${key}"]`);
                if (existing) {
                    existing.addEventListener('load', () => resolve(true), { once: true });
                    existing.addEventListener('error', () => reject(new Error(`${key} failed to load`)), { once: true });
                    return;
                }
                const script = document.createElement('script');
                script.src = src;
                script.async = true;
                script.dataset.storyideScript = key;
                script.onload = () => resolve(true);
                script.onerror = () => reject(new Error(`${key} failed to load`));
                document.head.appendChild(script);
            });
            return cache[key];
        },

        ensureMathJax() {
            if (window.MathJax?.typesetPromise) return Promise.resolve(window.MathJax);
            window.MathJax = window.MathJax || {
                tex: {
                    inlineMath: [['\\(', '\\)'], ['$', '$']],
                    displayMath: [['\\[', '\\]'], ['$$', '$$']],
                    processEscapes: true,
                    processEnvironments: true
                },
                options: { skipHtmlTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'] }
            };
            return this.loadExternalScript('/static/vendor/mathjax/tex-mml-chtml.js', 'mathjax')
                .then(() => window.MathJax);
        },

        ensureVisNetwork() {
            if (window.vis?.Network) return Promise.resolve(window.vis);
            return this.loadExternalScript('/static/vendor/vis-network/vis-network.min.js', 'vis-network')
                .then(() => window.vis);
        },

        // Trigger MathJax typesetting after DOM update. The renderer is loaded
        // only for notes that actually contain math, so the editor's first
        // paint does not pay for TeX support.
        typesetMath() {
            if (!/\\\(|\\\[|\$\$|\$[^$\n]+\$/.test(this.noteContent || '')) return;
            this.ensureMathJax().then((mathJax) => {
                if (!mathJax?.typesetPromise) return;
                setTimeout(() => {
                    const previewContent = document.querySelector('.markdown-preview');
                    if (previewContent) {
                        mathJax.typesetPromise([previewContent]).catch((err) => {
                            console.error('MathJax typesetting failed:', err);
                        });
                    }
                }, 10);
            }).catch((error) => console.error('MathJax failed to load:', error));
        },
        
        /**
         * Mermaid's core is ~650 KB across two dozen chunks, so it is fetched on first
         * use rather than at page load: most notes contain no diagrams. Diagram types
         * then load on demand from ./chunks/ next to the module.
         */
        loadMermaid() {
            if (!window.mermaidReady) {
                window.mermaidReady = import('/static/vendor/mermaid/mermaid.esm.min.mjs')
                    .then((module) => (window.mermaid = module.default))
                    .catch((error) => {
                        console.error('Mermaid failed to load:', error);
                        window.mermaidReady = null; // let the next diagram retry
                        return null;
                    });
            }
            return window.mermaidReady;
        },
        
        // Render Mermaid diagrams
        async renderMermaid() {
            // Use requestAnimationFrame for better performance than setTimeout
            requestAnimationFrame(async () => {
                const previewContent = document.querySelector('.markdown-preview');
                if (!previewContent) return;
                
                // Find all code blocks with language 'mermaid'
                const mermaidBlocks = previewContent.querySelectorAll('pre code.language-mermaid');
                
                // Early return if no diagrams to render, before paying for the library
                if (mermaidBlocks.length === 0) return;
                
                if (!(await this.loadMermaid())) return;
                
                // Get the appropriate theme based on current app theme
                const themeType = this.getThemeType();
                const mermaidTheme = themeType === 'light' ? 'default' : 'dark';
                
                // Only reinitialize if theme changed (performance optimization)
                if (this.lastMermaidTheme !== mermaidTheme) {
                    window.mermaid.initialize({ 
                        startOnLoad: false,
                        theme: mermaidTheme,
                        securityLevel: 'strict', // Use strict for better security
                        fontFamily: 'inherit',
                        // v11 changed useMaxWidth defaults - restore responsive behavior
                        flowchart: { useMaxWidth: true },
                        sequence: { useMaxWidth: true },
                        gantt: { useMaxWidth: true },
                        journey: { useMaxWidth: true },
                        timeline: { useMaxWidth: true },
                        class: { useMaxWidth: true },
                        state: { useMaxWidth: true },
                        er: { useMaxWidth: true },
                        pie: { useMaxWidth: true },
                        quadrantChart: { useMaxWidth: true },
                        requirement: { useMaxWidth: true },
                        mindmap: { useMaxWidth: true },
                        gitGraph: { useMaxWidth: true }
                    });
                    this.lastMermaidTheme = mermaidTheme;
                }
                
                for (let i = 0; i < mermaidBlocks.length; i++) {
                    const block = mermaidBlocks[i];
                    const pre = block.parentElement;
                    
                    // Skip if already rendered (performance optimization)
                    if (pre.querySelector('.mermaid-rendered')) continue;
                    
                    try {
                        const code = block.textContent;
                        const id = `mermaid-diagram-${Date.now()}-${i}`;
                        
                        // Render the diagram
                        const { svg } = await window.mermaid.render(id, code);
                        
                        // Create a container for the rendered diagram
                        const container = document.createElement('div');
                        container.className = 'mermaid-rendered';
                        container.style.cssText = 'background-color: transparent; padding: 20px; text-align: center; overflow-x: auto;';
                        container.innerHTML = svg;
                        // Store original code for theme re-rendering
                        container.dataset.originalCode = code;
                        // Preserve scroll-sync anchor if the code block was tagged
                        // by _annotateSourceAnchors. Without this the rendered
                        // diagram becomes invisible to _getScrollAnchors and any
                        // fence landmarks that got replaced disappear.
                        const anchorLine = pre.getAttribute('data-source-line');
                        if (anchorLine) container.setAttribute('data-source-line', anchorLine);
                        
                        // Replace the code block with the rendered diagram
                        pre.parentElement.replaceChild(container, pre);
                    } catch (error) {
                        console.error('Mermaid rendering error:', error);
                        // Add error indicator to the code block
                        const errorMsg = document.createElement('div');
                        errorMsg.style.cssText = 'color: var(--error); padding: 10px; border-left: 3px solid var(--error); margin-top: 10px;';
                        errorMsg.textContent = `⚠️ Mermaid diagram error: ${error.message}`;
                        pre.parentElement.insertBefore(errorMsg, pre.nextSibling);
                    }
                }
            });
        },
        
        // Get current theme type (light or dark)
        // Returns: 'light' or 'dark'
        // Used by features that need to adapt to theme brightness (e.g., Mermaid diagrams, Chart.js)
        getThemeType() {
            // Handle system theme
            if (this.currentTheme === 'system') {
                const isDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
                return isDark ? 'dark' : 'light';
            }
            
            // Try to get theme type from loaded theme metadata
            const currentThemeData = this.availableThemes.find(t => t.id === this.currentTheme);
            if (currentThemeData && currentThemeData.type) {
                // Use metadata from theme file (light or dark)
                return currentThemeData.type; // Already 'light' or 'dark'
            }
            
            // Backward compatibility: fallback to hardcoded map if metadata not available
            const fallbackMap = {
                'light': 'light',
                'vs-blue': 'light'
            };
            
            return fallbackMap[this.currentTheme] || 'dark';
        },
        
        
        // Computed property for rendered markdown
        get renderedMarkdown() {
            if (!this.noteContent) return '<p style="color: var(--text-tertiary);">Nothing to preview yet...</p>';
            
            // Performance: Return cached HTML if content hasn't changed
            if (this.noteContent === this._lastRenderedContent &&
                this.currentNote === this._lastRenderedNote &&
                this._cachedRenderedHTML) {
                return this._cachedRenderedHTML;
            }
            
            // Strip YAML frontmatter from content before rendering
            let contentToRender = this.noteContent;
            if (contentToRender.trim().startsWith('---')) {
                const lines = contentToRender.split('\n');
                if (lines[0].trim() === '---') {
                    // Find closing ---
                    let endIdx = -1;
                    for (let i = 1; i < lines.length; i++) {
                        if (lines[i].trim() === '---') {
                            endIdx = i;
                            break;
                        }
                    }
                    if (endIdx !== -1) {
                        // Remove frontmatter (including the closing ---) and any empty lines after it
                        contentToRender = lines.slice(endIdx + 1).join('\n').trim();
                    }
                }
            }
            
            // Convert Obsidian-style wikilinks: [[note]] or [[note|display text]]
            // Must be done before marked.parse() to avoid conflicts with markdown syntax
            // BUT we need to protect code blocks first to avoid converting [[text]] inside code
            const self = this; // Reference for closure

            // Parses an Obsidian-style inline image size spec from an alt-like string.
            // Returns { alt, width, height } — width/height are null when not specified.
            //
            //   parseImageSizeSpec("caption")            -> {alt:"caption",  w:null, h:null}
            //   parseImageSizeSpec("caption|100")        -> {alt:"caption",  w:100,  h:null}
            //   parseImageSizeSpec("caption|100x200")    -> {alt:"caption",  w:100,  h:200}
            //   parseImageSizeSpec("100", {allowSolo})   -> {alt:"",         w:100,  h:null}   (wikilink only)
            //   parseImageSizeSpec("100x200",{allowSolo})-> {alt:"",         w:100,  h:200}    (wikilink only)
            //
            // A dimension of 0 is treated as "unset" (Obsidian convention: |0x200 = height only).
            // allowSolo=true accepts a bare `<digits>` string as a size; used for wikilinks
            // where `![[img|100]]` unambiguously means "size 100" (no alt to confuse). For
            // standard markdown `![100](x)` we default allowSolo=false so "100" stays as alt.
            const parseImageSizeSpec = (text, opts = {}) => {
                const allowSolo = opts.allowSolo === true;
                if (!text) return { alt: '', width: null, height: null };
                const trimmed = text.trim();
                if (allowSolo) {
                    const solo = trimmed.match(/^(\d+)(?:[xX](\d+))?$/);
                    if (solo) {
                        const w = parseInt(solo[1], 10);
                        const h = solo[2] !== undefined ? parseInt(solo[2], 10) : null;
                        return {
                            alt: '',
                            width: w > 0 ? w : null,
                            height: (h !== null && h > 0) ? h : null,
                        };
                    }
                }
                const idx = trimmed.lastIndexOf('|');
                if (idx === -1) return { alt: trimmed, width: null, height: null };
                const size = trimmed.slice(idx + 1).trim();
                const m = size.match(/^(\d+)(?:[xX](\d+))?$/);
                if (!m) return { alt: trimmed, width: null, height: null };
                const w = parseInt(m[1], 10);
                const h = m[2] !== undefined ? parseInt(m[2], 10) : null;
                return {
                    alt: trimmed.slice(0, idx).trim(),
                    width: w > 0 ? w : null,
                    height: (h !== null && h > 0) ? h : null,
                };
            };

            // Step 0: GFM/GLFM callouts. Runs BEFORE code-block extraction so
            // fences nested in a callout blockquote lose their `> ` prefix on
            // the closer — otherwise CommonMark won't see a valid fence closer
            // once restored inside <div class="callout-body"> and the block
            // runs unclosed. Fence-aware so `> [!TIP]` literal inside a
            // top-level code block is not misread as a callout.
            {
                const CALLOUT_RE = /^>\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/i;
                const CALLOUT_ICONS = { note: 'ℹ️', tip: '💡', important: '❗', warning: '⚠️', caution: '🛑' };
                const CALLOUT_TITLES = { note: 'Note', tip: 'Tip', important: 'Important', warning: 'Warning', caution: 'Caution' };
                // Fence opener at 0-3 spaces indent (CommonMark). Captured
                // group holds the fence chars so the closer must match char + length.
                const FENCE_OPEN_RE = /^\s{0,3}(`{3,}|~{3,})/;
                const escapeAttr = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

                const srcLines = contentToRender.split('\n');
                const outLines = [];
                let li = 0;
                let fenceChar = null; // '`' or '~' when inside a top-level fence
                let fenceLen = 0;
                while (li < srcLines.length) {
                    const line = srcLines[li];

                    // Inside a top-level fence: pass through opaquely.
                    if (fenceChar) {
                        outLines.push(line);
                        const closeRe = new RegExp('^\\s{0,3}' + (fenceChar === '`' ? '`' : '~') + '{' + fenceLen + ',}\\s*$');
                        if (closeRe.test(line)) { fenceChar = null; fenceLen = 0; }
                        li++;
                        continue;
                    }

                    const fenceOpen = line.match(FENCE_OPEN_RE);
                    if (fenceOpen) {
                        fenceChar = fenceOpen[1][0];
                        fenceLen = fenceOpen[1].length;
                        outLines.push(line);
                        li++;
                        continue;
                    }

                    const m = line.match(CALLOUT_RE);
                    if (!m) {
                        outLines.push(line);
                        li++;
                        continue;
                    }
                    const type = m[1].toLowerCase();
                    const title = escapeAttr((m[2] || '').trim() || CALLOUT_TITLES[type]);
                    const icon = CALLOUT_ICONS[type];
                    const bodyLines = [];
                    li++;
                    // Fence lines inside the callout also start with `>`, so
                    // they get absorbed and stripped, leaving a clean fence.
                    while (li < srcLines.length && srcLines[li].startsWith('>')) {
                        bodyLines.push(srcLines[li].replace(/^>\s?/, ''));
                        li++;
                    }
                    outLines.push(
                        '',
                        `<div class="callout callout-${type}">`,
                        `<div class="callout-title"><span class="callout-icon" aria-hidden="true">${icon}</span><span class="callout-title-text">${title}</span></div>`,
                        `<div class="callout-body">`,
                        '',
                        bodyLines.join('\n'),
                        '',
                        `</div>`,
                        `</div>`,
                        ''
                    );
                }
                contentToRender = outLines.join('\n');
            }

            // Step 1: Temporarily replace code blocks and inline code with placeholders
            const codeBlocks = [];
            // Protect fenced code blocks (```...```)
            contentToRender = contentToRender.replace(/```[\s\S]*?```/g, (match) => {
                codeBlocks.push(match);
                return `\x00CODEBLOCK${codeBlocks.length - 1}\x00`;
            });
            // Protect inline code (`...`)
            contentToRender = contentToRender.replace(/`[^`]+`/g, (match) => {
                codeBlocks.push(match);
                return `\x00CODEBLOCK${codeBlocks.length - 1}\x00`;
            });
            
            // Step 2: Convert media wikilinks FIRST: ![[file.png]] or ![[file.png|alt text]]
            // Must be before note wikilinks to prevent [[file.png]] from being matched first
            //
            // Also supports Obsidian-style inline sizing:
            //   ![[img.jpg|100]]            -> width 100
            //   ![[img.jpg|100x200]]        -> width 100, height 200
            //   ![[img.jpg|caption|100]]    -> alt "caption", width 100
            // The `allowSolo:true` mode treats a bare `|<digits>` group as a size
            // (Obsidian's wikilink convention). Standard markdown images require a
            // pipe inside the alt text and are handled by the DOM walker below.
            contentToRender = contentToRender.replace(
                /!\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g,
                (match, mediaName, altText) => {
                    const filename = mediaName.trim();
                    const rawAlt = altText ? altText.trim() : '';
                    const spec = parseImageSizeSpec(rawAlt, { allowSolo: true });
                    // If no explicit alt, fall back to the filename stem.
                    const alt = spec.alt || filename.replace(/\.[^/.]+$/, '');
                    // Emit width/height as BOTH HTML attributes (semantics, a11y)
                    // AND inline style. Tailwind's Preflight `img { height: auto }`
                    // wins over stylesheet rules that use attribute selectors, so
                    // inline style is the reliable way to pin the size.
                    const stylePieces = [];
                    if (spec.width) stylePieces.push(`width:${spec.width}px`);
                    if (spec.height) stylePieces.push(`height:${spec.height}px`);
                    const sizeAttrs = (spec.width ? ` width="${spec.width}"` : '') +
                                      (spec.height ? ` height="${spec.height}"` : '') +
                                      (stylePieces.length ? ` style="${stylePieces.join(';')}"` : '');
                    
                    // Resolve media path using O(1) lookup
                    const mediaPath = self.resolveMediaWikilink(filename);
                    
                    if (mediaPath) {
                        // URL-encode path segments for the API
                        const encodedPath = mediaPath.split('/').map(segment => {
                            try {
                                return encodeURIComponent(decodeURIComponent(segment));
                            } catch (e) {
                                return encodeURIComponent(segment);
                            }
                        }).join('/');
                        
                        const safeAlt = alt.replace(/"/g, '&quot;');
                        const mediaSrc = `/api/media/${encodedPath}`;
                        const mediaType = self.getMediaType(filename);
                        
                        // Return appropriate HTML based on media type.
                        // Size attributes only apply to images; non-image media
                        // ignores the size (still strips it from the caption).
                        switch (mediaType) {
                            case 'audio':
                                return `<div class="media-embed media-audio"><audio controls preload="none" src="${mediaSrc}" title="${safeAlt}"></audio><span class="media-caption">${safeAlt}</span></div>`;
                            case 'video':
                                return `<div class="media-embed media-video"><video controls preload="none" poster="" src="${mediaSrc}" title="${safeAlt}"></video></div>`;
                            case 'document':
                                // DOMPurify strips <iframe>, so emit a sentinel <span>
                                // that survives sanitization; the DOM walker below
                                // upgrades it to a media-pdf wrapper + iframe. Issue #239.
                                return `<span class="md-pdf-embed" data-src="${mediaSrc}" data-alt="${safeAlt}"></span>`;
                            default: // image
                                return `<img src="${mediaSrc}" alt="${safeAlt}" title="${safeAlt}"${sizeAttrs}>`;
                        }
                    }
                    
                    // Media not found - return broken indicator
                    const safeFilename = filename.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
                    const mediaType = self.getMediaType(filename);
                    const icon = mediaType === 'audio' ? '🎵' : mediaType === 'video' ? '🎬' : mediaType === 'document' ? '📄' : '🖼️';
                    return `<span class="wikilink-broken" title="Media not found">${icon} ${safeFilename}</span>`;
                }
            );
            
            // Step 2b: Convert note wikilinks: [[note]] or [[note|display text]]
            contentToRender = contentToRender.replace(
                /\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g,
                (match, target, displayText) => {
                    const linkTarget = target.trim();
                    const linkText = displayText ? displayText.trim() : linkTarget;
                    
                    // Fast O(1) lookup using pre-built lookup maps
                    // Handle section anchors: extract base note path
                    const hashIndex = linkTarget.indexOf('#');
                    const basePath = hashIndex !== -1 ? linkTarget.substring(0, hashIndex) : linkTarget;
                    const anchor = hashIndex !== -1 ? linkTarget.substring(hashIndex) : '';
                    const resolvedPath = basePath === '' ? null : self.resolveWikiLink(basePath);
                    const noteExists = basePath === '' || resolvedPath !== null;
                    
                    // A wikilink names a note, not a location relative to the note it is
                    // written in, so the href has to be absolute. Left as written when it
                    // resolves to nothing: that raw target is what the create-from-link
                    // prompt offers as the path of the new note.
                    const hrefTarget = resolvedPath !== null ? '/' + resolvedPath + anchor : linkTarget;
                    
                    // Escape special chars: href needs quote escaping, text needs HTML escaping
                    const safeHref = hrefTarget.replace(/"/g, '%22');
                    const safeText = linkText.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
                    
                    // Return link with data attribute for styling broken links
                    const brokenClass = noteExists ? '' : ' class="wikilink-broken"';
                    return `<a href="${safeHref}"${brokenClass} data-wikilink="true">${safeText}</a>`;
                }
            );
            
            // (Callouts handled in Step 0, before code-block extraction.)

            contentToRender = contentToRender.replace(
                /^(\s*[-*+]\s+\[[xX ]\]\s+)(\d+)\.(\s)/gm,
                '$1$2\\.$3'
            );
            contentToRender = contentToRender.replace(
                /^(\s*[-*+]\s+\[[xX ]\]\s+)([#>*+\-])(\s)/gm,
                '$1\\$2$3'
            );

            // Step 3: Restore code blocks
            contentToRender = contentToRender.replace(/\x00CODEBLOCK(\d+)\x00/g, (match, index) => {
                return codeBlocks[parseInt(index)];
            });
            
            // Protect LaTeX \(...\) and \[...\] delimiters from marked.js escaping
            marked.use({
                extensions: [{
                    name: 'protectLatexMath',
                    level: 'inline',
                    start(src) { return src.match(/\\[\(\[]/)?.index; },
                    tokenizer(src) {
                        // Match \(...\) or \[...\]
                        const match = src.match(/^(\\[\(\[])([\s\S]*?)(\\[\)\]])/);
                        if (match) {
                            return {
                                type: 'html',
                                raw: match[0],
                                text: match[0]
                            };
                        }
                    }
                }]
            });

            // Configure marked with syntax highlighting
            marked.setOptions({
                breaks: true,
                gfm: true,
                highlight: function(code, lang) {
                    if (lang && hljs.getLanguage(lang)) {
                        try {
                            return hljs.highlight(code, { language: lang }).value;
                        } catch (err) {
                            console.error('Highlight error:', err);
                        }
                    }
                    return hljs.highlightAuto(code).value;
                }
            });
            
            // Parse markdown
            let html = marked.parse(contentToRender);
            
            // Sanitize HTML to prevent XSS attacks
            // DOMPurify defaults allow most HTML/SVG tags but strip scripts, iframes, and event handlers
            // MathJax and Mermaid run AFTER this, so their elements don't need whitelisting
            html = DOMPurify.sanitize(html);
            
            // Post-process: Add target="_blank" to external links and title attributes to images
            // Parse as DOM to safely manipulate
            const tempDiv = document.createElement('div');
            tempDiv.innerHTML = html;
            
            // Find all links
            const links = tempDiv.querySelectorAll('a');
            links.forEach(link => {
                const href = link.getAttribute('href');
                if (href && typeof href === 'string') {
                    // Check if it's an external link
                    const isExternal = href.indexOf('http://') === 0 || 
                                      href.indexOf('https://') === 0 || 
                                      href.indexOf('//') === 0;
                    
                    if (isExternal) {
                        link.setAttribute('target', '_blank');
                        link.setAttribute('rel', 'noopener noreferrer');
                    }
                }
            });
            
            // Find all images and transform paths for display
            // Also convert non-image media (audio, video, PDF) to appropriate elements
            const images = tempDiv.querySelectorAll('img');
            images.forEach(img => {
                // Extract Obsidian-style size spec from standard-markdown alt.
                // Wikilink images already had their size applied above and their
                // alt cleaned, so calling this again is a no-op for them.
                // See wikilink handler comment above about why we set inline style
                // in addition to the width/height attributes.
                const rawAlt = img.getAttribute('alt') || '';
                const spec = parseImageSizeSpec(rawAlt);
                if (spec.width && !img.hasAttribute('width')) {
                    img.setAttribute('width', String(spec.width));
                    img.style.width = spec.width + 'px';
                }
                if (spec.height && !img.hasAttribute('height')) {
                    img.setAttribute('height', String(spec.height));
                    img.style.height = spec.height + 'px';
                }
                if (spec.alt !== rawAlt) {
                    img.setAttribute('alt', spec.alt);
                }

                let src = img.getAttribute('src');
                if (src) {
                    const isExternal = src.startsWith('http://') || src.startsWith('https://') || src.startsWith('//');
                    const isLocal = !isExternal && !src.startsWith('data:');
                    
                    // Transform relative paths to /api/media/ for serving
                    if (isLocal && !src.startsWith('/api/media/')) {
                        const vaultRelative = self.currentNote
                            ? self.resolveMarkdownMediaPathForNote(self.currentNote, src)
                            : src.split('#')[0].split('?')[0];
                        const encodedPath = self.encodeVaultRelativePathForMediaApi(vaultRelative);
                        src = `/api/media/${encodedPath}`;
                        img.setAttribute('src', src);
                    }
                    
                    // Check if this is non-image media and convert to appropriate element
                    const mediaType = self.getMediaType(src);
                    const altText = img.getAttribute('alt') || src.split('/').pop().replace(/\.[^/.]+$/, '');
                    const safeAlt = altText.replace(/"/g, '&quot;');
                    
                    // Only convert LOCAL media to embedded elements (security)
                    // External non-image media gets styled links instead
                    if (isLocal || src.startsWith('/api/media/')) {
                        if (mediaType === 'audio') {
                            const wrapper = document.createElement('div');
                            wrapper.className = 'media-embed media-audio';
                            wrapper.innerHTML = `<audio controls preload="none" src="${src}" title="${safeAlt}"></audio><span class="media-caption">${safeAlt}</span>`;
                            img.replaceWith(wrapper);
                            return;
                        } else if (mediaType === 'video') {
                            const wrapper = document.createElement('div');
                            wrapper.className = 'media-embed media-video';
                            wrapper.innerHTML = `<video controls preload="none" poster="" src="${src}" title="${safeAlt}"></video>`;
                            img.replaceWith(wrapper);
                            return;
                        } else if (mediaType === 'document') {
                            // Local PDFs: show iframe preview
                            const wrapper = document.createElement('div');
                            wrapper.className = 'media-embed media-pdf';
                            wrapper.innerHTML = `<iframe src="${src}" title="${safeAlt}"></iframe>`;
                            img.replaceWith(wrapper);
                            return;
                        }
                    } else if (isExternal && mediaType === 'document') {
                        // External PDFs: styled link (opens in new tab)
                        const link = document.createElement('a');
                        link.href = src;
                        link.target = '_blank';
                        link.rel = 'noopener noreferrer';
                        link.className = 'pdf-link';
                        link.title = `Open ${safeAlt}`;
                        link.innerHTML = `<span class="pdf-link-content">📄 ${safeAlt}</span><span class="pdf-link-note">Opens in new tab</span>`;
                        img.replaceWith(link);
                        return;
                    }
                    // External audio/video: leave as broken image for security
                }
                
                // For regular images, set title attribute
                const altText = img.getAttribute('alt');
                if (altText) {
                    img.setAttribute('title', altText);
                }
            });

            // Upgrade PDF sentinels emitted by the wiki-embed pre-processor.
            // Must run AFTER DOMPurify because iframes are stripped by the sanitizer.
            tempDiv.querySelectorAll('span.md-pdf-embed').forEach(span => {
                const src = span.dataset.src || '';
                const alt = span.dataset.alt || '';
                if (!src) return;
                const safeAlt = alt.replace(/"/g, '&quot;');
                const wrapper = document.createElement('div');
                wrapper.className = 'media-embed media-pdf';
                wrapper.innerHTML = `<iframe src="${src}" title="${safeAlt}"></iframe>`;
                span.replaceWith(wrapper);
            });

            // marked renders these disabled, and a disabled input fires no click event.
            // The index is how a click finds its line, so only trust it when both sides
            // counted the same items; otherwise leave the boxes read-only.
            const taskBoxes = tempDiv.querySelectorAll('input[type="checkbox"]');
            if (taskBoxes.length && taskBoxes.length === this._scanTaskLines(this.noteContent).length) {
                taskBoxes.forEach((box, i) => {
                    box.removeAttribute('disabled');
                    box.setAttribute('data-task-index', String(i));
                });
            }

            // Landmark scroll-sync anchors. Stamps `data-source-line` on the DOM
            // elements corresponding to block-level constructs whose source line
            // can be determined from the raw editor content (headings, images,
            // tables, code fences, hr, block math). Used by setupScrollSync() to
            // interpolate the editor<->preview mapping accurately across images
            // and other tall blocks. Runs after all other DOM rewrites so the
            // final element identity is what gets tagged.
            //
            // Reading the reactive setting here is deliberate: it makes this getter
            // depend on it, so toggling the preference re-renders and (un)stamps the
            // anchors without any explicit refresh.
            if (this.smartScrollSync) {
                try {
                    const landmarks = this._scanSourceLandmarks(this.noteContent);
                    this._annotateSourceAnchors(tempDiv, landmarks);
                } catch (e) {
                    // Any anchor-building failure must not break rendering. Anchors
                    // are an enhancement, not required for content display.
                    console.warn('scroll-anchor annotation failed:', e);
                }
            }

            html = tempDiv.innerHTML;
            
            // Debounced MathJax rendering (avoid re-running on every keystroke)
            if (this._mathDebounceTimeout) clearTimeout(this._mathDebounceTimeout);
            this._mathDebounceTimeout = setTimeout(() => this.typesetMath(), 300);
            
            // Debounced Mermaid rendering
            if (this._mermaidDebounceTimeout) clearTimeout(this._mermaidDebounceTimeout);
            this._mermaidDebounceTimeout = setTimeout(() => this.renderMermaid(), 300);
            
            // Apply syntax highlighting and add copy buttons to code blocks
            setTimeout(() => {
                // Use cached reference if available, otherwise query
                const previewEl = this._domCache.previewContent || document.querySelector('.markdown-preview');
                if (previewEl) {
                    // Exclude code blocks that are rendered by other tools (e.g., Mermaid diagrams)
                    // Note: MathJax uses $$...$$ delimiters (not code blocks) so no exclusion needed
                    previewEl.querySelectorAll('pre code:not(.language-mermaid)').forEach((block) => {
                        // Apply syntax highlighting
                        if (!block.classList.contains('hljs')) {
                            hljs.highlightElement(block);
                        }
                        
                        // Add copy button if not already present
                        const pre = block.parentElement;
                        if (pre && !pre.querySelector('.copy-code-button')) {
                            this.addCopyButtonToCodeBlock(pre);
                        }
                    });
                    
                    // Enable video metadata loading (for first frame preview)
                    // Track by source URL to prevent duplicate requests on re-renders
                    if (!this._initializedVideoSources) this._initializedVideoSources = new Set();
                    previewEl.querySelectorAll('video[preload="none"]').forEach((video) => {
                        const src = video.getAttribute('src');
                        if (src && !this._initializedVideoSources.has(src)) {
                            this._initializedVideoSources.add(src);
                            video.preload = 'metadata';
                        }
                    });
                }
            }, 0);
            
            // Cache the result for performance
            this._lastRenderedContent = this.noteContent;
            this._lastRenderedNote = this.currentNote;
            this._cachedRenderedHTML = html;
            
            return html;
        },
        
        // Refresh DOM element cache
        refreshDOMCache() {
            this._domCache.editor = document.querySelector('.editor-textarea');
            this._domCache.previewContent = document.querySelector('.markdown-preview');
            this._domCache.previewContainer = this._domCache.previewContent ? this._domCache.previewContent.parentElement : null;
        },
        
        // Add copy button to code block
        addCopyButtonToCodeBlock(preElement) {
            // Extract language from code element class (e.g., "language-toml" -> "TOML")
            const codeElement = preElement.querySelector('code');
            let language = '';
            if (codeElement && codeElement.className) {
                const match = codeElement.className.match(/language-(\w+)/);
                if (match) {
                    const langMap = {
                        'js': 'JavaScript', 'ts': 'TypeScript', 'py': 'Python',
                        'rb': 'Ruby', 'cs': 'C#', 'cpp': 'C++', 'sh': 'Shell',
                        'bash': 'Bash', 'zsh': 'Zsh', 'yml': 'YAML', 'md': 'Markdown'
                    };
                    const rawLang = match[1].toLowerCase();
                    language = langMap[rawLang] || match[1].toUpperCase();
                }
            }
            
            // Create copy button with language label
            const button = document.createElement('button');
            button.className = 'copy-code-button';
            const displayText = language || this.t('common.copy_to_clipboard').split(' ')[0]; // Use first word as fallback
            button.innerHTML = `<span>${displayText}</span>`;
            button.dataset.originalText = displayText; // Store for restore after copy
            button.title = this.t('common.copy_to_clipboard');
            
            // Style the button
            button.style.position = 'absolute';
            button.style.top = '8px';
            button.style.right = '8px';
            button.style.padding = '4px 10px';
            button.style.backgroundColor = 'rgba(0, 0, 0, 0.6)';
            button.style.border = 'none';
            button.style.borderRadius = '4px';
            button.style.cursor = 'pointer';
            button.style.opacity = '0';
            button.style.transition = 'opacity 0.2s, background-color 0.2s';
            button.style.color = 'white';
            button.style.display = 'flex';
            button.style.alignItems = 'center';
            button.style.justifyContent = 'center';
            button.style.zIndex = '10';
            button.style.fontSize = '11px';
            button.style.fontWeight = '600';
            button.style.fontFamily = 'ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace';
            button.style.textTransform = 'uppercase';
            button.style.letterSpacing = '0.5px';
            
            // Style the pre element to be relative
            preElement.style.position = 'relative';
            
            // Show button on hover
            preElement.addEventListener('mouseenter', () => {
                button.style.opacity = '1';
            });
            
            preElement.addEventListener('mouseleave', () => {
                button.style.opacity = '0';
            });
            
            // Copy to clipboard on click
            button.addEventListener('click', async (e) => {
                e.preventDefault();
                e.stopPropagation();
                
                const codeElement = preElement.querySelector('code');
                if (!codeElement) return;
                
                const code = codeElement.textContent;
                
                const originalText = button.dataset.originalText;
                const copiedText = this.t('common.copied');
                const copyTitle = this.t('common.copy_to_clipboard');
                
                try {
                    await navigator.clipboard.writeText(code);
                    
                    // Visual feedback - show localized "Copied!"
                    button.innerHTML = `<span>${copiedText}</span>`;
                    button.style.backgroundColor = 'rgba(34, 197, 94, 0.8)';
                    button.title = copiedText;
                    
                    // Reset after 2 seconds
                    setTimeout(() => {
                        button.innerHTML = `<span>${originalText}</span>`;
                        button.style.backgroundColor = 'rgba(0, 0, 0, 0.6)';
                        button.title = copyTitle;
                    }, 2000);
                } catch (err) {
                    console.error('Failed to copy code:', err);
                    
                    // Fallback for older browsers
                    const textArea = document.createElement('textarea');
                    textArea.value = code;
                    textArea.style.position = 'fixed';
                    textArea.style.left = '-999999px';
                    document.body.appendChild(textArea);
                    textArea.select();
                    
                    try {
                        document.execCommand('copy');
                        button.innerHTML = `<span>${copiedText}</span>`;
                        button.style.backgroundColor = 'rgba(34, 197, 94, 0.8)';
                        setTimeout(() => {
                            button.innerHTML = `<span>${originalText}</span>`;
                            button.style.backgroundColor = 'rgba(0, 0, 0, 0.6)';
                        }, 2000);
                    } catch (fallbackErr) {
                        console.error('Fallback copy failed:', fallbackErr);
                    }
                    
                    document.body.removeChild(textArea);
                }
            });
            
            // Add button to pre element
            preElement.appendChild(button);
        },
        
        /**
         * Source line of every task item, in document order. Frontmatter and fenced
         * code are skipped since neither renders a checkbox. Callers pair these with the
         * rendered boxes only when the counts match, which is safe as long as this can
         * over-count but never under-count: a miss here could cancel out a spare and
         * pass that check with everything shifted by one.
         */
        _scanTaskLines(source) {
            if (typeof source !== 'string' || !source) return [];
            const lines = source.split('\n');
            const taskLines = [];
            let startIdx = 0;

            if (lines[0] && lines[0].trim() === '---') {
                for (let i = 1; i < lines.length; i++) {
                    if (lines[i].trim() === '---') {
                        startIdx = i + 1;
                        break;
                    }
                }
            }

            // Indented fences count here: one nested in a list item still hides tasks.
            const FENCE = /^\s*(`{3,}|~{3,})/;
            let openFence = null;

            for (let i = startIdx; i < lines.length; i++) {
                const fence = lines[i].match(FENCE);
                if (openFence) {
                    if (fence && fence[1][0] === openFence[0] && fence[1].length >= openFence.length) {
                        openFence = null;
                    }
                    continue;
                }
                if (fence) {
                    openFence = fence[1];
                    continue;
                }
                if (TASK_ITEM_RE.test(lines[i])) taskLines.push(i);
            }

            return taskLines;
        },

        /**
         * Scan raw editor source for block-level landmarks whose source position can be
         * determined without marked.js (which sees a pre-processed string with mangled
         * line counts). Lines are 0-indexed to match the scroll handler. Landmarks: fence
         * openers, headings, standalone images, table first row, hrules, block math.
         * Frontmatter and fence contents are skipped.
         */
        _scanSourceLandmarks(source) {
            if (typeof source !== 'string' || !source) return [];
            const lines = source.split('\n');
            const landmarks = [];
            let startIdx = 0;

            // Skip YAML frontmatter (mirrors the stripping logic in renderedMarkdown)
            if (lines[0] && lines[0].trim() === '---') {
                for (let i = 1; i < lines.length; i++) {
                    if (lines[i].trim() === '---') {
                        startIdx = i + 1;
                        break;
                    }
                }
            }

            let inFence = false;
            let fenceChar = null;
            let fenceLen = 0;
            let inTable = false;
            let inBlockMath = false;

            // All landmark regexes match ONLY at column 0. CommonMark technically
            // allows 0-3 spaces of leading indent for these block starts, but the
            // moment we accept any indent we start capturing list-nested landmarks
            // (e.g. a fence inside a `- item` continuation), which do NOT render
            // as top-level DOM children. That would produce wrong-anchor bugs
            // that are worse than missed anchors. Requiring column 0 keeps the
            // scanner's landmark stream in strict correspondence with top-level
            // DOM children, at the cost of missing rare indented top-level
            // blocks. The safety-net count check in _annotateSourceAnchors
            // catches any residual mismatch.
            const FENCE_OPEN = /^(`{3,}|~{3,})/;
            const HEADING = /^(#{1,6})\s/;
            // Horizontal rule: 3+ dashes/asterisks/underscores optionally separated by spaces.
            // Note: setext heading underlines (`text\n---`) match this pattern too, so
            // we only accept it as a true HR when the previous line is blank — which is
            // CommonMark's disambiguator between a setext underline and a thematic break.
            const HR = /^([-*_])(\s*\1){2,}\s*$/;
            // Setext heading underline: a run of `=` (h1) or `-` (h2) and nothing else.
            const SETEXT_UNDERLINE = /^(=+|-+)\s*$/;
            const IMG_MD = /^!\[[^\]]*\]\([^)]*\)\s*$/;
            const IMG_WIKI = /^!\[\[[^\]]+\]\]\s*$/;
            const TABLE_ROW = /^\|.+\|\s*$/;
            const BLOCK_MATH_OPEN = /^\\\[\s*$/;
            const BLOCK_MATH_CLOSE = /^\\\]\s*$/;

            for (let i = startIdx; i < lines.length; i++) {
                const line = lines[i];
                const lineNum = i; // 0-indexed to match editor.scrollTop / lineHeight

                // Inside a fence: pass through until close.
                if (inFence) {
                    const closeRe = new RegExp(
                        '^\\s{0,3}' + (fenceChar === '`' ? '`' : '~') + '{' + fenceLen + ',}\\s*$'
                    );
                    if (closeRe.test(line)) {
                        inFence = false;
                        fenceChar = null;
                        fenceLen = 0;
                    }
                    inTable = false;
                    continue;
                }

                // Inside a block-math region: pass through until close.
                if (inBlockMath) {
                    if (BLOCK_MATH_CLOSE.test(line)) inBlockMath = false;
                    inTable = false;
                    continue;
                }

                const fenceOpen = line.match(FENCE_OPEN);
                if (fenceOpen) {
                    inFence = true;
                    fenceChar = fenceOpen[1][0];
                    fenceLen = fenceOpen[1].length;
                    landmarks.push({ line: lineNum, kind: 'pre' });
                    inTable = false;
                    continue;
                }

                if (BLOCK_MATH_OPEN.test(line)) {
                    inBlockMath = true;
                    landmarks.push({ line: lineNum, kind: 'math' });
                    inTable = false;
                    continue;
                }

                const headingMatch = line.match(HEADING);
                if (headingMatch) {
                    // Per-level kind ('h1'..'h6') so that a stray setext-produced
                    // <h2> in the DOM can never pop an ATX '# heading' landmark
                    // meant for an <h1>. Levels align 1:1 with tag names.
                    landmarks.push({ line: lineNum, kind: 'h' + headingMatch[1].length });
                    inTable = false;
                    continue;
                }

                // Setext heading (`text` followed by `===` or `---`). The rendered
                // heading corresponds to the TEXT line, so that is what the anchor
                // must point at. Checked before HR because `---` is ambiguous and
                // CommonMark resolves it as a setext underline whenever it follows a
                // paragraph. Skipping it entirely leaves the DOM with a heading the
                // scanner never counted, which fails the per-kind count check and
                // discards every anchor of that heading level in the note.
                if (!inTable && i > startIdx && SETEXT_UNDERLINE.test(line)) {
                    const prev = lines[i - 1];
                    const prevIsParagraph = prev.trim() !== ''
                        && !HEADING.test(prev)
                        && !FENCE_OPEN.test(prev)
                        && !TABLE_ROW.test(prev)
                        && !IMG_MD.test(prev)
                        && !IMG_WIKI.test(prev)
                        && !BLOCK_MATH_CLOSE.test(prev)
                        && !SETEXT_UNDERLINE.test(prev);
                    if (prevIsParagraph) {
                        landmarks.push({ line: i - 1, kind: line[0] === '=' ? 'h1' : 'h2' });
                        continue;
                    }
                }

                if (HR.test(line)) {
                    // Only a true horizontal rule if preceded by a blank line (or
                    // start-of-scan). Otherwise it's a setext heading underline
                    // and the DOM will produce an <h1>/<h2>, not an <hr>.
                    const prevBlank = i === startIdx || lines[i - 1].trim() === '';
                    if (prevBlank) {
                        landmarks.push({ line: lineNum, kind: 'hr' });
                    }
                    inTable = false;
                    continue;
                }

                if (IMG_MD.test(line) || IMG_WIKI.test(line)) {
                    landmarks.push({ line: lineNum, kind: 'img' });
                    inTable = false;
                    continue;
                }

                if (TABLE_ROW.test(line)) {
                    // Only anchor the first row of a table run
                    if (!inTable) {
                        landmarks.push({ line: lineNum, kind: 'table' });
                        inTable = true;
                    }
                    continue;
                }

                // Anything else breaks a table run
                if (line.trim() === '' || !TABLE_ROW.test(line)) {
                    inTable = false;
                }
            }

            return landmarks;
        },

        /**
         * Attach `data-source-line` to top-level preview blocks whose tag matches the next
         * landmark of the same kind. Per-kind FIFO queues keep a mismatch in one kind from
         * derailing another kind's alignment.
         */
        _annotateSourceAnchors(root, landmarks) {
            if (!root || !landmarks || landmarks.length === 0) return;

            const queues = {
                h1: [], h2: [], h3: [], h4: [], h5: [], h6: [],
                pre: [], img: [], table: [], hr: [], math: [],
            };
            for (const lm of landmarks) {
                if (queues[lm.kind]) queues[lm.kind].push(lm);
            }

            // Categorize every top-level DOM child once. Using childNodes.length
            // (not children.length) for the <p><img></p> check so that a mixed
            // paragraph like <p>text <img></p> — which has children.length===1
            // but a text node before the img — does NOT get counted as an img
            // landmark. That would inflate the img DOM count and either misalign
            // real image anchors or trigger the safety-net drop below.
            // A single-media <p> covers all the shapes marked/our pipeline can
            // emit for `![](...)` and `![[...]]`:
            //   - <p><img></p>                       plain image
            //   - <p><video></p> / <p><audio></p>    local A/V (post-transform)
            //   - <p><div.media-embed></p>           local PDF / external PDF link
            //   - <p><a.pdf-link></p>                external PDF (as styled link)
            // childNodes.length === 1 (NOT children.length) rejects mixed inline
            // paragraphs like `<p>text <img></p>`, which have a text node before
            // the media element and must not be counted as image landmarks.
            const isMediaOnlyParagraph = (el) => {
                if (el.childNodes.length !== 1) return false;
                const child = el.firstElementChild;
                if (!child) return false;
                const t = child.tagName;
                if (t === 'IMG' || t === 'VIDEO' || t === 'AUDIO') return true;
                if (t === 'DIV' && child.classList && child.classList.contains('media-embed')) return true;
                if (t === 'A' && child.classList && child.classList.contains('pdf-link')) return true;
                return false;
            };

            const domKinds = [];
            for (const el of Array.from(root.children)) {
                let kind = null;
                const tag = el.tagName;
                if (/^H[1-6]$/.test(tag)) kind = 'h' + tag[1];
                else if (tag === 'PRE') kind = 'pre';
                else if (tag === 'HR') kind = 'hr';
                else if (tag === 'TABLE') kind = 'table';
                else if (tag === 'IMG') kind = 'img';
                else if (tag === 'P' && isMediaOnlyParagraph(el)) kind = 'img';
                else if (tag === 'DIV' && el.classList && el.classList.contains('media-embed')) kind = 'img';
                domKinds.push({ el, kind });
            }
            const domCounts = {};
            for (const dk of domKinds) {
                if (dk.kind) domCounts[dk.kind] = (domCounts[dk.kind] || 0) + 1;
            }

            // Safety net. For each kind, proceed only if the scanner's landmark
            // count exactly matches the DOM's top-level child count. Any drift
            // — e.g. a "|pipe|" line that scanner tagged as a table but marked
            // did not render as one, or an inline <img> paragraph that got
            // mis-kinded above — disables the whole kind. Missing anchors are
            // graceful (sync interpolates through the surviving anchors); wrong
            // anchors would be worse than no anchors, so this is the right
            // trade-off.
            for (const kind of Object.keys(queues)) {
                if ((domCounts[kind] || 0) !== queues[kind].length) {
                    queues[kind] = [];
                }
            }

            for (const dk of domKinds) {
                if (dk.kind && queues[dk.kind] && queues[dk.kind].length) {
                    const lm = queues[dk.kind].shift();
                    dk.el.setAttribute('data-source-line', String(lm.line));
                }
            }
        },

        /**
         * Measure pixel Y positions of source lines as rendered in the textarea, using the
         * "mirror div" technique: a hidden div styled identically to the textarea, with
         * marker spans at the target lines. Wrapping matches pixel-for-pixel only as long
         * as every wrap-affecting property is copied. Returns { line -> pixelY } for the
         * requested lines; missing lines get no entry.
         */
        _measureEditorLinePositions(source, editor, targetLines) {
            if (!editor || typeof source !== 'string' || !targetLines || targetLines.length === 0) {
                return {};
            }

            const cs = window.getComputedStyle(editor);
            const div = document.createElement('div');

            // Every CSS property that affects textarea line wrapping and
            // vertical stacking. Border/padding are re-set below so they
            // don't double-apply on top of our explicit width override.
            const props = [
                'direction',
                'fontFamily', 'fontStyle', 'fontVariant', 'fontWeight', 'fontStretch',
                'fontSize', 'fontSizeAdjust', 'lineHeight',
                'letterSpacing', 'wordSpacing',
                'tabSize', 'MozTabSize',
                'textIndent', 'textAlign', 'textTransform', 'textDecoration',
            ];
            for (const prop of props) {
                div.style[prop] = cs[prop];
            }

            // Force mirror's content area to be the exact wrapping width of
            // the textarea's content area. editor.clientWidth includes padding
            // but excludes borders and scrollbar; subtracting horizontal
            // padding gives the true wrapping width.
            //
            // Padding is KEPT on the mirror (matching textarea's) because a
            // textarea's padding lives inside its scrollable content — line 0
            // sits at Y = paddingTop within scroll coordinates, not Y = 0.
            // Zeroing the mirror's padding would produce Y values shifted up
            // by paddingTop and every anchor would land that many pixels off.
            // Border is zeroed because it lives OUTSIDE the scrollable area.
            const paddingLeft = parseFloat(cs.paddingLeft) || 0;
            const paddingRight = parseFloat(cs.paddingRight) || 0;
            const contentWidth = Math.max(0, editor.clientWidth - paddingLeft - paddingRight);
            div.style.boxSizing = 'content-box';
            div.style.width = contentWidth + 'px';
            div.style.paddingTop = cs.paddingTop;
            div.style.paddingRight = cs.paddingRight;
            div.style.paddingBottom = cs.paddingBottom;
            div.style.paddingLeft = cs.paddingLeft;
            div.style.borderWidth = '0';
            // Grow to content, off-screen, no scrolling.
            div.style.height = 'auto';
            div.style.overflow = 'hidden';
            div.style.position = 'absolute';
            div.style.top = '0';
            div.style.left = '-99999px';
            div.style.visibility = 'hidden';
            // Match textarea's line-wrapping behavior.
            div.style.whiteSpace = 'pre-wrap';
            div.style.wordWrap = 'break-word';
            div.style.overflowWrap = 'break-word';

            // Populate: text nodes for regular lines, marker spans at target
            // lines. Using textContent (not innerHTML) is safe against markup
            // in the source being interpreted as HTML.
            const lines = source.split('\n');
            const needed = new Set(targetLines);
            for (let i = 0; i < lines.length; i++) {
                if (needed.has(i)) {
                    const marker = document.createElement('span');
                    marker.setAttribute('data-line', String(i));
                    // Zero-width space so empty-line markers still have a
                    // measurable position (a truly empty <span> collapses).
                    marker.textContent = lines[i].length ? lines[i] : '\u200B';
                    div.appendChild(marker);
                } else {
                    div.appendChild(document.createTextNode(lines[i]));
                }
                if (i < lines.length - 1) {
                    div.appendChild(document.createTextNode('\n'));
                }
            }

            document.body.appendChild(div);
            const divRect = div.getBoundingClientRect();
            const positions = {};
            for (const marker of div.querySelectorAll('span[data-line]')) {
                const line = parseInt(marker.dataset.line, 10);
                if (Number.isFinite(line)) {
                    positions[line] = marker.getBoundingClientRect().top - divRect.top;
                }
            }
            document.body.removeChild(div);
            return positions;
        },

        /**
         * Return sorted anchors: [{ line, previewTop, editorY }, ...]. previewTop is
         * measured live each call since top values shift on resize/MathJax/image-load;
         * editorY comes from the mirror div (cached by content + width + font metrics)
         * and is what makes sync robust to non-uniform prose wrapping.
         */
        _getScrollAnchors() {
            const container = this._domCache.previewContainer;
            const previewRoot = this._domCache.previewContent;
            const editor = this._domCache.editor;
            if (!container || !previewRoot) return null;

            const els = previewRoot.querySelectorAll('[data-source-line]');
            if (els.length === 0) return [];

            // Collect landmark source lines we need editor Y for.
            const lines = [];
            for (const el of els) {
                const line = parseInt(el.getAttribute('data-source-line'), 10);
                if (Number.isFinite(line)) lines.push(line);
            }

            // Editor line-position cache. Invalidates when any of:
            // - note content changes
            // - editor width changes (split resize, window resize)
            // - font metrics change (theme switch)
            // Fresh measurement is O(N) DOM work; cached lookup is O(1).
            let editorPositions = {};
            if (editor && lines.length > 0 && editor.scrollHeight > 0) {
                const cs = window.getComputedStyle(editor);
                const cacheKey = [
                    editor.clientWidth,
                    cs.fontSize,
                    cs.fontFamily,
                    cs.lineHeight,
                    cs.letterSpacing,
                ].join('|');
                const content = this.noteContent || '';
                if (this._editorPosCache
                    && this._editorPosCache.content === content
                    && this._editorPosCache.key === cacheKey) {
                    editorPositions = this._editorPosCache.positions;
                } else {
                    editorPositions = this._measureEditorLinePositions(content, editor, lines);
                    this._editorPosCache = { content, key: cacheKey, positions: editorPositions };
                }
            }

            const cRect = container.getBoundingClientRect();
            const containerScroll = container.scrollTop;
            const anchors = [];
            for (const el of els) {
                const line = parseInt(el.getAttribute('data-source-line'), 10);
                if (!Number.isFinite(line)) continue;
                const previewTop = el.getBoundingClientRect().top - cRect.top + containerScroll;
                const editorY = editorPositions[line];
                anchors.push({
                    line,
                    previewTop,
                    editorY: Number.isFinite(editorY) ? editorY : null,
                });
            }
            anchors.sort((a, b) => a.line - b.line);
            return anchors;
        },

        /**
         * Build the anchor list bracketed by virtual doc-start/doc-end entries, each
         * { editorPct, previewTop }. Both axes are pixel-derived so non-uniform editor
         * wrapping stays correct; landmarks missing a measured editorY fall back to
         * sourceLine/(totalLines-1). With no landmarks it collapses to percentage sync.
         */
        _buildAnchorRange(anchors, editor, previewContainer, totalSourceLines) {
            const maxPreviewTop = Math.max(0, previewContainer.scrollHeight - previewContainer.clientHeight);
            const editorMeasurable = editor && editor.scrollHeight > 0;
            const editorScrollable = editorMeasurable
                ? Math.max(0, editor.scrollHeight - editor.clientHeight)
                : 0;
            const denom = Math.max(1, totalSourceLines - 1);

            const list = [{ editorPct: 0, previewTop: 0 }];
            if (anchors && anchors.length) {
                for (const a of anchors) {
                    if (!a || !Number.isFinite(a.previewTop) || a.previewTop < 0) continue;
                    // A landmark inside the final viewport of either pane can never be
                    // brought to that pane's top, so it has no usable anchor position.
                    // These must be dropped rather than clamped: a clamped entry sits
                    // at the end of the range, swallows every later anchor via the
                    // monotonicity check, and blocks the doc-end anchor below - which
                    // left the preview stopping short of the bottom.
                    if (a.previewTop >= maxPreviewTop) continue;
                    let editorPct;
                    if (editorMeasurable && Number.isFinite(a.editorY) && a.editorY >= 0 && editorScrollable > 0) {
                        // Real measurement path.
                        if (a.editorY >= editorScrollable) continue;
                        editorPct = a.editorY / editorScrollable;
                    } else {
                        // Fallback: uniform-wrap approximation. Used when the
                        // editor is hidden (preview-only mode) or when mirror
                        // measurement returned no entry for this line.
                        editorPct = Math.max(0, Math.min(1, a.line / denom));
                        if (editorPct >= 1) continue;
                    }
                    const last = list[list.length - 1];
                    // Enforce strict monotonicity on both axes so the bracket
                    // search below is correct. Anchors that would violate
                    // (usually two landmarks on the same wrapped line, or
                    // very close together) are skipped.
                    if (editorPct > last.editorPct && a.previewTop >= last.previewTop) {
                        list.push({ editorPct, previewTop: a.previewTop });
                    }
                }
            }
            // Every surviving entry is strictly inside both scroll ranges, so the
            // doc-end anchor always applies. It guarantees that scrolling either pane
            // to its end scrolls the other to its end.
            list.push({ editorPct: 1, previewTop: maxPreviewTop });
            return { list, maxPreviewTop };
        },

        /**
         * Map the editor's current scroll percentage to a preview scrollTop
         * by interpolating between the bracketing landmark pair (with virtual
         * doc-start and doc-end anchors provided by _buildAnchorRange).
         */
        _editorPctToPreviewScrollTop(editorPct, anchors, editor, previewContainer, totalSourceLines) {
            const { list, maxPreviewTop } = this._buildAnchorRange(anchors, editor, previewContainer, totalSourceLines);

            let before = list[0];
            let after = list[list.length - 1];
            for (let i = 1; i < list.length; i++) {
                if (list[i].editorPct >= editorPct) {
                    before = list[i - 1];
                    after = list[i];
                    break;
                }
            }
            const pctSpan = after.editorPct - before.editorPct;
            const pxSpan = after.previewTop - before.previewTop;
            const localPct = pctSpan > 0 ? (editorPct - before.editorPct) / pctSpan : 0;
            const clamped = Math.max(0, Math.min(1, localPct));
            const target = before.previewTop + clamped * pxSpan;
            return Math.max(0, Math.min(maxPreviewTop, target));
        },

        /**
         * Reverse mapping: preview scrollTop → editor scroll percentage.
         */
        _previewScrollTopToEditorPct(previewScrollTop, anchors, editor, previewContainer, totalSourceLines) {
            const { list } = this._buildAnchorRange(anchors, editor, previewContainer, totalSourceLines);

            let before = list[0];
            let after = list[list.length - 1];
            for (let i = 1; i < list.length; i++) {
                if (list[i].previewTop >= previewScrollTop) {
                    before = list[i - 1];
                    after = list[i];
                    break;
                }
            }
            const pxSpan = after.previewTop - before.previewTop;
            const pctSpan = after.editorPct - before.editorPct;
            const localPct = pxSpan > 0 ? (previewScrollTop - before.previewTop) / pxSpan : 0;
            const clamped = Math.max(0, Math.min(1, localPct));
            return before.editorPct + clamped * pctSpan;
        },

        // Setup scroll synchronization
        setupScrollSync() {
            // Use cached references (refresh if not available)
            if (!this._domCache.editor || !this._domCache.previewContainer) {
                this.refreshDOMCache();
            }
            
            const editor = this._domCache.editor;
            const preview = this._domCache.previewContainer;
            
            if (!editor || !preview) {
                // If elements don't exist yet, retry with limit
                if (!this._setupScrollSyncRetries) this._setupScrollSyncRetries = 0;
                if (this._setupScrollSyncRetries < CONFIG.SCROLL_SYNC_MAX_RETRIES) {
                    this._setupScrollSyncRetries++;
                    setTimeout(() => this.setupScrollSync(), CONFIG.SCROLL_SYNC_RETRY_INTERVAL);
                } else {
                    console.warn(`setupScrollSync: Failed to find editor/preview elements after ${CONFIG.SCROLL_SYNC_MAX_RETRIES} retries`);
                }
                return;
            }
            
            // Reset retry counter on success
            this._setupScrollSyncRetries = 0;
            
            // Remove old listeners if they exist
            if (this._editorScrollHandler) {
                editor.removeEventListener('scroll', this._editorScrollHandler);
            }
            if (this._previewScrollHandler) {
                preview.removeEventListener('scroll', this._previewScrollHandler);
            }

            // Drop any frame queued by the previous note, so its write can't land
            // against the new note's content.
            if (this._editorSyncFrame) {
                cancelAnimationFrame(this._editorSyncFrame);
                this._editorSyncFrame = null;
            }
            if (this._previewSyncFrame) {
                cancelAnimationFrame(this._previewSyncFrame);
                this._previewSyncFrame = null;
            }
            
            // Create new scroll handlers
            this._editorScrollHandler = () => {
                if (this.isScrolling) {
                    this.isScrolling = false;
                    return;
                }

                if (this.smartScrollSync) {
                    // Coalesce bursts into one sync per frame: _getScrollAnchors()
                    // reads a rect per landmark, so running it per scroll event is
                    // O(landmarks) layout work at event rate. The frame callback
                    // re-reads scrollTop, so it always acts on the latest position.
                    if (this._editorSyncFrame) return;
                    this._editorSyncFrame = requestAnimationFrame(() => {
                        this._editorSyncFrame = null;

                        // Landmark-anchored sync using EDITOR PERCENTAGE (not line
                        // index — see _buildAnchorRange for the wrap-safety reason).
                        // Preview lands at the pixel position interpolated between
                        // the bracketing landmark pair. Degenerates to legacy
                        // percentage sync when there are no landmarks.
                        const editorScrollable = editor.scrollHeight - editor.clientHeight;
                        if (editorScrollable <= 0) return;

                        const editorPct = editor.scrollTop / editorScrollable;
                        const totalLines = (this.noteContent || '').split('\n').length;
                        const anchors = this._getScrollAnchors();

                        // Store as percentage so cross-view-mode restore works even
                        // when the editor is hidden (display:none, scrollHeight=0).
                        if (this.currentNote) {
                            this.noteScrollPositions[this.currentNote] = { editorPct };
                        }

                        if (preview.scrollHeight - preview.clientHeight > 0) {
                            const target = this._editorPctToPreviewScrollTop(
                                editorPct, anchors, editor, preview, totalLines
                            );
                            // Only arm the reentrancy guard when the write will actually
                            // move the pane. Assigning an unchanged scrollTop fires no
                            // scroll event, which would leave the guard set and make it
                            // swallow the user's next real scroll.
                            if (Math.abs(preview.scrollTop - target) >= 1) {
                                this.isScrolling = true;
                                preview.scrollTop = target;
                            }
                        }
                    });
                } else {
                    // Percentage sync: the default, and what runs when the
                    // smart-scroll-sync preference is off.
                    const scrollableHeight = editor.scrollHeight - editor.clientHeight;
                    if (scrollableHeight <= 0) return;

                    const scrollPercentage = editor.scrollTop / scrollableHeight;
                    const previewScrollableHeight = preview.scrollHeight - preview.clientHeight;

                    if (this.currentNote) {
                        this.noteScrollPositions[this.currentNote] = scrollPercentage;
                    }

                    if (previewScrollableHeight > 0) {
                        this.isScrolling = true;
                        preview.scrollTop = scrollPercentage * previewScrollableHeight;
                    }
                }
            };
            
            this._previewScrollHandler = () => {
                if (this.isScrolling) {
                    this.isScrolling = false;
                    return;
                }

                if (this.smartScrollSync) {
                    // Frame-coalesced for the same reason as the editor handler above.
                    if (this._previewSyncFrame) return;
                    this._previewSyncFrame = requestAnimationFrame(() => {
                        this._previewSyncFrame = null;

                        const previewScrollable = preview.scrollHeight - preview.clientHeight;
                        if (previewScrollable <= 0) return;

                        const anchors = this._getScrollAnchors();
                        const totalLines = (this.noteContent || '').split('\n').length;
                        const editorPct = this._previewScrollTopToEditorPct(
                            preview.scrollTop, anchors, editor, preview, totalLines
                        );

                        // Capture preview-driven scrolls too — this is the only path
                        // that fires in preview-only mode, where the textarea is
                        // display:none and never scrolls.
                        if (this.currentNote) {
                            this.noteScrollPositions[this.currentNote] = { editorPct };
                        }

                        const editorScrollable = editor.scrollHeight - editor.clientHeight;
                        if (editorScrollable > 0) {
                            const target = editorPct * editorScrollable;
                            if (Math.abs(editor.scrollTop - target) >= 1) {
                                this.isScrolling = true;
                                editor.scrollTop = target;
                            }
                        }
                    });
                } else {
                    const scrollableHeight = preview.scrollHeight - preview.clientHeight;
                    if (scrollableHeight <= 0) return;

                    const scrollPercentage = preview.scrollTop / scrollableHeight;
                    const editorScrollableHeight = editor.scrollHeight - editor.clientHeight;

                    if (this.currentNote) {
                        this.noteScrollPositions[this.currentNote] = scrollPercentage;
                    }

                    if (editorScrollableHeight > 0) {
                        this.isScrolling = true;
                        editor.scrollTop = scrollPercentage * editorScrollableHeight;
                    }
                }
            };
            
            // Attach new listeners
            editor.addEventListener('scroll', this._editorScrollHandler);
            preview.addEventListener('scroll', this._previewScrollHandler);
        },
        
        // Check if stats plugin is enabled
        async checkStatsPlugin() {
            if (this._statsPluginPromise) return this._statsPluginPromise;
            this._statsPluginPromise = (async () => {
                try {
                    const response = await fetch('/api/plugins');
                    if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                    const data = await response.json();
                    this.backendPlugins = data.plugins || [];
                    this.backendPluginsError = '';
                    const statsPlugin = this.backendPlugins.find(p => p.id === 'note_stats');
                    this.statsPluginEnabled = statsPlugin && statsPlugin.enabled;

                    // Calculate stats for current note if enabled
                    if (this.statsPluginEnabled && this.noteContent) {
                        this.calculateStats();
                    }
                    if (this.backendConfig && !this.backendConfigError) {
                        this.settingsBackendState = 'ready';
                        this.settingsBackendError = '';
                    }
                    return true;
                } catch (error) {
                    console.error('Failed to check stats plugin:', error);
                    this.backendPlugins = [];
                    this.backendPluginsError = error.message || 'plugins unavailable';
                    this.settingsBackendState = 'error';
                    this.settingsBackendError = this.backendPluginsError;
                    this.statsPluginEnabled = false;
                    return false;
                }
            })();
            return this._statsPluginPromise;
        },
        
        // Calculate note statistics (client-side)
        calculateStats() {
            if (!this.statsPluginEnabled || !this.noteContent) {
                this.noteStats = null;
                return;
            }
            
            const content = this.noteContent;
            
            // Word count
            const words = (content.match(/\S+/g) || []).length;
            
            // Character count
            const chars = content.replace(/\s/g, '').length;
            const totalChars = content.length;
            
            // Reading time (200 words per minute)
            const readingTime = Math.max(1, Math.round(words / 200));
            
            // Line count
            const lines = content.split('\n').length;
            
            // Paragraph count
            const paragraphs = content.split('\n\n').filter(p => p.trim()).length;
            
            // Sentences: punctuation [.!?]+ followed by space or end-of-string
            const sentences = (content.match(/[.!?]+(?:\s|$)/g) || []).length;
            
            // List items: lines starting with -, *, + or a number (e.g. 1., 10.), excluding tasks [-]
            const listItems = (content.match(/^\s*(?:[-*+]|\d+\.)\s+(?!\[)/gm) || []).length;
            
            // Tables: markdown table separator rows (| --- | --- |)
            const tables = (content.match(/^\s*\|(?:\s*:?-+:?\s*\|){1,}\s*$/gm) || []).length;
            
            // Link count (standard markdown links)
            const markdownLinkMatches = content.match(/\[([^\]]+)\]\(([^\)]+)\)/g) || [];
            const markdownLinks = markdownLinkMatches.length;
            // Test the target, not the whole link: a label mentioning ".md" is not an internal link.
            const markdownInternalLinks = markdownLinkMatches.filter(l => /\]\([^)]+\.md(?:#[^)]*)?\)$/.test(l)).length;
            
            // Wikilink count ([[note]] or [[note|display text]] format)
            const wikilinks = (content.match(/\[\[([^\]|]+)(?:\|[^\]]+)?\]\]/g) || []).length;
            
            // Total links (markdown + wikilinks)
            const links = markdownLinks + wikilinks;
            const internalLinks = markdownInternalLinks + wikilinks; // All wikilinks are internal
            
            // Code blocks
            const codeBlocks = (content.match(/```[\s\S]*?```/g) || []).length;
            // Fences come out first: the ``` pairs around a block otherwise match
            // the inline pattern and each block counts as an inline span as well.
            const inlineCode = (content.replace(/```[\s\S]*?```/g, '').match(/`[^`]+`/g) || []).length;
            
            // Headings
            const h1 = (content.match(/^# /gm) || []).length;
            const h2 = (content.match(/^## /gm) || []).length;
            const h3 = (content.match(/^### /gm) || []).length;
            
            // Tasks: found the same way the preview's clickable checkboxes are, so the
            // panel counts exactly the boxes you can see and tick. A plain `- [x]` search
            // would instead count examples inside code fences and frontmatter while
            // missing every task on a *, + or numbered marker.
            const contentLines = content.split('\n');
            const taskLines = this._scanTaskLines(content);
            const totalTasks = taskLines.length;
            const completedTasks = taskLines.filter((i) => {
                const state = contentLines[i].match(TASK_ITEM_RE);
                return state && state[2] !== ' ';
            }).length;
            const pendingTasks = totalTasks - completedTasks;
            const completionRate = totalTasks > 0 ? Math.round((completedTasks / totalTasks) * 100) : 0;
            
            // Images
            const images = (content.match(/!\[([^\]]*)\]\(([^\)]+)\)/g) || []).length;
            
            // Blockquotes
            const blockquotes = (content.match(/^> /gm) || []).length;
            
            this.noteStats = {
                words,
                sentences,
                characters: chars,
                total_characters: totalChars,
                reading_time_minutes: readingTime,
                lines,
                paragraphs,
                list_items: listItems,
                tables,
                links,
                internal_links: internalLinks,
                external_links: links - internalLinks,
                wikilinks,
                code_blocks: codeBlocks,
                inline_code: inlineCode,
                headings: {
                    h1,
                    h2,
                    h3,
                    total: h1 + h2 + h3
                },
                tasks: {
                    total: totalTasks,
                    completed: completedTasks,
                    pending: pendingTasks,
                    completion_rate: completionRate
                },
                images,
                blockquotes
            };
        },
        
        // Parse YAML frontmatter metadata from note content
        parseMetadata() {
            if (!this.noteContent) {
                this.noteMetadata = null;
                this._lastFrontmatter = null;
                return;
            }
            
            const content = this.noteContent;
            
            // Check if content starts with frontmatter
            if (!content.trim().startsWith('---')) {
                this.noteMetadata = null;
                this._lastFrontmatter = null;
                return;
            }
            
            try {
                const lines = content.split('\n');
                if (lines[0].trim() !== '---') {
                    this.noteMetadata = null;
                    this._lastFrontmatter = null;
                    return;
                }
                
                // Find closing ---
                let endIdx = -1;
                for (let i = 1; i < lines.length; i++) {
                    if (lines[i].trim() === '---') {
                        endIdx = i;
                        break;
                    }
                }
                
                if (endIdx === -1) {
                    this.noteMetadata = null;
                    this._lastFrontmatter = null;
                    return;
                }
                
                // Performance optimization: skip parsing if frontmatter unchanged
                const frontmatterRaw = lines.slice(0, endIdx + 1).join('\n');
                if (frontmatterRaw === this._lastFrontmatter) {
                    return; // No change, keep existing metadata
                }
                this._lastFrontmatter = frontmatterRaw;
                
                const frontmatterLines = lines.slice(1, endIdx);
                const metadata = {};
                let currentKey = null;
                let currentValue = [];
                
                for (const line of frontmatterLines) {
                    // Check for new key: value pair (supports keys with hyphens/underscores)
                    const keyMatch = line.match(/^([a-zA-Z_][\w-]*):\s*(.*)$/);
                    
                    if (keyMatch) {
                        // Save previous key if exists
                        if (currentKey) {
                            metadata[currentKey] = this.parseYamlValue(currentValue.join('\n'));
                        }
                        
                        currentKey = keyMatch[1];
                        const value = keyMatch[2].trim();
                        currentValue = [value];
                    } else if (line.match(/^\s+-\s+/) && currentKey) {
                        // List item continuation (e.g., "  - item")
                        currentValue.push(line);
                    } else if (line.startsWith('  ') && currentKey) {
                        // Indented content (multiline value)
                        currentValue.push(line);
                    }
                }
                
                // Save last key
                if (currentKey) {
                    metadata[currentKey] = this.parseYamlValue(currentValue.join('\n'));
                }
                
                this.noteMetadata = Object.keys(metadata).length > 0 ? metadata : null;
                
            } catch (error) {
                console.error('Failed to parse frontmatter:', error);
                this.noteMetadata = null;
                this._lastFrontmatter = null;
            }
        },
        
        // Parse a YAML value (handles arrays, strings, numbers, booleans)
        parseYamlValue(value) {
            if (!value || value.trim() === '') return null;
            
            value = value.trim();
            
            // Check for inline array: [item1, item2]
            if (value.startsWith('[') && value.endsWith(']')) {
                const inner = value.slice(1, -1);
                return inner.split(',').map(s => s.trim().replace(/^["']|["']$/g, '')).filter(s => s);
            }
            
            // Check for YAML list format (multiple lines starting with -)
            if (value.includes('\n  -') || value.startsWith('  -')) {
                const items = [];
                const lines = value.split('\n');
                for (const line of lines) {
                    const match = line.match(/^\s*-\s*(.+)$/);
                    if (match) {
                        items.push(match[1].trim().replace(/^["']|["']$/g, ''));
                    }
                }
                return items.length > 0 ? items : value;
            }
            
            // Check for boolean
            if (value.toLowerCase() === 'true') return true;
            if (value.toLowerCase() === 'false') return false;
            
            // Check for number
            if (/^-?\d+(\.\d+)?$/.test(value)) {
                return parseFloat(value);
            }
            
            // Return as string (remove quotes if present)
            return value.replace(/^["']|["']$/g, '');
        },
        
        // Check if a string is a URL
        isUrl(str) {
            if (typeof str !== 'string') return false;
            return /^https?:\/\/\S+$/i.test(str.trim());
        },
        
        // Escape HTML to prevent XSS
        escapeHtml(str) {
            const div = document.createElement('div');
            div.textContent = str;
            return div.innerHTML;
        },
        
        // Format metadata value for display
        formatMetadataValue(key, value) {
            if (value === null || value === undefined) return '';
            
            // Arrays are handled separately in the template
            if (Array.isArray(value)) return value;
            
            // Format dates nicely
            if (key === 'date' || key === 'created' || key === 'modified' || key === 'updated') {
                let date;
                // Parse date-only strings (YYYY-MM-DD) as local dates to avoid timezone issues
                if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
                    const [year, month, day] = value.split('-').map(Number);
                    date = new Date(year, month - 1, day);  // month is 0-indexed
                } else {
                    date = new Date(value);
                }
                if (!isNaN(date.getTime())) {
                    return date.toLocaleDateString(this.currentLocale, { 
                        year: 'numeric', 
                        month: 'short', 
                        day: 'numeric' 
                    });
                }
            }
            
            // Booleans
            if (typeof value === 'boolean') {
                return value ? this.t('common.yes') : this.t('common.no');
            }
            
            return String(value);
        },
        
        // Format metadata value as HTML (for URL support)
        formatMetadataValueHtml(key, value) {
            const formatted = this.formatMetadataValue(key, value);
            
            // Check if it's a URL
            if (this.isUrl(formatted)) {
                const escaped = this.escapeHtml(formatted);
                // Truncate long URLs for display
                const displayUrl = formatted.length > 40 
                    ? formatted.substring(0, 37) + '...' 
                    : formatted;
                return `<a href="${escaped}" target="_blank" rel="noopener noreferrer" class="metadata-link">${this.escapeHtml(displayUrl)}</a>`;
            }
            
            return this.escapeHtml(formatted);
        },
        
        // Get priority metadata fields (shown in collapsed view)
        getPriorityMetadataFields() {
            if (!this.noteMetadata) return [];
            
            // Fields to show in collapsed view, in order of priority
            const priority = ['date', 'created', 'author', 'status', 'priority', 'type', 'category'];
            const fields = [];
            
            for (const key of priority) {
                if (this.noteMetadata[key] !== undefined && !Array.isArray(this.noteMetadata[key])) {
                    const formatted = this.formatMetadataValue(key, this.noteMetadata[key]);
                    const isUrl = this.isUrl(formatted);
                    fields.push({ 
                        key, 
                        value: formatted,
                        valueHtml: isUrl ? this.formatMetadataValueHtml(key, this.noteMetadata[key]) : this.escapeHtml(formatted),
                        isUrl
                    });
                }
            }
            
            return fields.slice(0, 3); // Show max 3 fields in collapsed view
        },
        
        // Get all metadata fields except tags (for expanded view)
        getAllMetadataFields() {
            if (!this.noteMetadata) return [];
            
            return Object.entries(this.noteMetadata)
                .filter(([key]) => key !== 'tags') // Tags shown separately
                .map(([key, value]) => {
                    const isArray = Array.isArray(value);
                    const formatted = this.formatMetadataValue(key, value);
                    const isUrl = !isArray && this.isUrl(formatted);
                    return {
                        key,
                        value: formatted,
                        valueHtml: isUrl ? this.formatMetadataValueHtml(key, value) : this.escapeHtml(formatted),
                        isArray,
                        isUrl
                    };
                });
        },
        
        // Check if note has any displayable metadata
        getHasMetadata() {
            const has = this.noteMetadata && Object.keys(this.noteMetadata).length > 0;
            return has;
        },
        
        // Get tags from metadata
        getMetadataTags() {
            if (!this.noteMetadata || !this.noteMetadata.tags) return [];
            return Array.isArray(this.noteMetadata.tags) ? this.noteMetadata.tags : [this.noteMetadata.tags];
        },
        
        // Save sidebar width to localStorage
        saveSidebarWidth() {
            localStorage.setItem('sidebarWidth', this.sidebarWidth.toString());
        },
        
        // Save view mode to localStorage
        saveViewMode() {
            try {
                localStorage.setItem('viewMode', this.viewMode);
            } catch (error) {
                console.error('Error saving view mode:', error);
            }
        },
        
        saveTagsExpanded() {
            try {
                localStorage.setItem('tagsExpanded', this.tagsExpanded.toString());
            } catch (error) {
                console.error('Error saving tags expanded state:', error);
            }
        },
        
        // Start resizing sidebar
        startResize(event) {
            this.isResizing = true;
            event.preventDefault();
            
            const resize = (e) => {
                if (!this.isResizing) return;
                
                // Calculate new width based on mouse position
                const newWidth = e.clientX;
                
                // Clamp between min and max
                if (newWidth >= 200 && newWidth <= 600) {
                    this.sidebarWidth = newWidth;
                }
            };
            
            const stopResize = () => {
                if (this.isResizing) {
                    this.isResizing = false;
                    this.saveSidebarWidth();
                    document.removeEventListener('mousemove', resize);
                    document.removeEventListener('mouseup', stopResize);
                }
            };
            
            document.addEventListener('mousemove', resize);
            document.addEventListener('mouseup', stopResize);
        },
        
        // Start resizing split panes (editor/preview)
        startSplitResize(event) {
            this.isResizingSplit = true;
            event.preventDefault();
            
            const container = event.target.parentElement;
            
            const resize = (e) => {
                if (!this.isResizingSplit) return;
                
                const containerRect = container.getBoundingClientRect();
                const mouseX = e.clientX - containerRect.left;
                const percentage = (mouseX / containerRect.width) * 100;
                
                // Clamp between 20% and 80%
                if (percentage >= 20 && percentage <= 80) {
                    this.editorWidth = percentage;
                }
            };
            
            const stopResize = () => {
                if (this.isResizingSplit) {
                    this.isResizingSplit = false;
                    this.saveEditorWidth();
                    document.removeEventListener('mousemove', resize);
                    document.removeEventListener('mouseup', stopResize);
                }
            };
            
            document.addEventListener('mousemove', resize);
            document.addEventListener('mouseup', stopResize);
        },
        
        // Setup mobile view mode handler (auto-switch from split to edit on mobile)
        setupMobileViewMode() {
            const MOBILE_BREAKPOINT = 768; // Match CSS breakpoint
            let previousWidth = window.innerWidth;
            
            const handleResize = () => {
                const currentWidth = window.innerWidth;
                const wasMobile = previousWidth <= MOBILE_BREAKPOINT;
                const isMobile = currentWidth <= MOBILE_BREAKPOINT;
                
                // If switching from desktop to mobile and in split mode
                if (!wasMobile && isMobile && this.viewMode === 'split') {
                    this.viewMode = 'edit';
                }
                
                previousWidth = currentWidth;
            };
            
            // Listen for window resize
            window.addEventListener('resize', handleResize);
            
            // Check initial state
            if (window.innerWidth <= MOBILE_BREAKPOINT && this.viewMode === 'split') {
                this.viewMode = 'edit';
            }
        },
        
        // Save editor width to localStorage
        saveEditorWidth() {
            localStorage.setItem('editorWidth', this.editorWidth.toString());
        },
        
        /**
         * Restore the saved scroll position for the current note in both panes. Also
         * called from the viewMode watcher because browsers reset scrollTop when an
         * overflow:auto element goes from display:none back to visible. Accepts either
         * a legacy number (percentage) or { editorPct } from the anchor path, so the
         * smart-scroll-sync preference is safe to flip mid-session. Idempotent;
         * isScrolling keeps the sync handlers from echoing these programmatic writes.
         */
        _restoreNoteScroll() {
            if (!this.currentNote || this.currentMedia) return;
            const stored = this.noteScrollPositions[this.currentNote];
            if (stored === undefined || stored === null) return;

            if (!this._domCache.editor || !this._domCache.previewContainer) {
                this.refreshDOMCache();
            }
            const editor = this._domCache.editor;
            const preview = this._domCache.previewContainer;

            // Normalize both storage shapes into a single editorPct value.
            let pct = null;
            if (typeof stored === 'number') pct = stored;
            else if (typeof stored === 'object' && Number.isFinite(stored.editorPct)) pct = stored.editorPct;
            if (pct === null) return;

            if (editor) {
                const scrollable = editor.scrollHeight - editor.clientHeight;
                if (scrollable > 0) {
                    this.isScrolling = true;
                    editor.scrollTop = pct * scrollable;
                }
            }
            if (preview) {
                const scrollable = preview.scrollHeight - preview.clientHeight;
                if (scrollable > 0) {
                    if (this.smartScrollSync) {
                        const anchors = this._getScrollAnchors();
                        const totalLines = (this.noteContent || '').split('\n').length;
                        this.isScrolling = true;
                        preview.scrollTop = this._editorPctToPreviewScrollTop(
                            pct, anchors, editor, preview, totalLines
                        );
                    } else {
                        this.isScrolling = true;
                        preview.scrollTop = pct * scrollable;
                    }
                }
            }
        },

        // Scroll to top of editor and preview
        scrollToTop() {
            // Disable scroll sync temporarily to prevent interference
            this.isScrolling = true;
            
            // Use cached references (refresh if not available)
            if (!this._domCache.editor || !this._domCache.previewContainer) {
                this.refreshDOMCache();
            }
            
            // Only scroll the visible panes based on viewMode
            if (this.viewMode === 'edit' || this.viewMode === 'split') {
                if (this._domCache.editor) {
                    this._domCache.editor.scrollTop = 0;
                }
            }
            
            if (this.viewMode === 'preview' || this.viewMode === 'split') {
                // Scroll the preview container (parent of .markdown-preview)
                if (this._domCache.previewContainer) {
                    this._domCache.previewContainer.scrollTop = 0;
                }
            }
            
            // Re-enable scroll sync after a short delay
            setTimeout(() => {
                this.isScrolling = false;
            }, CONFIG.SCROLL_SYNC_DELAY);
        },
        
        // Export current note as HTML via backend API
        async exportToHTML() {
            if (!this.currentNote || !this.requireProjectForDocumentAction() || !this.noteContent) {
                this.toast(this.t('notes.no_content'), { type: 'info' });
                return;
            }
            
            try {
                // Build API URL with current theme
                const currentTheme = this.currentTheme || 'light';
                const encodedPath = this.currentNote.split('/').map(s => encodeURIComponent(s)).join('/');
                const url = this.projectApiUrl(`/api/export/${encodedPath}?theme=${encodeURIComponent(currentTheme)}`);
                
                // Fetch the exported HTML from backend
                const response = await fetch(url);
                if (!response.ok) {
                    const error = await response.json().catch(() => ({ detail: 'Export failed' }));
                    throw new Error(error.detail || 'Export failed');
                }
                
                // Get filename from Content-Disposition header or use note name
                let filename = (this.currentNoteName || 'note') + '.html';
                const contentDisposition = response.headers.get('Content-Disposition');
                if (contentDisposition) {
                    const match = contentDisposition.match(/filename="([^"]+)"/);
                    if (match) {
                        filename = match[1];
                    }
                }
                
                // Download as blob
                const blob = await response.blob();
                const blobUrl = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = blobUrl;
                a.download = filename;
                document.body.appendChild(a);
                a.click();
                
                // Cleanup
                URL.revokeObjectURL(blobUrl);
                document.body.removeChild(a);
                
            } catch (error) {
                console.error('HTML export failed:', error);
                this.toast(this.t('export.failed', { error: error.message }), { type: 'error' });
            }
        },
        
        // Open print preview in new window
        printPreview() {
            if (!this.currentNote || !this.requireProjectForDocumentAction() || !this.noteContent) {
                this.toast(this.t('notes.no_content'), { type: 'info' });
                return;
            }
            
            // Build API URL with current theme and download=false for inline display
            const currentTheme = this.currentTheme || 'light';
            const encodedPath = this.currentNote.split('/').map(s => encodeURIComponent(s)).join('/');
            const url = this.projectApiUrl(`/api/export/${encodedPath}?theme=${encodeURIComponent(currentTheme)}&download=false`);
            
            // Open in new window/tab
            window.open(url, '_blank');
        },
        
        // Copy current note link to clipboard
        async copyNoteLink() {
            if (!this.currentNote) return;
            
            // Build the full URL
            const pathWithoutExtension = this.currentNote.replace('.md', '');
            const encodedPath = pathWithoutExtension.split('/').map(segment => encodeURIComponent(segment)).join('/');
            const url = `${window.location.origin}/${encodedPath}`;
            
            try {
                await navigator.clipboard.writeText(url);
            } catch (error) {
                // Fallback for older browsers
                const textArea = document.createElement('textarea');
                textArea.value = url;
                document.body.appendChild(textArea);
                textArea.select();
                document.execCommand('copy');
                document.body.removeChild(textArea);
            }
            
            // Show brief "Copied!" feedback
            this.linkCopied = true;
            setTimeout(() => {
                this.linkCopied = false;
            }, 1500);
        },
        
        // ============================================================================
        // Share Functions
        // ============================================================================
        
        // Load list of shared note paths (for visual indicators and Shared sidebar panel)
        async loadSharedNotePaths({ projectId = this.storyProjectId, requestSeq = null } = {}) {
            if (!this.storyProjectReady() || !projectId) {
                this._sharedNotePaths = new Set();
                this._sharedNotePathsList = [];
                return false;
            }
            const effectiveRequestSeq = requestSeq === null
                ? this._projectWorkspaceRequestSeq
                : requestSeq;
            try {
                const response = await fetch(this.projectApiUrl('/api/shared-notes', projectId));
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                if (response.ok) {
                    const data = await response.json();
                    if (!this.projectSessionIsActive(projectId, effectiveRequestSeq)) return false;
                    this._sharedNotePaths = new Set(data.paths || []);
                    this._syncSharedNotePathsList();
                    return true;
                }
                return false;
            } catch (error) {
                console.error('Failed to load shared note paths:', error);
                this._sharedNotePaths = new Set();
                this._sharedNotePathsList = [];
                return false;
            }
        },

        _syncSharedNotePathsList() {
            this._sharedNotePathsList = [...this._sharedNotePaths].sort((a, b) =>
                a.localeCompare(b, undefined, { sensitivity: 'base' })
            );
        },

        /** Display rows for Shared notes panel: name + folder line (search-style) */
        getSharedPanelItems() {
            return this._sharedNotePathsList.map((path) => {
                const noMd = path.replace(/\.md$/i, '');
                const last = Math.max(noMd.lastIndexOf('/'), noMd.lastIndexOf('\\'));
                const name = last < 0 ? noMd : noMd.slice(last + 1);
                const folder = last < 0 ? '' : noMd.slice(0, last).replace(/\\/g, '/');
                return { path, name, folder: folder || 'Root' };
            });
        },
        
        // Check if a note is currently shared (O(1) lookup)
        isNoteShared(notePath) {
            return this._sharedNotePaths.has(notePath);
        },
        
        // ============================================
        // Quick Switcher (Ctrl+Alt+P)
        // ============================================
        
        openQuickSwitcher() {
            this.showQuickSwitcher = true;
            this.quickSwitcherQuery = '';
            this.quickSwitcherIndex = 0;
            // Populate initial results
            this.quickSwitcherResults = (this.allNotes || []).slice(0, 10);
            // Focus the input after the modal renders
            this.$nextTick(() => {
                const input = document.getElementById('quickSwitcherInput');
                if (input) input.focus();
            });
        },
        
        closeQuickSwitcher() {
            this.showQuickSwitcher = false;
            this.quickSwitcherQuery = '';
            this.quickSwitcherIndex = 0;
        },
        
        // Filter notes for quick switcher based on query
        filterQuickSwitcher(query) {
            // Only include actual notes, not images
            const notes = (this.notes || []).filter(n => n.type === 'note');
            if (!query || !query.trim()) {
                // Show recent notes when no query
                return notes.slice(0, 10);
            }
            const q = query.toLowerCase();
            return notes
                .filter(n => 
                    n.name.toLowerCase().includes(q) || 
                    n.path.toLowerCase().includes(q)
                )
                .slice(0, 10);
        },
        
        // Handle keyboard navigation in quick switcher
        handleQuickSwitcherKeydown(e) {
            const results = this.quickSwitcherResults;
            
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                this.quickSwitcherIndex = Math.min(this.quickSwitcherIndex + 1, results.length - 1);
                this.scrollQuickSwitcherIntoView();
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                this.quickSwitcherIndex = Math.max(this.quickSwitcherIndex - 1, 0);
                this.scrollQuickSwitcherIntoView();
            } else if (e.key === 'Enter') {
                e.preventDefault();
                const note = results[this.quickSwitcherIndex];
                if (note) {
                    this.loadNote(note.path);
                    this.closeQuickSwitcher();
                }
            } else if (e.key === 'Escape') {
                e.preventDefault();
                this.closeQuickSwitcher();
            }
        },
        
        // Scroll selected item into view in quick switcher
        scrollQuickSwitcherIntoView() {
            this.$nextTick(() => {
                const items = document.querySelectorAll('[data-quick-switcher-item]');
                if (items[this.quickSwitcherIndex]) {
                    items[this.quickSwitcherIndex].scrollIntoView({ block: 'nearest' });
                }
            });
        },
        
        // Select note from quick switcher by click
        selectQuickSwitcherNote(note) {
            this.loadNote(note.path);
            this.closeQuickSwitcher();
        },
        
        // Close share modal and reset state after animation
        closeShareModal() {
            this.showShareModal = false;
            clearTimeout(this._shareSlugCheckTid);
            // Delay state reset until modal is fully hidden. Reopening cancels it,
            // otherwise a pending reset lands on the freshly loaded dialog and blanks
            // it while it is on screen.
            clearTimeout(this._shareResetTid);
            this._shareResetTid = setTimeout(() => {
                this.showShareQR = false;
                this.shareInfo = null;
                this.shareLoading = false;
                this.shareUseRandomLink = true;
                this.shareSlug = '';
                this.shareSlugState = '';
            }, 200);
        },
        
        // Generate QR code for share URL
        generateQRCode(url) {
            if (!url || typeof qrcode === 'undefined') return '';
            try {
                const qr = qrcode(0, 'M'); // 0 = auto version, M = medium error correction
                qr.addData(url);
                qr.make();
                return qr.createDataURL(4); // 4 = module size in pixels
            } catch (e) {
                console.error('QR code generation failed:', e);
                return '';
            }
        },
        
        /**
         * Correct the scheme and host of a server-generated share URL.
         *
         * The backend builds share URLs from request.base_url, whose scheme comes from
         * the connection it actually received. Behind a TLS-terminating reverse proxy
         * that connection is plain http, so the link comes back as http:// even though
         * the note is reachable only over https. The browser is authoritative for the
         * scheme and host it is currently on, so adopt those two and keep the server's
         * path, which may carry a deployment prefix the frontend cannot infer.
         *
         * When sharePublicOrigin is configured (LAN browse, public share host), prefer
         * that origin instead so the dialog / QR / clipboard show the outbound URL.
         */
        _localizeShareUrl(info) {
            if (!info || typeof info.url !== 'string' || !info.url) return info;
            try {
                const src = new URL(info.url, window.location.href);
                const origin = this.sharePublicOrigin || window.location.origin;
                // Take the origin wholesale rather than assigning protocol/host
                // separately: the URL host setter leaves an existing port in place when
                // the new value carries none, which would yield https://host:8000/...
                info.url = new URL(
                    src.pathname + src.search + src.hash,
                    origin
                ).toString();
            } catch (e) {
                // Keep the server's value rather than risk producing a broken link.
                console.warn('Could not normalize share URL:', e);
            }
            return info;
        },

        /**
         * Drop YAML frontmatter so a suggested link name comes from the prose.
         */
        _bodyWithoutFrontmatter(content) {
            const text = typeof content === 'string' ? content : '';
            const lines = text.split('\n');
            if (lines[0]?.trim() !== '---') return text;
            for (let i = 1; i < lines.length; i++) {
                if (lines[i].trim() === '---') return lines.slice(i + 1).join('\n');
            }
            return text;
        },

        /**
         * Spell text with the ASCII letters a share slug can hold: café -> cafe,
         * straße -> strasse. Case is kept for callers that care about it, and
         * characters with no Latin reading are left in place for them to deal with.
         */
        _toSlugAlphabet(text) {
            return (text || '')
                .replace(SLUG_TRANSLITERATION_RE, (ch) => {
                    const mapped = SLUG_TRANSLITERATIONS[ch.toLowerCase()];
                    if (!mapped) return ch;
                    return ch === ch.toLowerCase() ? mapped : mapped[0].toUpperCase() + mapped.slice(1);
                })
                .normalize('NFKD')
                .replace(/[\u0300-\u036f]/g, '');
        },

        /** Reduce text to the token alphabet the backend accepts. */
        _slugify(text) {
            return this._toSlugAlphabet(text)
                .replace(/[^A-Za-z0-9]+/g, '-')
                .replace(/^-+|-+$/g, '')
                .slice(0, CONFIG.SHARE_SLUG_MAX_LENGTH)
                .replace(/-+$/g, '')
                .toLowerCase();
        },

        /**
         * Propose a link name from the note's opening words, falling back to its
         * filename when those are all markup or a script the URL alphabet can't hold.
         */
        _suggestShareSlug() {
            const body = this._bodyWithoutFrontmatter(this.noteContent);
            const openingWords = (text) => text
                .replace(/^#{1,6}\s+/gm, '')
                .replace(/[*_`~>\[\]()!|]/g, ' ')
                .split(/\s+/)
                .filter(Boolean)
                .slice(0, CONFIG.SHARE_SLUG_WORDS)
                .join(' ');
            // The heading on its own reads best. Reaching into the rest of the body is
            // for notes that open straight into prose, or whose title is a word or two.
            const firstLine = body.split('\n').find(line => line.trim()) || '';
            for (const candidate of [openingWords(firstLine), openingWords(body)]) {
                const slug = this._slugify(candidate);
                if (slug.length >= CONFIG.SHARE_SLUG_MIN_LENGTH) return slug;
            }
            const filename = (this.currentNote || '').split('/').pop().replace(/\.md$/, '');
            return this._slugify(filename);
        },

        /**
         * Keep field and state identical, dropping characters a URL can't carry.
         * Accented letters are spelled out rather than deleted, so typing a name
         * produces what the suggested one would have.
         */
        onShareSlugInput(event) {
            const el = event?.target;
            const cleaned = this._toSlugAlphabet(el ? el.value : this.shareSlug)
                .replace(/\s+/g, '-')
                .replace(/[^A-Za-z0-9_-]/g, '')
                .slice(0, CONFIG.SHARE_SLUG_MAX_LENGTH);
            this.shareSlug = cleaned;
            // Alpine repaints only when the bound value changes, and a rejected
            // keystroke leaves it unchanged, so put the field back by hand.
            if (el && el.value !== cleaned) el.value = cleaned;
            this._scheduleShareSlugCheck();
        },

        onShareRandomLinkToggle() {
            if (this.shareUseRandomLink) {
                this.shareSlugState = '';
                return;
            }
            if (!this.shareSlug) this.shareSlug = this._suggestShareSlug();
            this._scheduleShareSlugCheck();
        },

        _scheduleShareSlugCheck() {
            clearTimeout(this._shareSlugCheckTid);
            const slug = this.shareSlug;
            if (!slug) {
                this.shareSlugState = '';
                return;
            }
            if (slug.length < CONFIG.SHARE_SLUG_MIN_LENGTH) {
                this.shareSlugState = 'too_short';
                return;
            }
            this.shareSlugState = '';
            this._shareSlugCheckTid = setTimeout(
                () => this._checkShareSlug(slug),
                CONFIG.SHARE_SLUG_CHECK_DEBOUNCE
            );
        },

        /**
         * Ask whether a name is free. Advisory only - saving re-checks server-side,
         * so a failed check leaves the field neutral instead of blocking the button.
         */
        async _checkShareSlug(slug) {
            if (!this.storyProjectReady()) return;
            try {
                const params = new URLSearchParams({ slug });
                if (this.currentNote) {
                    params.set('note_path', this.currentNote.replace(/\.md$/, ''));
                }
                const response = await fetch(this.projectApiUrl(`/api/share-slug?${params.toString()}`));
                if (!response.ok) return;
                const data = await response.json();
                if (slug !== this.shareSlug) return;   // A later keystroke owns the field
                this.shareSlugState = data.available ? 'ok' : (data.reason || 'taken');
            } catch (error) {
                console.warn('Could not check share link name:', error);
            }
        },

        /** Full URL for what is currently typed, built the way the server builds it. */
        shareSlugPreviewUrl() {
            if (!this.shareSlug) return '';
            const origin = this.sharePublicOrigin || window.location.origin;
            return `${origin}/share/${this.shareSlug}`;
        },

        _shareSlugMessageFor(state) {
            if (!state) return '';
            if (state === 'ok') return this.t('share.slug_available');
            if (state === 'taken') return this.t('share.slug_taken');
            if (state === 'too_short') {
                return this.t('share.slug_too_short', { min: CONFIG.SHARE_SLUG_MIN_LENGTH });
            }
            if (state === 'too_long') {
                return this.t('share.slug_too_long', { max: CONFIG.SHARE_SLUG_MAX_LENGTH });
            }
            return this.t('share.slug_invalid_chars');
        },

        shareSlugMessage() {
            return this._shareSlugMessageFor(this.shareSlugState);
        },

        shareSlugOk() {
            return this.shareSlugState === 'ok';
        },

        /** A generated link is always fine; a typed one has to pass validation. */
        canSubmitShareLink() {
            if (this.shareUseRandomLink && !this.shareInfo?.shared) return true;
            return this.shareSlug.length >= CONFIG.SHARE_SLUG_MIN_LENGTH
                && !['taken', 'too_short', 'too_long', 'invalid_chars'].includes(this.shareSlugState);
        },

        /** True when the field holds a name the note is not actually shared under. */
        shareSlugChanged() {
            return !!this.shareInfo?.shared && this.shareSlug !== (this.shareInfo.token || '');
        },

        _shareSlugReason(detail) {
            return detail && typeof detail === 'object' && typeof detail.reason === 'string'
                ? detail.reason
                : '';
        },

        _shareErrorText(detail) {
            const reason = this._shareSlugReason(detail);
            if (reason) return this._shareSlugMessageFor(reason);
            return typeof detail === 'string' && detail ? detail : 'Unknown error';
        },

        // Open share modal and fetch current share status
        async openShareModal() {
            if (!this.currentNote || !this.requireProjectForDocumentAction()) return;
            
            clearTimeout(this._shareResetTid);
            // Reset state BEFORE showing modal to prevent flicker
            this.showShareQR = false;
            this.shareInfo = null;
            this.shareLoading = true;
            this.showShareModal = true;
            this.shareUseRandomLink = true;
            this.shareSlug = '';
            this.shareSlugState = '';
            
            try {
                const notePath = this.currentNote.replace('.md', '');
                const encodedPath = notePath.split('/').map(segment => encodeURIComponent(segment)).join('/');
                const response = await fetch(this.projectApiUrl(`/api/share/${encodedPath}`));
                
                if (response.ok) {
                    this.shareInfo = this._localizeShareUrl(await response.json());
                } else {
                    this.shareInfo = { shared: false };
                }
            } catch (error) {
                console.error('Failed to get share status:', error);
                this.shareInfo = { shared: false };
            } finally {
                // An existing link's own name is what the field starts from, so editing
                // it is a rename rather than a fresh choice.
                this.shareSlug = this.shareInfo?.shared ? (this.shareInfo.token || '') : '';
                this.shareLoading = false;
            }
        },
        
        // Create a share link for the current note (with current theme)
        async createShareLink() {
            if (!this.currentNote || !this.requireProjectForDocumentAction()) return;
            
            this.shareLoading = true;
            
            try {
                const notePath = this.currentNote.replace('.md', '');
                const encodedPath = notePath.split('/').map(segment => encodeURIComponent(segment)).join('/');
                const body = { theme: this.currentTheme || 'light' };
                if (!this.shareUseRandomLink && this.shareSlug) body.slug = this.shareSlug;
                const response = await fetch(this.projectApiUrl(`/api/share/${encodedPath}`), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body)
                });
                
                if (response.ok) {
                    this.shareInfo = this._localizeShareUrl(await response.json());
                    this.shareInfo.shared = true;
                    this.shareSlug = this.shareInfo.token || '';
                    this.shareSlugState = '';
                    // Update the shared paths set
                    this._sharedNotePaths.add(this.currentNote);
                    this._syncSharedNotePathsList();
                } else {
                    const error = await response.json();
                    // A rejected name belongs on the field, not only in a toast that
                    // disappears while the dialog is still open.
                    const reason = this._shareSlugReason(error.detail);
                    if (reason) this.shareSlugState = reason;
                    this.toast(this.t('share.error_creating', { error: this._shareErrorText(error.detail) }), { type: 'error' });
                }
            } catch (error) {
                console.error('Failed to create share link:', error);
                this.toast(this.t('share.error_creating', { error: error.message }), { type: 'error' });
            } finally {
                this.shareLoading = false;
            }
        },
        
        /**
         * Move the note to a new link name.
         *
         * A note has one share token, so this is a swap: the previous URL stops
         * resolving the moment the new one starts.
         */
        async updateShareLinkSlug() {
            if (!this.currentNote || !this.requireProjectForDocumentAction() || !this.shareSlugChanged() || !this.canSubmitShareLink()) return;
            
            const ok = await this.confirmModalAsk({
                message: this.t('share.confirm_slug_change'),
                danger: true,
                confirmLabel: this.t('share.update_link'),
            });
            if (!ok) return;
            
            this.shareLoading = true;
            
            try {
                const notePath = this.currentNote.replace('.md', '');
                const encodedPath = notePath.split('/').map(segment => encodeURIComponent(segment)).join('/');
                const response = await fetch(this.projectApiUrl(`/api/share/${encodedPath}`), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        theme: this.shareInfo?.theme || this.currentTheme || 'light',
                        slug: this.shareSlug
                    })
                });
                
                if (response.ok) {
                    this.shareInfo = this._localizeShareUrl(await response.json());
                    this.shareInfo.shared = true;
                    this.shareSlug = this.shareInfo.token || '';
                    this.shareSlugState = '';
                    this.shareLinkCopied = false;
                } else {
                    const error = await response.json();
                    const reason = this._shareSlugReason(error.detail);
                    if (reason) this.shareSlugState = reason;
                    this.toast(this.t('share.error_updating', { error: this._shareErrorText(error.detail) }), { type: 'error' });
                }
            } catch (error) {
                console.error('Failed to update share link:', error);
                this.toast(this.t('share.error_updating', { error: error.message }), { type: 'error' });
            } finally {
                this.shareLoading = false;
            }
        },
        
        // Copy share link to clipboard
        async copyShareLink() {
            if (!this.shareInfo?.url) return;
            
            try {
                await navigator.clipboard.writeText(this.shareInfo.url);
            } catch (error) {
                // Fallback for older browsers
                const textArea = document.createElement('textarea');
                textArea.value = this.shareInfo.url;
                document.body.appendChild(textArea);
                textArea.select();
                document.execCommand('copy');
                document.body.removeChild(textArea);
            }
            
            this.shareLinkCopied = true;
            setTimeout(() => {
                this.shareLinkCopied = false;
            }, 2000);
        },
        
        // Revoke share link
        async revokeShareLink() {
            if (!this.currentNote || !this.requireProjectForDocumentAction()) return;
            
            const ok = await this.confirmModalAsk({
                message: this.t('share.confirm_revoke'),
                danger: false,
                confirmLabel: this.t('common.yes'),
            });
            if (!ok) return;
            
            this.shareLoading = true;
            
            try {
                const notePath = this.currentNote.replace('.md', '');
                const encodedPath = notePath.split('/').map(segment => encodeURIComponent(segment)).join('/');
                const response = await fetch(this.projectApiUrl(`/api/share/${encodedPath}`), {
                    method: 'DELETE'
                });
                
                if (response.ok) {
                    // Update the shared paths set
                    this._sharedNotePaths.delete(this.currentNote);
                    this._syncSharedNotePathsList();
                    // Nothing is left to do here, and dropping back to the "create a
                    // link" step offers to undo what was just confirmed.
                    this.closeShareModal();
                } else {
                    const error = await response.json();
                    this.toast(this.t('share.error_revoking', { error: error.detail || 'Unknown error' }), { type: 'error' });
                }
            } catch (error) {
                console.error('Failed to revoke share link:', error);
                this.toast(this.t('share.error_revoking', { error: error.message }), { type: 'error' });
            } finally {
                this.shareLoading = false;
            }
        },
        
        // Toggle Zen Mode (full immersive writing experience)
        async toggleZenMode() {
            if (!this.zenMode) {
                // Entering Zen Mode
                this.previousViewMode = this.viewMode;
                this.viewMode = 'edit';
                this.mobileSidebarOpen = false;
                this.zenMode = true;
                
                // Request fullscreen
                try {
                    const elem = document.documentElement;
                    if (elem.requestFullscreen) {
                        await elem.requestFullscreen();
                    } else if (elem.webkitRequestFullscreen) {
                        await elem.webkitRequestFullscreen();
                    } else if (elem.msRequestFullscreen) {
                        await elem.msRequestFullscreen();
                    }
                } catch (e) {
                    // Fullscreen not supported or denied, continue anyway
                    console.log('Fullscreen not available:', e);
                }
                
                // Focus editor after transition
                setTimeout(() => {
                    const editor = document.getElementById('note-editor');
                    if (editor) editor.focus();
                }, 300);
            } else {
                // Exiting Zen Mode
                this.zenMode = false;
                this.viewMode = this.previousViewMode;
                
                // Exit fullscreen
                try {
                    if (document.exitFullscreen) {
                        await document.exitFullscreen();
                    } else if (document.webkitExitFullscreen) {
                        await document.webkitExitFullscreen();
                    } else if (document.msExitFullscreen) {
                        await document.msExitFullscreen();
                    }
                } catch (e) {
                    console.log('Exit fullscreen error:', e);
                }
            }
        },
        
        // Homepage folder navigation methods
        goToHomepageFolder(folderPath) {
            this.showGraph = false; // Close graph when navigating
            this.selectedHomepageFolder = folderPath || '';
            
            // Clear editor state to show landing page
            this.currentNote = '';
            this.currentNoteName = '';
            this.noteContent = '';
            this.storyRuleSyncPending = false;
            this.storyRuleCompositionActive = false;
            this.storyRuleSyncPromise = null;
            this.closeMediaViewer();
            this.outline = [];
            this.backlinks = [];
            document.title = this.appName;
            
            // Invalidate cache to force recalculation
            this._homepageCache = {
                folderPath: null,
                notes: null,
                folders: null,
                breadcrumb: null
            };
            
            window.history.pushState({ homepageFolder: folderPath || '' }, '', '/');
        },
        
        // Navigate to homepage root and clear all editor state
        goHome() {
            this.showGraph = false; // Close graph when going home
            this.selectedHomepageFolder = '';
            this.currentNote = '';
            this.currentNoteName = '';
            this.noteContent = '';
            this.closeMediaViewer();
            this.outline = [];
            this.backlinks = [];
            this.mobileSidebarOpen = false;
            document.title = this.appName;
            
            // Clear undo/redo history
            this.undoHistory = [];
            this.redoHistory = [];
            this.hasPendingHistoryChanges = false;
            
            // Invalidate cache to force recalculation
            this._homepageCache = {
                folderPath: null,
                notes: null,
                folders: null,
                breadcrumb: null
            };
            
            window.history.pushState({ homepageFolder: '' }, '', '/');
        },
        
        // Mobile files/home tab - context-aware behavior
        mobileFilesTabClick() {
            if (this.currentNote || this.currentMedia || this.showGraph) {
                // Leaving content lands in the folder the item lives in, not the vault
                // root: this tab is the only way out of a note on mobile, and dropping
                // the user at the root loses their place. Root stays one tap away on
                // the homepage breadcrumb.
                const openPath = this.currentNote || this.currentMedia;
                const parentFolder = openPath
                    ? openPath.split('/').slice(0, -1).join('/')
                    : this.selectedHomepageFolder;
                this.goToHomepageFolder(parentFolder);
                this.mobileSidebarOpen = false;
            } else {
                // On homepage → toggle files sidebar
                this.activePanel = 'files';
                this.mobileSidebarOpen = !this.mobileSidebarOpen;
            }
        },
        
        // ==================== GRAPH VIEW ====================
        
        // Initialize the graph visualization
        async initGraph() {
            if (!this.requireProjectForDocumentAction()) return;
            try {
                await this.ensureVisNetwork();
            } catch (error) {
                this.graphError = error.message || this.t('graph.load_failed');
                return;
            }
            // Check if vis is loaded
            if (typeof vis === 'undefined') {
                console.error('vis-network library not loaded');
                return;
            }
            
            this.graphLoaded = false;
            this.graphError = '';
            
            try {
                // Fetch graph data from API
                const params = new URLSearchParams({
                    view: this.graphView || 'documents',
                    limit: '500'
                });
                if (this.graphQuery.trim()) params.set('q', this.graphQuery.trim());
                if (this.graphTagFilter.trim()) params.set('tag', this.graphTagFilter.trim());
                if (this.graphRoot) {
                    params.set('root', this.graphRoot);
                    params.set('depth', '1');
                }
                const response = await fetch(this.projectApiUrl(`/api/graph?${params.toString()}`));
                const payload = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(payload.detail || this.t('graph.load_failed'));
                const data = payload;
                this.graphData = data;
                
                // Get container
                // Keep the visualization canvas separate from the overlay chrome.
                // vis.Network owns its container and clears/replaces children when
                // it initializes; using #graph-overlay here would remove the mode
                // toolbar and reference inspector on every redraw.
                const container = document.getElementById('graph-canvas') || document.getElementById('graph-overlay');
                if (!container) return;
                
                // Get theme colors (force reflow to ensure CSS is applied)
                document.body.offsetHeight; // Force reflow
                const style = getComputedStyle(document.documentElement);
                
                // Helper to get CSS variable with fallback
                const getCssVar = (name, fallback) => {
                    const value = style.getPropertyValue(name).trim();
                    return value || fallback;
                };
                
                const accentPrimary = getCssVar('--accent-primary', '#7c3aed');
                const accentSecondary = getCssVar('--accent-secondary', '#a78bfa');
                const textPrimary = getCssVar('--text-primary', '#111827');
                const textSecondary = getCssVar('--text-secondary', '#6b7280');
                const bgSecondary = getCssVar('--bg-secondary', '#f3f4f6');
                const borderColor = getCssVar('--border-primary', '#e5e7eb');

                const nodeColors = {
                    note: accentPrimary,
                    folder: getCssVar('--text-tertiary', '#6b7280'),
                    tag: getCssVar('--accent-secondary', '#a78bfa'),
                    chapter: getCssVar('--success', '#16a34a'),
                    entity: getCssVar('--warning', '#d97706'),
                    fact: getCssVar('--info', '#0284c7'),
                    relationship: getCssVar('--accent-danger', '#dc2626'),
                    thread: getCssVar('--accent-secondary', '#7c3aed'),
                    retrieval_hit: getCssVar('--text-secondary', '#64748b')
                };
                const currentGraphNodeId = this.graphSelectedNodeId || (this.graphView === 'documents'
                    ? this.currentNote
                    : (this.currentNote ? `note:${this.currentNote}` : ''));

                // Keep the node shape familiar while using type colors and
                // translated tooltips to make the unified view scannable.
                const nodes = new vis.DataSet(data.nodes.map(n => ({
                    id: n.id,
                    label: this.graphNodeDisplayLabel(n),
                    title: `${this.graphNodeTypeLabel(n.type)} · ${n.label || n.id}`,
                    color: {
                        background: nodeColors[n.type] || accentPrimary,
                        border: nodeColors[n.type] || accentPrimary,
                        highlight: {
                            background: nodeColors[n.type] || accentPrimary,
                            border: textPrimary  // Darker border when selected
                        },
                        hover: {
                            background: accentSecondary,
                            border: nodeColors[n.type] || accentPrimary
                        }
                    },
                    font: {
                        color: textPrimary,
                        size: 12,
                        face: 'system-ui, -apple-system, sans-serif'
                    },
                    borderWidth: currentGraphNodeId === n.id ? 4 : 2,
                    chosen: {
                        node: (values) => {
                            values.size = 22;
                            values.borderWidth = 4;
                            values.borderColor = textPrimary;
                        }
                    }
                })));
                
                // Prepare edges with styling based on type
                const edges = new vis.DataSet(data.edges.map((e, i) => ({
                    id: i,
                    from: e.source,
                    to: e.target,
                    title: this.t('graph.edge_type', { type: e.type }),
                    color: {
                        color: ['wikilink', 'markdown_link', 'backlink'].includes(e.type) ? accentPrimary : borderColor,
                        highlight: accentPrimary,
                        hover: accentSecondary,
                        opacity: 0.8
                    },
                    width: e.type === 'wikilink' ? 2 : 1,
                    smooth: {
                        type: 'continuous',
                        roundness: 0.5
                    },
                    chosen: {
                        edge: (values) => {
                            values.width = 3;
                            values.color = accentPrimary;
                        }
                    }
                })));
                
                // Network options
                const options = {
                    nodes: {
                        shape: 'dot',
                        size: 16,
                        borderWidth: 2,
                        shadow: {
                            enabled: true,
                            color: 'rgba(0,0,0,0.1)',
                            size: 5,
                            x: 2,
                            y: 2
                        }
                    },
                    edges: {
                        arrows: {
                            to: {
                                enabled: true,
                                scaleFactor: 0.5,
                                type: 'arrow'
                            }
                        }
                    },
                    physics: {
                        enabled: true,
                        solver: 'forceAtlas2Based',
                        forceAtlas2Based: {
                            gravitationalConstant: -50,
                            centralGravity: 0.01,
                            springLength: 100,
                            springConstant: 0.08,
                            damping: 0.4,
                            avoidOverlap: 0.5
                        },
                        stabilization: {
                            enabled: true,
                            iterations: 200,
                            updateInterval: 25
                        }
                    },
                    interaction: {
                        hover: true,
                        tooltipDelay: 200,
                        navigationButtons: false,  // Using custom buttons instead
                        keyboard: {
                            enabled: true,
                            bindToWindow: false
                        },
                        zoomView: true,
                        dragView: true
                    },
                    layout: {
                        improvedLayout: true,
                        randomSeed: 42
                    }
                };
                
                // Destroy existing instance if any
                if (this.graphInstance) {
                    this.graphInstance.destroy();
                    this.graphInstance = null;
                }
                
                // Clear container to ensure clean state
                const graphCanvas = container.querySelector('canvas');
                if (graphCanvas) graphCanvas.remove();
                const visElements = container.querySelectorAll('.vis-network, .vis-navigation');
                visElements.forEach(el => el.remove());
                
                // Create the network
                this.graphInstance = new vis.Network(container, { nodes, edges }, options);
                
                // Store reference for callbacks
                const graphRef = this.graphInstance;
                const currentNoteRef = currentGraphNodeId;
                
                // Wait for stabilization
                this.graphInstance.once('stabilizationIterationsDone', () => {
                    graphRef.setOptions({ physics: { enabled: false } });
                    this.graphLoaded = true;

                    // Fit the whole network into the available canvas. In the
                    // reference view, focus the current note so the inspector
                    // and graph tell the same story; the network view should
                    // remain an overview instead of opening zoomed into one node.
                    setTimeout(() => {
                        try {
                            if (!graphRef || !this.showGraph) return;
                            graphRef.fit({
                                padding: 72,
                                animation: {
                                    duration: 350,
                                    easingFunction: 'easeInOutQuad'
                                }
                            });
                            const nodeIds = graphRef.body.data.nodes.getIds();
                            if (currentNoteRef && nodeIds.includes(currentNoteRef)) {
                                graphRef.selectNodes([currentNoteRef]);
                                if (this.graphFocusMode === 'references') {
                                    graphRef.focus(currentNoteRef, {
                                        scale: 1.05,
                                        animation: {
                                            duration: 350,
                                            easingFunction: 'easeInOutQuad'
                                        }
                                    });
                                }
                            }
                        } catch (e) {
                            // Ignore - graph may have been destroyed
                        }
                    }, 150);
                });
                
                // Click event - open the source behind a document/story node.
                this.graphInstance.on('click', (params) => {
                    if (params.nodes.length > 0) {
                        this.selectGraphNode(params.nodes[0]);
                    }
                });
                
                // Double-click event - open note and close graph
                this.graphInstance.on('doubleClick', (params) => {
                    if (params.nodes.length > 0) {
                        this.openGraphNode(params.nodes[0]);
                    }
                });
                
                // Hover event - highlight connections
                this.graphInstance.on('hoverNode', (params) => {
                    const nodeId = params.node;
                    const connectedNodes = this.graphInstance.getConnectedNodes(nodeId);
                    const connectedEdges = this.graphInstance.getConnectedEdges(nodeId);
                    
                    // Dim all nodes except hovered and connected
                    const allNodes = nodes.getIds();
                    const updates = allNodes.map(id => ({
                        id,
                        opacity: (id === nodeId || connectedNodes.includes(id)) ? 1 : 0.2
                    }));
                    nodes.update(updates);
                });
                
                this.graphInstance.on('blurNode', () => {
                    // Reset all nodes to full opacity
                    const allNodes = nodes.getIds();
                    const updates = allNodes.map(id => ({ id, opacity: 1 }));
                    nodes.update(updates);
                });
                
            } catch (error) {
                console.error('Failed to initialize graph:', error);
                this.graphError = error.message || this.t('graph.load_failed');
                this.graphLoaded = true; // Stop loading indicator
            }
        },
        
        // Refresh graph when theme changes
        refreshGraph() {
            if (this.showGraph && this.graphInstance) {
                this.initGraph();
            }
        }
    }
}

// Alpine evaluates the body expression after this external script loads. Keep
// the factory explicit on window so cache/runtime wrappers cannot hide it from
// Alpine's expression scope.
window.noteApp = noteApp;
document.addEventListener('alpine:init', () => {
    Alpine.data('noteApp', () => noteApp());
});
