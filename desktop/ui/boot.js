'use strict';

/**
 * Boot window renderer.
 *
 * It has one job: show exactly what the main process says. Every branch is a
 * named phase — a silent spinner that turns into a blank workspace is the one
 * outcome this page exists to prevent.
 */

const api = window.yanxuDesktop;
const nodes = {
  shell: document.querySelector('[data-role="shell"]'),
  panel: document.querySelector('[data-role="panel"]'),
  title: document.querySelector('[data-role="title"]'),
  lede: document.querySelector('[data-role="lede"]'),
  path: document.querySelector('[data-role="path"]'),
  pathValue: document.querySelector('[data-role="path-value"]'),
  notice: document.querySelector('[data-role="notice"]'),
  detail: document.querySelector('[data-role="detail"]'),
  actions: document.querySelector('[data-role="actions"]'),
  footnote: document.querySelector('[data-role="footnote"]'),
  quit: document.querySelector('[data-action="quit"]'),
};

function button(label, action, tone) {
  const element = document.createElement('button');
  element.type = 'button';
  element.textContent = label;
  if (tone) element.dataset.tone = tone;
  element.addEventListener('click', async () => {
    if (!api) return;
    element.disabled = true;
    try {
      await action();
    } finally {
      element.disabled = false;
    }
  });
  return element;
}

function setActions(entries) {
  nodes.actions.replaceChildren(
    ...entries.map(({ label, action, tone }) =>
      button(label, () => api && action(api), tone),
    ),
  );
}

function showPath(value) {
  nodes.path.hidden = !value;
  nodes.pathValue.textContent = value || '';
}

function setPhase(phase) {
  nodes.shell.dataset.phase = phase;
  nodes.panel.setAttribute('aria-busy', String(phase === 'booting' || phase === 'starting'));
}

function render(status) {
  const phase = status && status.phase ? status.phase : 'booting';
  setPhase(api ? phase : 'unavailable');
  nodes.footnote.textContent = '';
  showPath('');
  nodes.notice.hidden = !status || !status.notice;
  nodes.notice.textContent = (status && status.notice) || '';
  nodes.detail.hidden = true;
  nodes.detail.textContent = '';

  if (!api) {
    nodes.title.textContent = '这个页面只在桌面版里打开';
    nodes.lede.textContent = '浏览器版请直接访问本地服务地址。';
    setActions([]);
    return;
  }

  if (phase === 'first-run') {
    nodes.title.textContent = '先确认工作区位置';
    nodes.lede.textContent =
      '项目和文稿都保存在你选择的文件夹里。先选好位置，再开始写作。';
    showPath(status.defaultWorkspaceRoot);
    setActions([
      {
        label: '使用这个位置',
        tone: 'primary',
        action: (desktop) => desktop.confirmDefaultWorkspace(),
      },
      {
        label: '选择其他文件夹…',
        action: (desktop) => desktop.chooseWorkspace(),
      },
    ]);
    nodes.footnote.textContent = '选择已有工作区时会直接打开原项目，不会清空或覆盖。';
    return;
  }

  if (phase === 'starting' || phase === 'booting') {
    nodes.title.textContent = '正在打开工作区…';
    nodes.lede.textContent = '正在准备本地写作环境，请稍候。';
    setActions([]);
    return;
  }

  if (phase === 'stopping') {
    nodes.title.textContent = '正在关闭工作区…';
    nodes.lede.textContent = '如果有正在进行的写入，会先等它结束。';
    showPath(status.workspaceRoot);
    setActions([]);
    return;
  }

  if (phase === 'error') {
    const error = status.error || {};
    nodes.title.textContent = '工作区没有启动';
    nodes.lede.textContent = error.message || '本地引擎启动失败。';
    showPath(status.workspaceRoot || status.defaultWorkspaceRoot);
    if (error.detail) {
      nodes.detail.hidden = false;
      nodes.detail.textContent = error.detail;
    }
    const actions = [{ label: '重试', tone: 'primary', action: (desktop) => desktop.retryBoot() }];
    if (error.code === 'sidecar-exited' || String(error.code || '').startsWith('sidecar-')) {
      actions.push({ label: '重启本地引擎', action: (desktop) => desktop.restartServer() });
    }
    actions.push({ label: '选择其他工作区…', action: (desktop) => desktop.switchWorkspace() });
    setActions(actions);
    nodes.footnote.textContent = '可以重试，或选择其他工作区。';
    return;
  }

  nodes.title.textContent = '工作区已就绪';
  nodes.lede.textContent = '正在打开工作区…';
  showPath(status.workspaceRoot);
  setActions([]);
}

async function boot() {
  if (!api) {
    render({ phase: 'booting' });
    return;
  }
  try {
    const status = await api.getStatus();
    render(status);
  } catch (error) {
    setPhase('error');
    showPath('');
    nodes.notice.hidden = true;
    nodes.footnote.textContent = '';
    nodes.title.textContent = '无法连接桌面工作区';
    nodes.lede.textContent = '桌面连接未建立，请重试，或退出后重新打开。';
    nodes.detail.hidden = false;
    nodes.detail.textContent = String((error && error.message) || error);
    setActions([
      { label: '重新连接', tone: 'primary', action: () => boot() },
    ]);
  }
}

nodes.quit.addEventListener('click', () => { if (api) api.quit(); });
if (api) api.onStatus(render);
boot();
