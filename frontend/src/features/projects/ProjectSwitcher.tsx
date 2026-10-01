import { useCallback, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  claimProject,
  createProject,
  deleteProject,
  fetchProjectCatalog,
  type ProjectCatalog,
  type ProjectSummary,
  type UnclaimedProject,
} from '../../services/projects';

/**
 * 项目入口三件套，照 Figma 附录 A 的 007 / 008 / 009：
 *   007 项目切换器（有命名项目 / 只有未命名项目 两种状态）
 *   008 新建项目弹窗（项目 ID 的三态：可用 / 已被占用 / 会接手未命名项目）
 *   009 删除项目确认（含“删不掉”的两种，以及输入名字的二次确认）
 *
 * 三条界线：
 * 1. 两个数字（对话数 / 文稿数）来自服务端目录，不拿当前分页条数凑；
 * 2. 「未命名项目」只能“认领”或“命名”，**不能删** —— 它是服务端启动时落脚的地方；
 * 3. 删除要作者把项目名打一遍才算确认：这不是装饰，服务端也要求 `confirm=true`。
 */

const ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

type Load =
  | { kind: 'loading' }
  | { kind: 'ready'; catalog: ProjectCatalog }
  | { kind: 'failed'; message: string };

/** 「N 个对话 · M 份文稿」：目录里那一行的副标题。 */
function countsLabel(row: { conversations: number; documents: number }) {
  return `${row.conversations} 个对话 · ${row.documents} 份文稿`;
}

export function ProjectSwitcher({
  currentProjectId,
  onClose,
  onSwitched,
  onChanged,
}: {
  currentProjectId: string;
  onClose: () => void;
  /** 选中另一个项目：由外层（App）接住，因为所有请求都显式带 project_id。 */
  onSwitched: (projectId: string) => void;
  /** 目录变了（新建/认领/删除）—— 外层据此重读计数与任务列表。 */
  onChanged: () => void;
}) {
  const [state, setState] = useState<Load>({ kind: 'loading' });
  const [panel, setPanel] = useState<'list' | 'new'>('list');
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setState({ kind: 'loading' });
    const result = await fetchProjectCatalog();
    if (result.kind === 'ok') setState({ kind: 'ready', catalog: result.catalog });
    else if (result.kind === 'unauthorized') setState({ kind: 'failed', message: '需要登录。' });
    else setState({ kind: 'failed', message: result.detail });
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const catalog = state.kind === 'ready' ? state.catalog : null;
  const named = catalog?.projects ?? [];
  const unclaimed = catalog?.unclaimed ?? [];

  const refresh = useCallback(async () => {
    await load();
    onChanged();
  }, [load, onChanged]);

  return (
    <section
      role="dialog"
      aria-modal="true"
      aria-label="项目切换器"
      data-testid="project-switcher"
      className="flex max-h-[min(560px,86dvh)] w-full max-w-[560px] flex-col gap-3 overflow-hidden rounded-window bg-surface p-4 text-[13px] shadow-overlay"
    >
      <header className="flex items-center gap-2">
        <h2 className="text-[15px] font-semibold">项目</h2>
        <span className="text-[12px] text-ink-3">每个项目有自己的文稿、故事资料和对话</span>
        <Button className="ml-auto" size="sm" variant="ghost" onClick={onClose}>
          关闭
        </Button>
      </header>

      {notice ? (
        <p role="status" data-testid="project-notice" className="text-[12px] text-ink-2">
          {notice}
        </p>
      ) : null}

      {state.kind === 'loading' ? <p role="status" className="text-[12px] text-ink-3">正在读取项目…</p> : null}
      {state.kind === 'failed' ? <p role="alert" className="text-[12px] text-red">项目读不到：{state.message}</p> : null}

      {catalog && panel === 'list' ? (
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">
          {named.length === 0 ? (
            <div className="rounded-lg border border-line bg-inset p-3">
              <p className="text-[13px] font-medium">还没有项目</p>
              <p className="mt-1 text-[12px] text-ink-2">
                你现在写的对话和文稿都属于下面这个还没命名的项目。给它起个名字，或者新建一个。
              </p>
            </div>
          ) : (
            <ul aria-label="已有项目" className="flex flex-col gap-1">
              {named.map((project) => {
                const current = project.id === currentProjectId;
                return (
                  <li key={project.id} className="flex items-center gap-2 rounded-lg border border-line bg-surface px-2 py-2">
                    <span aria-hidden className="grid size-5 shrink-0 place-items-center rounded-[6px] bg-accent-tint text-[11px] text-accent-ink">
                      {[...project.name.trim()][0] ?? '·'}
                    </span>
                    <button
                      type="button"
                      onClick={() => onSwitched(project.id)}
                      aria-current={current ? 'true' : undefined}
                      className="min-w-0 flex-1 text-left"
                    >
                      <span className="block truncate text-[13px]">
                        {project.name}
                        {current ? <span className="ml-1 text-[11px] text-ink-3">（当前）</span> : null}
                      </span>
                      <span className="block truncate text-[11px] text-ink-3">{countsLabel(project)}</span>
                    </button>
                    <Button
                      size="xs"
                      variant="quiet"
                      onClick={() => setDeleting(project)}
                      aria-label={`删除项目 ${project.name}`}
                    >
                      删除
                    </Button>
                  </li>
                );
              })}
            </ul>
          )}

          {unclaimed.length > 0 ? (
            <div className="rounded-lg border border-line bg-inset p-3" data-testid="unclaimed-projects">
              <p className="text-[12px] font-medium text-ink-2">可恢复的项目</p>
              {unclaimed.map((row) => (
                <UnclaimedRow
                  key={row.id}
                  row={row}
                  current={row.id === currentProjectId}
                  onChanged={refresh}
                  onNotice={setNotice}
                />
              ))}
            </div>
          ) : null}

          <div className="flex items-center gap-2">
            <Button size="sm" onClick={() => setPanel('new')}>
              新建项目
            </Button>
          </div>
        </div>
      ) : null}

      {catalog && panel === 'new' ? (
        <NewProjectPanel
          catalog={catalog}
          onCancel={() => setPanel('list')}
          onCreated={async (project) => {
            setPanel('list');
            setNotice(`已创建「${project.name}」；切过去才算换项目。`);
            await refresh();
          }}
        />
      ) : null}

      {deleting ? (
        <DeleteProjectPanel
          project={deleting}
          onCancel={() => setDeleting(null)}
          onDeleted={async (name) => {
            setDeleting(null);
            setNotice(`已删除「${name}」。`);
            await refresh();
          }}
        />
      ) : null}
    </section>
  );
}

