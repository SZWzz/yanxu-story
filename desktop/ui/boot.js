'use strict';

// The renderer shows the main process's real phases. Elapsed time measures only
// waiting on this page; it never implies engine progress or a successful start.
const api = window.yanxuDesktop;
if (document.documentElement) {
  document.documentElement.dataset.platform = api?.platform || '';
}
const nodes = {
  shell: document.querySelector('[data-role="shell"]'),
  panel: document.querySelector('[data-role="panel"]'),
  title: document.querySelector('[data-role="title"]'),
  lede: document.querySelector('[data-role="lede"]'),
  wait: document.querySelector('[data-role="wait"]'),
  elapsed: document.querySelector('[data-role="elapsed"]'),
  path: document.querySelector('[data-role="path"]'),
  pathValue: document.querySelector('[data-role="path-value"]'),
  notice: document.querySelector('[data-role="notice"]'),
  diagnostics: document.querySelector('[data-role="diagnostics"]'),
  detail: document.querySelector('[data-role="detail"]'),
  actions: document.querySelector('[data-role="actions"]'),
  footnote: document.querySelector('[data-role="footnote"]'),
  quit: document.querySelector('[data-action="quit"]'),
};
let waitStarted = null;
let waitTimer = null;
let statusRevision = 0;
let lastStatus = {};
const now = () => typeof performance === 'undefined' ? Date.now() : performance.now();

function updateWait() {
  const seconds = waitStarted === null ? 0 : Math.max(0, Math.floor((now() - waitStarted) / 1000));
  nodes.wait.hidden = seconds < 8;
  nodes.elapsed.textContent = seconds >= 8 ? `已等待 ${seconds} 秒` : '';
  const busy = ['booting', 'starting'].includes(nodes.shell.dataset.phase);
  nodes.panel.hidden = busy && seconds < 8 && !lastStatus.notice;
}

function setPhase(phase) {
  nodes.shell.dataset.phase = phase;
  const busy = phase === 'booting' || phase === 'starting';
  nodes.panel.setAttribute('aria-busy', String(busy));
  nodes.shell.setAttribute('aria-busy', String(busy));
  nodes.shell.setAttribute('aria-label', busy ? '砚叙正在启动' : '砚叙');
  if (busy && waitStarted === null) {
    waitStarted = now();
    waitTimer = setInterval(updateWait, 1000);
  } else if (!busy) {
    if (waitTimer !== null) clearInterval(waitTimer);
    waitTimer = null;
    waitStarted = null;
  }
  updateWait();
}

function showDiagnostic(text) {
  const changed = nodes.detail.textContent !== text;
  nodes.diagnostics.hidden = !text;
  if (changed || !text) nodes.diagnostics.open = false;
  nodes.detail.textContent = text;
}

function commandFailed(error) {
  render({ ...lastStatus, phase: 'error', error: { message: '操作未能完成，请重试。', detail: String(error && error.message || error) } });
}

function button(label, action, tone) {
  const element = document.createElement('button');
  element.type = 'button';
  element.textContent = label;
  if (tone) element.dataset.tone = tone;
  element.addEventListener('click', async () => {
    if (!api) return;
    const revision = statusRevision;
    element.disabled = true;
    try { await action(); }
    catch (error) { if (revision === statusRevision) commandFailed(error); }
    finally { element.disabled = false; }
  });
  return element;
}

function setActions(entries) {
  nodes.actions.replaceChildren(...entries.map(({ label, action, tone }) => button(label, () => api && action(api), tone)));
}

function showPath(value) {
  nodes.path.hidden = !value;
  nodes.pathValue.textContent = value || '';
}

function render(status) {
  statusRevision++;
  lastStatus = status || {};
  const phase = lastStatus.phase || 'booting';
  if (lastStatus.theme) window.applyBootTheme?.(lastStatus.theme);
  setPhase(api ? phase : 'unavailable');
  nodes.footnote.textContent = '';
  showPath('');
  nodes.notice.hidden = !lastStatus.notice;
  nodes.notice.textContent = lastStatus.notice || '';
  showDiagnostic(phase === 'error' ? String(lastStatus.error?.detail || '') : '');

  if (!api) {
    nodes.title.textContent = '这个页面只在桌面版里打开';
    nodes.lede.textContent = '浏览器版请直接访问本地服务地址。';
    nodes.quit.hidden = true;
    setActions([]);
    return;
  }
  if (phase === 'first-run') {
    nodes.title.textContent = '为作品选一个位置';
    nodes.lede.textContent = '文稿和资料都会保存在这里。之后可以从设置中切换工作区。';
    showPath(lastStatus.defaultWorkspaceRoot);
    setActions([
      { label: '使用这个位置', tone: 'primary', action: desktop => desktop.confirmDefaultWorkspace() },
      { label: '选择其他文件夹…', action: desktop => desktop.chooseWorkspace() },
    ]);
    nodes.footnote.textContent = '选择已有工作区会打开原项目，已有文件会保留。';
    return;
  }
  if (phase === 'starting' || phase === 'booting') {
    nodes.title.textContent = '正在打开工作区…';
    nodes.lede.textContent = phase === 'starting' ? '正在启动本地写作服务' : '正在准备写作环境';
    setActions([]);
    return;
  }
  if (phase === 'stopping') {
    nodes.title.textContent = '正在关闭工作区…';
    nodes.lede.textContent = '正在等待本地服务安全退出。';
    showPath(lastStatus.workspaceRoot);
    setActions([]);
    return;
  }
  if (phase === 'error') {
    const error = lastStatus.error || {};
    nodes.title.textContent = '工作区没有启动';
    nodes.lede.textContent = error.message || '本地写作服务启动失败。';
    showPath(lastStatus.workspaceRoot || lastStatus.defaultWorkspaceRoot);
    const actions = [{ label: '重试', tone: 'primary', action: desktop => desktop.retryBoot() }];
    if (error.code === 'sidecar-exited' || String(error.code || '').startsWith('sidecar-')) {
      actions.push({ label: '重启本地引擎', action: desktop => desktop.restartServer() });
    }
    actions.push({ label: '选择其他工作区…', action: desktop => desktop.switchWorkspace() });
    setActions(actions);
    nodes.footnote.textContent = '可以重试，或选择其他工作区。';
    return;
  }
  nodes.title.textContent = '工作区已就绪';
  nodes.lede.textContent = '正在进入写作';
  setActions([]);
}

async function boot() {
  if (!api) { render({ phase: 'booting' }); return; }
  const revision = statusRevision;
  setPhase('booting');
  try {
    const status = await api.getStatus();
    if (revision === statusRevision) render(status);
  } catch (error) {
    if (revision !== statusRevision) return;
    setPhase('error');
    showPath('');
    nodes.notice.hidden = true;
    nodes.footnote.textContent = '';
    nodes.title.textContent = '无法连接桌面工作区';
    nodes.lede.textContent = '桌面连接未建立，可以重新连接，或退出后重新打开。';
    showDiagnostic(String(error && error.message || error));
    setActions([{ label: '重新连接', tone: 'primary', action: () => boot() }]);
  }
}

nodes.quit.addEventListener('click', async () => {
  if (api) {
    try { await api.quit(); } catch (error) { commandFailed(error); }
  }
});
if (api) api.onStatus(render);
boot();
