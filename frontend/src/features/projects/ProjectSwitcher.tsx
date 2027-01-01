import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useState } from 'react';
import { AlertDialog, Description, Form, Label, ListBox, Modal } from '@heroui/react';
import { Xmark } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { createProjectBackup } from '../../services/backups';
import { checkProjectWrite } from './checkProjectWrite';
import {
  claimProject,
  createProject,
  deleteProject,
  fetchProjectCatalog,
  invalidateProjectCatalog,
  type ProjectCatalog,
  type ProjectSummary,
  type UnclaimedProject,
} from '../../services/projects';

import './project-switcher.css';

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
  onOpenSetup,
}: {
  currentProjectId: string;
  onClose: () => void;
  /** 选中另一个项目：由外层（App）接住，因为所有请求都显式带 project_id。 */
  onSwitched: (projectId: string) => void;
  /** 目录变了（新建/认领/删除）—— 外层据此重读计数与任务列表。 */
  onChanged: () => void;
  onOpenSetup?: () => void;
}) {
  const [state, setState] = useState<Load>({ kind: 'loading' });
  const [panel, setPanel] = useState<'list' | 'new'>('list');
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [createdProject, setCreatedProject] = useState<ProjectSummary | null>(null);
  const [selectedProjectId, setSelectedProjectId] = useState(currentProjectId);

  useEffect(() => {
    setSelectedProjectId(currentProjectId);
  }, [currentProjectId]);

  const load = useCallback(async () => {
    setState({ kind: 'loading' });
    const result = await fetchProjectCatalog();
    if (result.kind === 'ok') setState({ kind: 'ready', catalog: result.catalog });
    else if (result.kind === 'unauthorized') setState({ kind: 'failed', message: '需要登录。' });
    else setState({ kind: 'failed', message: authorErrorDetail(result.detail) });
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const catalog = state.kind === 'ready' ? state.catalog : null;
  const named = catalog?.projects ?? [];
  const unclaimed = catalog?.unclaimed ?? [];
  const selectedProject = named.find((project) => project.id === selectedProjectId) ?? null;

  /**
   * 写之后的重读（2026-11-23 第三轮审计 P3）。
   *
   * `load` 是**读**入口（挂载时也调），不能在里面作废去重窗口 —— 那等于每次读都作废。
   * 只有新建/认领/删除之后才作废，否则列表里看不到刚建的项目。
   */
  const refresh = useCallback(async () => {
    invalidateProjectCatalog();
    await load();
    onChanged();
  }, [load, onChanged]);

  return (
    <Modal.Backdrop
      isOpen
      isDismissable
      onOpenChange={(open) => { if (!open) onClose(); }}
      className="project-switcher-backdrop"
    >
      <Modal.Container placement="top" scroll="inside">
        <Modal.Dialog
          aria-label="项目切换器"
          data-testid="project-switcher"
          className="flex max-h-[min(560px,86dvh)] w-full max-w-[560px] flex-col overflow-hidden rounded-window bg-surface p-4 text-ui text-ink shadow-overlay"
        >
          <Modal.Header className="flex shrink-0 flex-row items-start gap-3 text-left">
            <div className="min-w-0 flex-1">
              <Modal.Heading className="text-title font-semibold">项目</Modal.Heading>
              <p className="mt-1 text-ui text-ink-3">每个项目有自己的文稿、故事资料和对话</p>
            </div>
            <Button
              size="sm"
              variant="quiet"
              aria-label="关闭"
              onClick={onClose}
              className="-mr-1 shrink-0"
            >
              <Xmark width={14} height={14} aria-hidden="true" />
            </Button>
          </Modal.Header>

          <Modal.Body className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden">
            {notice ? (
              <p role="status" data-testid="project-notice" className="shrink-0 text-ui text-ink-2">
                {notice}
              </p>
            ) : null}
            {createdProject ? <div className="flex flex-wrap items-center gap-2"><span className="text-ui text-ink-2">{createdProject.name}</span><Button size="sm" variant="accent" onClick={() => onSwitched(createdProject.id)}>进入并开始</Button></div> : null}

            {state.kind === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取项目…</p> : null}
            {state.kind === 'failed' ? <div className="flex flex-wrap items-center gap-3">
              <p role="alert" className="min-w-0 break-words text-ui text-red">项目读不到：{state.message}</p>
              <Button size="sm" variant="quiet" onClick={() => void load()}>重新读取项目</Button>
            </div> : null}

            {catalog && panel === 'list' && !deleting ? (
              <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">
                {named.length === 0 ? (
                  <div className="rounded-control border border-line bg-inset p-3">
                    <p className="text-ui font-medium">还没有项目</p>
                    <p className="mt-1 text-ui text-ink-2">
                      这个项目还没命名。给它起个名字，或新建一个。
                    </p>
                  </div>
                ) : (
                  <ListBox
                    aria-label="已有项目"
                    selectionMode="single"
                    selectedKeys={selectedProject ? new Set([selectedProject.id]) : new Set()}
                    onSelectionChange={(keys) => {
                      if (keys === 'all') return;
                      const next = Array.from(keys)[0];
                      if (typeof next === 'string') setSelectedProjectId(next);
                    }}
                    className="flex max-h-64 flex-col gap-1 overflow-y-auto rounded-control bg-inset p-1"
                  >
                    {named.map((project) => {
                      const current = project.id === currentProjectId;
                      return (
                        <ListBox.Item
                          key={project.id}
                          id={project.id}
                          textValue={`${project.name} ${countsLabel(project)}`}
                          className="flex min-h-12 items-center gap-3 rounded-control border border-transparent px-2 py-2 data-[selected=true]:border-line data-[selected=true]:bg-surface"
                        >
                          <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-chip bg-accent-tint text-ui font-medium text-accent-ink">
                            {[...project.name.trim()][0] ?? '·'}
                          </span>
                          <span className="flex min-w-0 flex-1 flex-col">
                            <Label className="truncate text-ui font-medium text-ink">
                              {project.name}
                              {current ? <span className="ml-1 text-meta font-normal text-ink-3">（当前）</span> : null}
                            </Label>
                            <Description className="truncate text-meta text-ink-3">{countsLabel(project)}</Description>
                          </span>
                          <ListBox.ItemIndicator />
                        </ListBox.Item>
                      );
                    })}
                  </ListBox>
                )}

                {unclaimed.length > 0 ? (
                  <div className="rounded-control border border-line bg-inset p-3" data-testid="unclaimed-projects">
                    <p className="text-ui font-medium text-ink-2">可恢复的项目</p>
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

              </div>
            ) : null}

            {catalog && panel === 'new' ? (
              <NewProjectPanel
                catalog={catalog}
                onCancel={() => setPanel('list')}
                onCreated={async (project) => {
                  setCreatedProject(project);
                  setPanel('list');
                    setNotice(`已创建「${project.name}」。可以切换到这本作品了。`);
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
                  setSelectedProjectId(currentProjectId);
                  setNotice(`已删除「${name}」。`);
                  await refresh();
                }}
              />
            ) : null}
          </Modal.Body>

          {panel === 'list' && !deleting ? (
            <div
              className="mt-3 flex shrink-0 items-center gap-2 border-t border-line pt-3"
              data-testid="project-switcher-actions"
            >
              <Button size="sm" onClick={() => setPanel('new')}>
                新建项目
              </Button>
              {onOpenSetup ? (
                <Button size="sm" variant="quiet" onClick={onOpenSetup}>
                  初始化设置
                </Button>
              ) : null}
              <span className="flex-1" />
              {selectedProject ? (
                <>
                  <Button
                    size="sm"
                    variant="quiet"
                    className="text-red"
                    onClick={() => setDeleting(selectedProject)}
                    aria-label={`删除项目 ${selectedProject.name}`}
                  >
                    删除
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={selectedProject.id === currentProjectId}
                    onClick={() => onSwitched(selectedProject.id)}
                  >
                    切换项目
                  </Button>
                </>
              ) : null}
            </div>
          ) : null}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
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
    if (result.kind === 'failed') {
      onNotice('无法确认认领结果，请核对最新的项目列表。');
      await onChanged();
    } else {
      onNotice(result.kind === 'refused' ? result.message : '需要登录后才能认领项目。');
    }
  };

  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-ui" data-testid={`unclaimed-${row.id}`}>
      <span aria-hidden className="grid size-5 place-items-center rounded-chip bg-hover-2 text-meta text-ink-2">?</span>
      <span className="font-medium">{row.id}</span>
      <span className="text-ink-3">
        检测到 {countsLabel(row)}
        {current ? '，还没有名字' : ''}
      </span>
      <ProjectTextField
        ariaLabel={`认领 ${row.id}：项目名称`}
        label="项目名称"
        labelClassName="sr-only"
        className="ml-auto w-40"
        value={name}
        onChange={setName}
        placeholder="项目名称"
        description="为这个已有项目设置显示名称，原有内容会保留。"
      />
      <Button size="xs" disabled={busy || name.trim() === ''} onClick={() => void claim()}>
        认领
      </Button>
    </div>
  );
}

function generateAutoProjectId(name: string, existingIds: Set<string>): string {
  const ascii = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 24);
  const stamp = Date.now().toString(36).slice(-5);
  const base = ascii ? `${ascii}-${stamp}` : `proj-${stamp}`;
  let candidate = base.slice(0, 64);
  let counter = 1;
  while (existingIds.has(candidate) || !ID_PATTERN.test(candidate)) {
    const suffix = `-${counter}`;
    candidate = `${base.slice(0, 64 - suffix.length)}${suffix}`;
    counter += 1;
  }
  return candidate;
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
  const [pendingId, setPendingId] = useState('');

  const manualId = projectId.trim();
  const taken = manualId !== '' && catalog.projects.some((row) => row.id === manualId);
  const claims = manualId !== '' ? (catalog.unclaimed.find((row) => row.id === manualId) ?? null) : null;
  const shapeOk = ID_PATTERN.test(manualId);
  const idState = manualId === ''
    ? 'auto'
    : !shapeOk
      ? 'invalid'
      : taken
        ? 'taken'
        : claims
          ? 'claims-unclaimed'
          : 'available';

  const submit = async () => {
    if (busy || !name.trim() || idState === 'taken' || idState === 'invalid') return;
    if (pendingId) {
      setBusy(true);
      const checked = await checkProjectWrite(pendingId, name, description, catalog.workspaceRoot);
      setBusy(false);
      if (checked.kind === 'found') {
        await onCreated(checked.project);
        return;
      }
      if (checked.kind === 'missing') {
        setProjectId(pendingId);
        setPendingId('');
      }
      setRefusal(checked.detail);
      return;
    }
    const existingIds = new Set([
      ...catalog.projects.map((row) => row.id),
      ...catalog.unclaimed.map((row) => row.id),
    ]);
    const finalId = manualId || generateAutoProjectId(name.trim(), existingIds);
    setBusy(true);
    setRefusal(null);
    const result = await createProject({ projectId: finalId, name, description });
    setBusy(false);
    if (result.kind === 'ok') {
      await onCreated(result.project);
      return;
    }
    if (result.kind === 'failed') setPendingId(finalId);
    setRefusal(result.kind === 'refused' ? result.message : result.kind === 'unauthorized'
      ? '需要登录后才能创建项目。' : '无法确认项目是否已创建，请先核对项目列表。');
  };

  return (
    <Form
      aria-label="新建项目"
      data-testid="new-project"
      className="min-h-0 flex-1 space-y-3 overflow-y-auto px-0.5"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <p className="text-ui text-ink-2">新项目有自己的文稿目录、故事资料和对话，和当前项目完全分开。</p>
      {catalog.workspaceRoot ? (
        <p className="text-meta text-ink-3" data-testid="new-project-workspace">
          会创建在当前工作区：
          <code className="break-all font-mono">{catalog.workspaceRoot}</code>
        </p>
      ) : null}
      <ProjectTextField
        label="项目名称"
        ariaLabel="项目名称"
        disabled={busy || Boolean(pendingId)}
        value={name}
        onChange={setName}
        description="输入作品名即可创建。项目编号会自动生成。"
      />
      <details className="rounded-control border border-line bg-inset px-3 py-2" data-testid="project-id-advanced">
        <summary className="cursor-pointer text-meta font-medium text-ink-2">
          自定义项目编号{manualId ? `（${manualId}）` : '（可选，留空自动生成）'}
        </summary>
        <div className="mt-2">
          <ProjectTextField
            label="项目编号"
            ariaLabel="项目编号"
            disabled={busy || Boolean(pendingId)}
            value={projectId}
            onChange={setProjectId}
            className="font-mono"
            invalid={idState === 'invalid' || idState === 'taken'}
            description={(
              <span role="status" data-testid="project-id-state" className={idState === 'available' ? 'text-green' : idState === 'claims-unclaimed' ? 'text-orange' : idState === 'invalid' || idState === 'taken' ? 'text-red' : ''}>
                {idState === 'auto' ? '留空可自动生成。自填时请以英文字母或数字开头，可用英文字母、数字和 . _ -，最多 64 个字符。' : null}
                {idState === 'invalid' ? '请以英文字母或数字开头，只用英文字母、数字和 . _ -，最多 64 个字符。' : null}
                {idState === 'available' ? '可用' : null}
                {idState === 'taken' ? `已有项目使用编号「${manualId}」。请换一个编号或留空自动生成。` : null}
                {idState === 'claims-unclaimed' ? `会接手未命名项目：${manualId} 是一个还没命名的项目，里面的 ${countsLabel(claims!)}会保留，只是换个名字。` : null}
              </span>
            )}
          />
        </div>
      </details>
      <ProjectTextField
        label="项目说明（可选）"
        ariaLabel="项目说明"
        disabled={busy || Boolean(pendingId)}
        value={description}
        onChange={setDescription}
        description="可以补充项目主题或用途。"
      />
      {refusal ? <p role="alert" className="text-ui text-red">{refusal}</p> : null}
      <div className="flex items-center gap-2 border-t border-line pt-3">
        <Button type="submit" size="sm" disabled={busy || name.trim() === '' || idState === 'taken' || idState === 'invalid'}>
          {pendingId ? busy ? '正在核对…' : '核对项目列表' : busy ? '正在创建…' : '创建项目'}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          取消
        </Button>
      </div>
    </Form>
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
  const [backingUp, setBackingUp] = useState(false);
  const [backupNotice, setBackupNotice] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [deleteUnknown, setDeleteUnknown] = useState(false);

  const backupFirst = async () => {
    if (backingUp || busy || deleteUnknown) return;
    setBackingUp(true);
    setBackupNotice(null);
    const result = await createProjectBackup(project.id);
    setBackingUp(false);
    if (result.kind === 'ok') {
      setBackupNotice(`已创建备份：${result.path}`);
    } else if (result.kind === 'unauthorized') {
      setBackupNotice('需要登录后才能备份项目。');
    } else if (result.kind === 'unconfirmed') {
      setBackupNotice(result.detail);
    } else {
      setBackupNotice(`备份失败：${authorErrorDetail(result.detail)}`);
    }
  };

  const remove = async () => {
    if (busy || backingUp || deleteUnknown || typed !== project.name) return;
    setBusy(true);
    setRefusal(null);
    const result = await deleteProject(project.id);
    setBusy(false);
    if (result.kind === 'ok') {
      await onDeleted(project.name);
      return;
    }
    setDeleteUnknown(result.kind === 'failed');
    setRefusal(result.kind === 'refused' ? result.message
      : result.kind === 'unauthorized' ? '需要登录后才能删除项目。' : '无法确认项目删除结果，请刷新项目列表核对。');
  };

  return (
    <AlertDialog.Backdrop
      isOpen
      isDismissable={false}
      isKeyboardDismissDisabled
      onOpenChange={(open) => { if (!open && !busy) onCancel(); }}
    >
      <AlertDialog.Container>
        <AlertDialog.Dialog
          aria-label="删除项目确认"
          data-testid="delete-project"
          className="max-h-[min(560px,86dvh)] w-full max-w-[480px] overflow-y-auto rounded-window bg-surface p-5 text-ui text-ink shadow-overlay"
        >
          <AlertDialog.Header className="flex flex-col gap-2">
            <AlertDialog.Heading className="text-title font-semibold">删除项目？</AlertDialog.Heading>
            <p className="text-ui">
              <span className="font-medium">{project.name}</span>
              <span className="text-ink-3"> · {countsLabel(project)}</span>
            </p>
          </AlertDialog.Header>
          <AlertDialog.Body className="flex flex-col gap-3 py-3">
            <p className="text-ui text-ink-2">
              这个项目的所有文稿、回收区内容、导出的书稿和故事资料都会被删除。
            </p>
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-inset px-3 py-2">
              <p className="text-meta text-ink-2">不能撤销，也没有回收站。建议先备份。</p>
              <Button size="xs" variant="secondary" disabled={backingUp || busy || deleteUnknown} onClick={() => void backupFirst()}>
                {backingUp ? '正在备份…' : '先备份此项目'}
              </Button>
            </div>
            {backupNotice ? <p role="status" className="break-all text-meta text-ink-2">{backupNotice}</p> : null}
            <ProjectTextField
              label="输入项目名称以确认"
              ariaLabel="输入项目名称以确认"
              value={typed}
              onChange={setTyped}
              description={`请输入“${project.name}”以启用删除。`}
              autoComplete="off"
            />
            {refusal ? <p role="alert" className="text-ui text-red">{refusal}</p> : null}
          </AlertDialog.Body>
          <AlertDialog.Footer className="flex items-center justify-end gap-2 border-t border-line pt-3">
            <Button size="sm" variant="secondary" disabled={busy} onClick={onCancel}>
              取消
            </Button>
            <Button size="sm" disabled={busy || backingUp || deleteUnknown || typed !== project.name} onClick={() => void remove()}>
              {busy ? '正在删除…' : '删除项目'}
            </Button>
          </AlertDialog.Footer>
        </AlertDialog.Dialog>
      </AlertDialog.Container>
    </AlertDialog.Backdrop>
  );
}
