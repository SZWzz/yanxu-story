'use strict';

/**
 * Pure menu template builders for the Yanxu Story desktop shell.
 *
 * Kept free of Electron imports so `node:test` can verify platform branches,
 * keyboard editing roles, and packaged-build restrictions directly.
 */

const PROJECT_GITHUB_URL = 'https://github.com/SZWzz/yanxu-story';
const PROJECT_ISSUES_URL = 'https://github.com/SZWzz/yanxu-story/issues';

function buildApplicationMenuTemplate(options = {}) {
  const {
    platform = process.platform,
    isPackaged = false,
    appName = 'Yanxu Story',
    actions = {},
  } = options;

  // Windows and Linux omit the top menu bar entirely; zoom/navigation remain in
  // the web workspace so packaged builds do not expose Electron defaults.
  if (platform !== 'darwin') return null;

  const invoke = (name, ...args) => () => {
    const fn = actions[name];
    if (typeof fn === 'function') return fn(...args);
    return undefined;
  };

  const viewSubmenu = [
    { role: 'resetZoom', label: '实际大小' },
    { role: 'zoomIn', label: '放大' },
    { role: 'zoomOut', label: '缩小' },
    { type: 'separator' },
    { role: 'togglefullscreen', label: '进入全屏' },
  ];

  if (!isPackaged) {
    viewSubmenu.push(
      { type: 'separator' },
      { role: 'reload', label: '重新加载' },
      { role: 'toggleDevTools', label: '开发者工具' },
    );
  }

  return [
    {
      label: appName || 'Yanxu Story',
      submenu: [
        { role: 'about', label: '关于砚叙' },
        { type: 'separator' },
        { role: 'hide', label: '隐藏砚叙' },
        { role: 'hideOthers', label: '隐藏其他' },
        { role: 'unhide', label: '全部显示' },
        { type: 'separator' },
        { role: 'quit', label: '退出砚叙' },
      ],
    },
    {
      label: '文件',
      submenu: [
        {
          label: '切换工作区…',
          accelerator: 'CmdOrCtrl+Shift+O',
          click: invoke('switchWorkspace'),
        },
        {
          label: '在访达中显示工作区',
          click: invoke('revealWorkspace'),
        },
        {
          label: '重启本地引擎',
          click: invoke('restartServer'),
        },
        { type: 'separator' },
        { role: 'close', label: '关闭窗口' },
      ],
    },
    {
      label: '编辑',
      submenu: [
        { role: 'undo', label: '撤销' },
        { role: 'redo', label: '重做' },
        { type: 'separator' },
        { role: 'cut', label: '剪切' },
        { role: 'copy', label: '复制' },
        { role: 'paste', label: '粘贴' },
        { role: 'pasteAndMatchStyle', label: '粘贴并匹配样式' },
        { role: 'delete', label: '删除' },
        { role: 'selectAll', label: '全选' },
      ],
    },
    {
      label: '视图',
      submenu: viewSubmenu,
    },
    {
      label: '窗口',
      submenu: [
        { role: 'minimize', label: '最小化' },
        { role: 'zoom', label: '缩放' },
        { type: 'separator' },
        { role: 'front', label: '前置全部窗口' },
      ],
    },
    {
      label: '帮助',
      submenu: [
        {
          label: '项目主页',
          click: invoke('openExternal', PROJECT_GITHUB_URL),
        },
        {
          label: '反馈问题与建议',
          click: invoke('openExternal', PROJECT_ISSUES_URL),
        },
      ],
    },
  ];
}

function buildContextMenuTemplate(params = {}, options = {}) {
  const { webContents = null } = options;
  const editFlags = params.editFlags || {};
  const selectionText = String(params.selectionText || '').trim();

  if (params.isEditable) {
    const template = [];
    const suggestions = Array.isArray(params.dictionarySuggestions)
      ? params.dictionarySuggestions.slice(0, 5)
      : [];
    if (suggestions.length > 0 && params.misspelledWord) {
      for (const suggestion of suggestions) {
        template.push({
          label: suggestion,
          click: () => {
            if (webContents && typeof webContents.replaceMisspelling === 'function') {
              webContents.replaceMisspelling(suggestion);
            }
          },
        });
      }
      template.push({ type: 'separator' });
    }
    template.push(
      { role: 'undo', label: '撤销', enabled: editFlags.canUndo !== false },
      { role: 'redo', label: '重做', enabled: editFlags.canRedo !== false },
      { type: 'separator' },
      { role: 'cut', label: '剪切', enabled: editFlags.canCut !== false },
      { role: 'copy', label: '复制', enabled: editFlags.canCopy !== false },
      { role: 'paste', label: '粘贴', enabled: editFlags.canPaste !== false },
      { role: 'selectAll', label: '全选', enabled: editFlags.canSelectAll !== false },
    );
    return template;
  }

  if (selectionText) {
    return [{ role: 'copy', label: '复制' }];
  }

  return [];
}

module.exports = {
  PROJECT_GITHUB_URL,
  PROJECT_ISSUES_URL,
  buildApplicationMenuTemplate,
  buildContextMenuTemplate,
};