function UnclaimedRow({
  row,
  current,
  onChanged,
  onNotice,
}: {
  row: UnclaimedProject;
  current: boolean;
  onChanged: () => Promise<void>;
  onNotice: (text: string | null) => void;
}) {
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);

  const claim = async () => {
    setBusy(true);
    const result = await claimProject(row.id, { name });
    setBusy(false);
    if (result.kind === 'ok') {
      onNotice(`已认领「${result.project.name}」。`);
      await onChanged();
      return;
    }
    onNotice(result.kind === 'refused' ? `认领没有被收下：${result.message}` : '认领没有送达。');
  };

  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px]" data-testid={`unclaimed-${row.id}`}>
      <span aria-hidden className="grid size-5 place-items-center rounded-[6px] bg-hover-2 text-[11px] text-ink-2">?</span>
      <span className="font-medium">{row.id}</span>
      <span className="text-ink-3">
        检测到 {countsLabel(row)}
        {current ? '，还没有名字' : ''}
      </span>
      <label className="ml-auto flex items-center gap-1">
        <span className="sr-only">给它起个名字</span>
        <input
          aria-label={`认领 ${row.id}：项目名称`}
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="项目名称"
          className="h-7 w-40 rounded-control border border-line bg-field px-2 text-[12px] text-ink"
        />
      </label>
      <Button size="xs" disabled={busy || name.trim() === ''} onClick={() => void claim()}>
        认领
      </Button>
    </div>
  );
}

