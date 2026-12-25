'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  PROJECT_GITHUB_URL,
  PROJECT_ISSUES_URL,
  buildApplicationMenuTemplate,
  buildContextMenuTemplate,
} = require('../src/menu');

function flattenItems(template) {
  const items = [];
  for (const entry of template || []) {
    items.push(entry);
    if (Array.isArray(entry.submenu)) items.push(...flattenItems(entry.submenu));
  }
  return items;
}

test('Windows and Linux return null application menu to remove the default English menu bar', () => {
  assert.equal(buildApplicationMenuTemplate({ platform: 'win32', isPackaged: false }), null);
  assert.equal(buildApplicationMenuTemplate({ platform: 'win32', isPackaged: true }), null);
  assert.equal(buildApplicationMenuTemplate({ platform: 'linux', isPackaged: false }), null);
  assert.equal(buildApplicationMenuTemplate({ platform: 'linux', isPackaged: true }), null);
});

test('macOS packaged menu provides Chinese labels, workspace actions, editing roles, and no dev or Electron links', () => {
  const calls = [];
  const template = buildApplicationMenuTemplate({
    platform: 'darwin',
    isPackaged: true,
    appName: 'Yanxu Story',
    actions: {
      switchWorkspace: () => calls.push('switchWorkspace'),
      revealWorkspace: () => calls.push('revealWorkspace'),
      restartServer: () => calls.push('restartServer'),
      openExternal: (url) => calls.push(['openExternal', url]),
    },
  });

  assert.ok(Array.isArray(template));
  assert.deepEqual(
    template.map((entry) => entry.label),
    ['Yanxu Story', '文件', '编辑', '视图', '窗口', '帮助'],
  );

  const items = flattenItems(template);
  const roles = new Set(items.map((item) => item.role).filter(Boolean));
  for (const required of ['about', 'hide', 'hideOthers', 'unhide', 'quit', 'close', 'undo', 'redo', 'cut', 'copy', 'paste', 'pasteAndMatchStyle', 'delete', 'selectAll', 'resetZoom', 'zoomIn', 'zoomOut', 'togglefullscreen', 'minimize', 'zoom', 'front']) {
    assert.ok(roles.has(required), `missing role ${required}`);
  }
  assert.equal(roles.has('toggleDevTools'), false);
  assert.equal(roles.has('reload'), false);
  assert.equal(roles.has('forceReload'), false);
  assert.equal(items.some((item) => /Learn More|Toggle Developer Tools|electronjs\.org/i.test(`${item.label || ''} ${item.href || ''}`)), false);

  const findLabel = (label) => items.find((item) => item.label === label);
  assert.equal(findLabel('切换工作区…').accelerator, 'CmdOrCtrl+Shift+O');
  findLabel('切换工作区…').click();
  findLabel('在访达中显示工作区').click();
  findLabel('重启本地引擎').click();
  findLabel('项目主页').click();
  findLabel('反馈问题与建议').click();

  assert.deepEqual(calls, [
    'switchWorkspace',
    'revealWorkspace',
    'restartServer',
    ['openExternal', PROJECT_GITHUB_URL],
    ['openExternal', PROJECT_ISSUES_URL],
  ]);
});

test('macOS unpackaged menu appends reload and devtools under 视图', () => {
  const template = buildApplicationMenuTemplate({ platform: 'darwin', isPackaged: false });
  const view = template.find((entry) => entry.label === '视图');
  const roles = view.submenu.map((item) => item.role).filter(Boolean);
  assert.ok(roles.includes('reload'));
  assert.ok(roles.includes('toggleDevTools'));
  assert.equal(roles.includes('forceReload'), false);
});

test('context menu handles spell suggestions, editable fields, selection-only, and empty areas', () => {
  const replacements = [];
  const webContents = { replaceMisspelling: (word) => replacements.push(word) };

  const spellMenu = buildContextMenuTemplate(
    {
      isEditable: true,
      misspelledWord: 'teh',
      dictionarySuggestions: ['the', 'tea', 'ten', 'tie', 'toe', 'extra'],
      editFlags: { canUndo: true, canRedo: false, canCut: true, canCopy: true, canPaste: true, canSelectAll: true },
    },
    { webContents },
  );
  const suggestionLabels = spellMenu.slice(0, 6).map((item) => item.label).filter(Boolean);
  assert.deepEqual(suggestionLabels, ['the', 'tea', 'ten', 'tie', 'toe']);
  assert.equal(spellMenu[5].type, 'separator');
  spellMenu[0].click();
  assert.deepEqual(replacements, ['the']);
  const undoItem = spellMenu.find((item) => item.role === 'undo');
  const redoItem = spellMenu.find((item) => item.role === 'redo');
  assert.equal(undoItem.enabled, true);
  assert.equal(redoItem.enabled, false);

  const selectionMenu = buildContextMenuTemplate({ isEditable: false, selectionText: ' 选中文本 ' });
  assert.deepEqual(selectionMenu.map((item) => item.role), ['copy']);

  const blankMenu = buildContextMenuTemplate({ isEditable: false, selectionText: '   ' });
  assert.deepEqual(blankMenu, []);
});
