import { lazy, Suspense, useEffect, useId, useRef, useState } from 'react';
import { Modal } from '@heroui/react';
import { Check, Folder, Xmark } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { claimProject, createProject, fetchProjectCatalog, type ProjectCatalog } from '../../services/projects';
import { desktopBridge } from '../../services/desktop';
import { useSettingsStore } from '../../state/settings';
import type { SetupStep } from '../../state/projectSetup';
import type { ProjectSetupController } from './useProjectSetup';

const ModelSettings = lazy(() => import('../settings/SettingsPanel').then(module => ({ default: module.SettingsPanel })));
const STEPS: { id: SetupStep; label: string }[] = [{ id: 'workspace', label: '存储位置' }, { id: 'project', label: '作品信息' }, { id: 'model', label: 'AI 协作' }];

export function ProjectSetupDialog({ setup, projectId, workspaceRoot, onProjectsChanged, onOpenProject }: {
  setup: ProjectSetupController;
  projectId: string;
  workspaceRoot: string;
  onProjectsChanged: () => void;
  onOpenProject: (id: string) => void;
}) {
  const titleId = useId();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [catalog, setCatalog] = useState<ProjectCatalog | null>(null);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const [projectMode, setProjectMode] = useState<'new' | 'existing'>('new');
  const [selectedProject, setSelectedProject] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showModel, setShowModel] = useState(false);
  const [modelDirty, setModelDirty] = useState(false);
  const [leaving, setLeaving] = useState<'close' | 'complete' | null>(null);
  const [switchingWorkspace, setSwitchingWorkspace] = useState(false);
  const alive = useRef(true);
  const guardKey = `${workspaceRoot}\u0000${projectId}`;
  const liveKey = useRef(guardKey);
  liveKey.current = guardKey;
  const cancelLeave = useRef<HTMLButtonElement>(null);
  const bridge = desktopBridge();
  const { facts } = setup;
  const step = setup.progress.step;
  const stepIndex = STEPS.findIndex(item => item.id === step);
  const named = Boolean(facts?.exists && !facts.is_implicit);
  const settings = useSettingsStore(state => state.projectId === projectId && state.status === 'ready' ? state.settings : null);
  const savingModel = useSettingsStore(state => state.projectId === projectId && state.saving);
  const configuredModel = settings && settings.status !== 'offline' && settings.model.trim() ? settings.model : null;
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { if (leaving) cancelLeave.current?.focus(); }, [leaving]);
  useEffect(() => {
    if (!setup.visible) return;
    let live = true;
    setCatalogError(null);
    void fetchProjectCatalog().then(result => {
      if (!live) return;
      if (result.kind !== 'ok') { setCatalogError(result.kind === 'unauthorized' ? '需要登录后读取作品列表。' : '作品列表暂时无法读取，请重试。'); return; }
      setCatalog(result.catalog);
      if (!facts?.exists && result.catalog.projects.length) {
        setProjectMode('existing');
        setSelectedProject(current => current || result.catalog.projects[0].id);
      }
    }).catch(() => { if (live) setCatalogError('作品列表暂时无法读取，请重试。'); });
    return () => { live = false; };
  }, [setup.visible, catalogAttempt, facts?.exists]);
  const isCurrent = (expected: string) => alive.current && liveKey.current === expected;
  const close = () => {
    if (busy || switchingWorkspace || savingModel) return;
    if (modelDirty) setLeaving('close');
    else setup.dismiss();
  };
  const finish = () => {
    if (!named || savingModel) return;
    if (modelDirty) setLeaving('complete');
    else setup.complete();
  };
  const saveProject = async () => {
    if (busy || !facts || !catalog || catalogError || !name.trim()) return;
    const expected = guardKey;
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = facts.exists && facts.is_implicit
        ? await claimProject(projectId, { name: name.trim(), description: description.trim() })
        : await createProject({ projectId, name: name.trim(), description: description.trim() });
      if (!isCurrent(expected)) return;
      if (result.kind !== 'ok') { setError(result.kind === 'refused' ? result.message : '无法确认作品是否保存，请重新读取作品列表核对。'); return; }
      if (result.project.id !== projectId || result.project.isImplicit) { setError('作品身份无法确认，请重新读取后核对。'); return; }
      onProjectsChanged();
      setup.projectCreated(result.project);
    } catch { if (isCurrent(expected)) setError('无法确认作品是否保存，请重新读取作品列表核对。'); }
    finally { if (isCurrent(expected)) setBusy(false); }
  };
  const switchWorkspace = async () => {
    if (!bridge || busy || switchingWorkspace) return;
    const expected = guardKey;
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = await bridge.switchWorkspace();
      if (!isCurrent(expected)) return;
      if (result.kind === 'canceled') setNotice('已取消，存储位置没有改变。');
      else if (result.kind === 'switched') setSwitchingWorkspace(true);
      else setError(result.status.error?.message || '无法更改存储位置，当前工作区保持不变。');
    } catch { if (isCurrent(expected)) setError('无法更改存储位置，当前工作区保持不变。'); }
    finally { if (isCurrent(expected)) setBusy(false); }
  };
  if (!setup.visible) return null;
  return <Modal.Backdrop isOpen isDismissable={!busy && !switchingWorkspace && !savingModel} isKeyboardDismissDisabled={busy || switchingWorkspace || savingModel} onOpenChange={open => { if (!open) close(); }} className="fixed inset-0 z-50 flex items-center justify-center bg-ink/35 p-4 max-sm:p-0">
    <Modal.Container placement="center" scroll="inside" size="lg" className="pointer-events-none flex h-full w-full min-w-0 max-w-[560px] flex-col items-center justify-center p-0 max-sm:max-w-none">
      <Modal.Dialog aria-label="初始化砚叙" className="pointer-events-auto flex max-h-[92dvh] w-full min-w-0 flex-col overflow-hidden rounded-window bg-surface p-0 text-ink shadow-overlay outline-none max-sm:h-dvh max-sm:max-h-dvh max-sm:rounded-none">
        <Modal.Header className="shrink-0 border-b border-line px-6 pb-5 pt-6 max-sm:px-4">
          <div className="flex w-full items-start gap-3">
            <img src="/static/icon-192.png" width="36" height="36" alt="" aria-hidden className="size-9 shrink-0 rounded-control" />
            <div className="min-w-0 flex-1"><Modal.Heading className="text-title font-semibold">欢迎来到砚叙</Modal.Heading><p className="mt-1 text-ui text-ink-2">先安放作品，再开始写作。</p></div>
            <Button size="sm" variant="quiet" className="size-11 shrink-0 p-0 sm:size-8" aria-label="关闭初始化" disabled={busy || switchingWorkspace || savingModel} onClick={close}><Xmark aria-hidden className="size-4" /></Button>
          </div>
          <ol aria-label="初始化进度" className="mt-5 flex w-full items-center gap-3 text-ui">
            {STEPS.map((item, index) => <li key={item.id} aria-current={step === item.id ? 'step' : undefined} className={`flex min-w-0 flex-1 items-center gap-2 ${step === item.id ? 'font-medium text-ink' : 'text-ink-2'}`}><span aria-hidden className={`grid size-6 shrink-0 place-items-center rounded-full ${step === item.id ? 'bg-accent-tint text-accent-ink' : 'bg-field text-ink-2'}`}>{index < stepIndex ? <Check className="size-3.5" /> : index + 1}</span><span>{item.label}</span></li>)}
          </ol>
        </Modal.Header>
        <Modal.Body className="min-h-0 min-w-0 flex-1 overflow-y-auto px-6 py-5 max-sm:px-4">
          {leaving ? <section role="alertdialog" aria-label="未保存的 AI 配置" className="space-y-3">
            <h2 className="text-title font-semibold">AI 配置还没有保存</h2><p className="text-ui leading-relaxed text-ink-2">可以继续配置，或明确放弃本次未保存的改动。已保存的作品会保留。</p>
            <div className="flex flex-wrap gap-2"><Button ref={cancelLeave} className="min-h-11 sm:min-h-8" onClick={() => setLeaving(null)}>继续配置</Button><Button className="min-h-11 sm:min-h-8" variant="quiet" onClick={() => { const intent = leaving; setModelDirty(false); setLeaving(null); if (intent === 'complete') setup.complete(); else setup.dismiss(); }}>放弃未保存配置并{leaving === 'complete' ? '进入创作' : '关闭'}</Button></div>
          </section> : null}
          <div hidden={Boolean(leaving)} inert={Boolean(leaving)}>
          {!facts ? <div className="space-y-3">{setup.error ? <><p role="alert" className="text-ui text-red">{setup.error}</p><Button onClick={setup.retry}>重新读取作品状态</Button></> : <p role="status" className="text-ui text-ink-2">正在确认作品与存储位置…</p>}</div> : <>
            {step === 'workspace' ? <section aria-labelledby={titleId} className="space-y-4">
              <div className="space-y-2"><h2 id={titleId} className="text-title font-semibold">确认存储位置</h2><p className="text-ui leading-relaxed text-ink-2">作品、文稿和资料都会保存在这个工作区内。</p></div>
              <div className="flex min-w-0 items-start gap-3 rounded-control bg-field p-3"><Folder aria-hidden className="mt-1 size-5 shrink-0 text-ink-2" /><code className="min-w-0 break-all font-mono text-ui leading-relaxed">{workspaceRoot || '存储位置暂时无法确认'}</code></div>
              {bridge ? <><Button size="sm" variant="quiet" className="min-h-11 sm:min-h-8" onClick={() => void switchWorkspace()} disabled={busy || switchingWorkspace}>{busy ? '正在选择…' : '更改位置…'}</Button><p className="text-ui leading-relaxed text-ink-2">可以选择已有工作区。更改位置会打开另一个工作区，原有文件仍保留在原位置。</p></> : <p className="text-ui leading-relaxed text-ink-2">这是浏览器连接的本地服务目录。更改位置需在服务启动配置中设置；桌面版可以直接选择文件夹。</p>}
              {switchingWorkspace ? <p role="status" className="text-ui text-ink-2">正在打开所选工作区，请等待本地服务重新就绪…</p> : null}
            </section> : null}
            {step === 'project' ? <section className="space-y-4">
              <div className="space-y-2"><h2 className="text-title font-semibold">{named ? '作品已准备好' : facts.exists ? '给现有作品起个名字' : '准备第一本作品'}</h2><p className="text-ui leading-relaxed text-ink-2">{named ? '接下来可以配置 AI，也可以直接进入写作。' : facts.exists ? '只补充作品名称，原有文稿、资料和对话会保留。' : '每本作品拥有独立的文稿、资料和对话。'}</p></div>
              {named ? <div className="rounded-control bg-field p-3 text-ui font-medium">{facts.name}</div> : catalogError ? <><p role="alert" className="text-ui text-red">{catalogError}</p><Button onClick={() => setCatalogAttempt(value => value + 1)}>重新读取作品列表</Button></> : !catalog ? <p role="status" className="text-ui text-ink-2">正在读取作品列表…</p> : <>
                {!facts.exists && catalog.projects.length ? <div role="group" aria-label="作品起步方式" className="flex flex-wrap gap-2"><Button size="sm" className="min-h-11 sm:min-h-8" variant={projectMode === 'existing' ? 'secondary' : 'quiet'} aria-pressed={projectMode === 'existing'} onClick={() => setProjectMode('existing')}>打开已有作品</Button><Button size="sm" className="min-h-11 sm:min-h-8" variant={projectMode === 'new' ? 'secondary' : 'quiet'} aria-pressed={projectMode === 'new'} onClick={() => setProjectMode('new')}>新建作品</Button></div> : null}
                {projectMode === 'existing' && !facts.exists && catalog.projects.length ? <fieldset className="space-y-2"><legend className="mb-2 text-ui font-medium">选择已有作品</legend>{catalog.projects.map(project => <label key={project.id} className="flex min-h-11 cursor-pointer items-center gap-3 rounded-control bg-field px-3 py-2 text-ui"><input type="radio" name="existing-project" value={project.id} checked={selectedProject === project.id} onChange={() => setSelectedProject(project.id)} /><span className="min-w-0 break-words">{project.name}</span></label>)}</fieldset> : <form id={`${titleId}-project`} className="space-y-4" onSubmit={event => { event.preventDefault(); void saveProject(); }}><ProjectTextField label="作品名称" value={name} onChange={setName} autoComplete="off" /><ProjectTextField label="作品简介（选填）" value={description} onChange={setDescription} /></form>}
              </>}
            </section> : null}
            <section hidden={step !== 'model'} inert={step !== 'model'} className="space-y-4">
              <div className="space-y-2"><h2 className="text-title font-semibold">需要 AI 协作吗？</h2><p className="text-ui leading-relaxed text-ink-2">{configuredModel ? `当前模型：${configuredModel}，已配置。` : 'AI 可以协助构思、起草和审校。你也可以先自己写，之后再到设置里配置。'}</p></div>
              {!showModel ? <Button className="min-h-11 sm:min-h-8" onClick={() => setShowModel(true)}>{configuredModel ? '查看 AI 配置' : '现在配置 AI'}</Button> : <Suspense fallback={<p role="status" className="text-ui text-ink-2">正在准备 AI 配置…</p>}><ModelSettings projectId={projectId} embedded setupOnly onClose={() => {}} onDirtyChange={setModelDirty} /></Suspense>}
            </section>
          </>}
          {error ? <p role="alert" className="mt-4 text-ui text-red">{error}</p> : null}
          {step === 'workspace' && notice ? <p role="status" className="mt-4 text-ui text-ink-2">{notice}</p> : null}
          </div>
        </Modal.Body>
        {!leaving ? <Modal.Footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-line px-6 py-4 max-sm:px-4">
          <div>{stepIndex > 0 && facts ? <Button size="sm" className="min-h-11 sm:min-h-8" variant="quiet" disabled={busy || switchingWorkspace || savingModel} onClick={() => { setError(null); setup.setStep(STEPS[stepIndex - 1].id); }}>上一步</Button> : <Button size="sm" className="min-h-11 sm:min-h-8" variant="quiet" disabled={busy || switchingWorkspace || savingModel} onClick={close}>稍后设置</Button>}</div>
          {facts && step === 'workspace' ? <Button variant="accent" className="min-h-11 sm:min-h-8" disabled={!workspaceRoot || busy || switchingWorkspace} onClick={() => { setError(null); setup.setStep('project'); }}>使用此位置</Button> : null}
          {facts && step === 'project' ? named ? <Button variant="accent" className="min-h-11 sm:min-h-8" onClick={() => setup.setStep('model')}>继续</Button> : projectMode === 'existing' && !facts.exists && catalog?.projects.length ? <Button variant="accent" className="min-h-11 sm:min-h-8" disabled={!selectedProject || busy || Boolean(catalogError)} onClick={() => { setup.dismiss(); onOpenProject(selectedProject); }}>打开这本作品</Button> : <Button type="submit" form={`${titleId}-project`} variant="primary" className="min-h-11 sm:min-h-8" disabled={!name.trim() || !catalog || Boolean(catalogError) || busy}>{busy ? '正在保存…' : facts.exists ? '保存名称并继续' : '创建作品并继续'}</Button> : null}
          {facts && step === 'model' ? <Button variant="accent" className="min-h-11 sm:min-h-8" disabled={!named || savingModel} onClick={finish}>{savingModel ? '正在保存 AI 配置…' : configuredModel ? '进入创作' : '先自己写，进入创作'}</Button> : null}
        </Modal.Footer> : null}
      </Modal.Dialog>
    </Modal.Container>
  </Modal.Backdrop>;
}