function NewProjectPanel({
  catalog,
  onCancel,
  onCreated,
}: {
  catalog: ProjectCatalog;
  onCancel: () => void;
  onCreated: (project: ProjectSummary) => Promise<void>;
}) {
  const [name, setName] = useState('');
  const [projectId, setProjectId] = useState('');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  const taken = catalog.projects.some((row) => row.id === projectId);
  const claims = catalog.unclaimed.find((row) => row.id === projectId) ?? null;
  const shapeOk = ID_PATTERN.test(projectId);
  const idState = projectId === ''
    ? 'empty'
    : !shapeOk
      ? 'invalid'
      : taken
        ? 'taken'
        : claims
          ? 'claims-unclaimed'
          : 'available';

  const submit = async () => {
    setBusy(true);
    setRefusal(null);
    const result = await createProject({ projectId, name, description });
    setBusy(false);
    if (result.kind === 'ok') {
      await onCreated(result.project);
      return;
    }
    setRefusal(result.kind === 'refused' ? result.message : '创建没有送达。');
  };

  return (
    <form
      aria-label="新建项目"
      data-testid="new-project"
      className="min-h-0 flex-1 space-y-3 overflow-y-auto"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <p className="text-[12px] text-ink-2">新项目有自己的文稿目录、故事资料和对话，和当前项目完全分开。</p>
      <label className="block text-[12px] text-ink-2">
        项目名称
        <input
          aria-label="项目名称"
          value={name}
          onChange={(event) => setName(event.target.value)}
          className="mt-1 h-8 w-full rounded-control border border-line bg-field px-2 text-[13px] text-ink"
        />
      </label>
      <label className="block text-[12px] text-ink-2">
        项目 ID
        <input
          aria-label="项目 ID"
          value={projectId}
          onChange={(event) => setProjectId(event.target.value)}
          className="mt-1 h-8 w-full rounded-control border border-line bg-field px-2 font-mono text-[13px] text-ink"
        />
      </label>
      <p role="status" data-testid="project-id-state" className="text-[12px]">
        {idState === 'empty' ? <span className="text-ink-3">字母或数字开头，只能用字母、数字、. _ -，最多 64 个字符。</span> : null}
        {idState === 'invalid' ? <span className="text-red">这个 ID 不合规：字母或数字开头，只能用字母、数字、. _ -，最多 64 个字符。</span> : null}
        {idState === 'available' ? <span className="text-green">可用</span> : null}
        {idState === 'taken' ? (
          <span className="text-red">
            已被占用：已经有一个项目用「{projectId}」这个 ID 了。换一个，或者先删掉那一个。
          </span>
        ) : null}
        {idState === 'claims-unclaimed' ? (
          <span className="text-orange">
            会接手未命名项目：{projectId} 是一个还没命名的项目，里面的 {countsLabel(claims!)}会保留，只是换个名字。
          </span>
        ) : null}
      </p>
      <label className="block text-[12px] text-ink-2">
        项目说明（可选）
        <input
          aria-label="项目说明"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          className="mt-1 h-8 w-full rounded-control border border-line bg-field px-2 text-[13px] text-ink"
        />
      </label>
      {refusal ? <p role="alert" className="text-[12px] text-red">没有被收下：{refusal}</p> : null}
      <div className="flex items-center gap-2 border-t border-line pt-3">
        <Button type="submit" size="sm" disabled={busy || name.trim() === '' || projectId.trim() === '' || idState === 'taken' || idState === 'invalid'}>
          {busy ? '正在创建…' : '创建项目'}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          取消
        </Button>
      </div>
    </form>
  );
}

function DeleteProjectPanel({
  project,
  onCancel,
  onDeleted,
}: {
  project: ProjectSummary;
  onCancel: () => void;
  onDeleted: (name: string) => Promise<void>;
}) {
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  const remove = async () => {
    setBusy(true);
    setRefusal(null);
    const result = await deleteProject(project.id);
    setBusy(false);
    if (result.kind === 'ok') {
      await onDeleted(project.name);
      return;
    }
    setRefusal(result.kind === 'refused' ? result.message : '删除没有送达；磁盘上的文件没有被带走。');
  };

  return (
    <div role="alertdialog" aria-label="删除项目确认" data-testid="delete-project" className="min-h-0 flex-1 space-y-3 overflow-y-auto">
      <p className="text-[14px] font-medium">删除项目？</p>
      <p className="text-[12px]">
        <span className="font-medium">{project.name}</span>
        <span className="text-ink-3"> · {countsLabel(project)}</span>
      </p>
      <p className="text-[12px] text-ink-2">
        这个项目在磁盘上的文稿文件、回收区、交付件，以及全部 Story 数据都会删除。
      </p>
      <p className="text-[12px] text-ink-2">不能撤销，也没有回收站。要保留就先导出这个项目。</p>
      <label className="block text-[12px] text-ink-2">
        输入项目名称以确认
        <input
          aria-label="输入项目名称以确认"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          className="mt-1 h-8 w-full rounded-control border border-line bg-field px-2 text-[13px] text-ink"
        />
      </label>
      {refusal ? <p role="alert" className="text-[12px] text-red">没有删掉：{refusal}</p> : null}
      <div className="flex items-center gap-2 border-t border-line pt-3">
        <Button size="sm" variant="secondary" onClick={onCancel}>
          取消
        </Button>
        <Button size="sm" disabled={busy || typed !== project.name} onClick={() => void remove()}>
          {busy ? '正在删除…' : '删除项目'}
        </Button>
      </div>
    </div>
  );
}
