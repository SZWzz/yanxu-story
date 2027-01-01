import { lazy, Suspense, useEffect, useId, useRef, useState } from 'react';
import { Modal } from '@heroui/react';
import { Check, Folder, Xmark } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { claimProject, createProject, fetchProjectCatalog, type ProjectCatalog } from '../../services/projects';
import { checkProjectWrite } from '../projects/checkProjectWrite';
import { desktopBridge, UNKNOWN_WORKSPACE_SWITCH, workspaceSwitchIssue } from '../../services/desktop';
import { useSettingsStore } from '../../state/settings';
import type { SetupStep } from '../../state/projectSetup';
import type { ProjectSetupController } from './useProjectSetup';
import './project-setup.css';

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
  const [needsCheck, setNeedsCheck] = useState(false);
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
  const nameInput = useRef<HTMLInputElement>(null);
  const bridge = desktopBridge();
  const { facts } = setup;
  const step = setup.progress.step;
  const stepIndex = STEPS.findIndex(item => item.id === step);
  const named = Boolean(facts?.exists && !facts.is_implicit);
  const hasPriorWork = Boolean(facts?.exists && !facts.eligible);
  const openingExisting = !facts?.exists && projectMode === 'existing' && Boolean(catalog?.projects.length);
  const settings = useSettingsStore(state => state.projectId === projectId && state.status === 'ready' ? state.settings : null);
  const savingModel = useSettingsStore(state => state.projectId === projectId && state.saving);
  const locked = busy || switchingWorkspace || savingModel;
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
        setSelectedProject(current => result.catalog.projects.some(row => row.id === current)
          ? current : result.catalog.projects[0].id);
      }
    }).catch(() => { if (live) setCatalogError('作品列表暂时无法读取，请重试。'); });
    return () => { live = false; };
  }, [setup.visible, catalogAttempt, facts?.exists, guardKey]);
  useEffect(() => {
    if (setup.visible && step === 'project' && !named && !openingExisting && catalog && !needsCheck) {
      nameInput.current?.focus();
    }
  }, [catalog, step, setup.visible, named, openingExisting, needsCheck]);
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
  const unconfirmed = () => {
    setNeedsCheck(true);
    setError('无法确认作品是否已保存。请先核对作品列表，避免重复创建。');
  };
  const checkProject = async () => {
    if (busy || !needsCheck) return;
    const expected = guardKey;
    setBusy(true);
    try {
      const result = await checkProjectWrite(projectId, name, description, workspaceRoot);
      if (!isCurrent(expected)) return;
      setNeedsCheck(result.kind === 'unknown');
      if (result.kind !== 'found') {
        setError(result.detail);
        return;
      }
      setError(null);
      onProjectsChanged();
      setup.projectCreated(result.project);
    } finally {
      if (isCurrent(expected)) setBusy(false);
    }
  };
  const saveProject = async () => {
    if (locked || needsCheck || !facts || !catalog || catalogError || !name.trim()) return;
    const expected = guardKey;
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = facts.exists && facts.is_implicit
        ? await claimProject(projectId, { name: name.trim(), description: description.trim() })
        : await createProject({ projectId, name: name.trim(), description: description.trim() });
      if (!isCurrent(expected)) return;
      if (result.kind === 'refused') { setError(result.message); return; }
      if (result.kind === 'unauthorized') { setError('需要登录后才能保存作品。'); return; }
      if (result.kind !== 'ok' || result.project.id !== projectId || result.project.isImplicit) {
        unconfirmed();
        return;
      }
      onProjectsChanged();
      setup.projectCreated(result.project);
    } catch { if (isCurrent(expected)) unconfirmed(); }
    finally { if (isCurrent(expected)) setBusy(false); }
  };
  const switchWorkspace = async () => {
    if (!bridge || busy || switchingWorkspace) return;
    const expected = guardKey;
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = await bridge.switchWorkspace();
      if (!isCurrent(expected)) return;
      if (result.kind === 'canceled') { setNotice('已取消，存储位置没有改变。'); return; }
      const issue = workspaceSwitchIssue(result);
      if (issue) setError(issue);
      else setSwitchingWorkspace(true);
    } catch { if (isCurrent(expected)) setError(UNKNOWN_WORKSPACE_SWITCH); }
    finally { if (isCurrent(expected)) setBusy(false); }
  };
  if (!setup.visible) return null;

  const expanded = step === 'model' && showModel;
  return (
    <Modal.Backdrop
      isOpen isDismissable={!locked} isKeyboardDismissDisabled={locked}
      onOpenChange={(open) => { if (!open) close(); }}
      className="setup-backdrop fixed inset-0 z-50 flex items-center justify-center"
    >
      <Modal.Container
        placement="center" scroll="inside" size="lg"
        className="setup-container pointer-events-none flex h-full w-full min-w-0 flex-col items-center justify-center p-0"
      >
        <Modal.Dialog
          aria-label="初始化砚叙" data-expanded={expanded}
          className="setup-dialog pointer-events-auto flex w-full min-w-0 flex-col overflow-hidden rounded-window bg-surface p-0 text-ink shadow-overlay outline-none"
        >
          <Modal.Header className="setup-header shrink-0 p-0">
            <div className="setup-landscape">
              <img src="/static/welcome-river.svg" className="setup-art" width="720" height="172" alt="" />
              <div className="setup-wordmark">
                <img src="/static/icon-192.png" width="32" height="32" alt="" className="size-8 rounded-control" />
                <span lang="en">Yanxu Story</span>
              </div>
              <Modal.Heading className="setup-title">欢迎来到砚叙</Modal.Heading>
              <Button
                size="sm" variant="quiet" aria-label="关闭初始化" disabled={locked}
                className="setup-close size-11 shrink-0 p-0 sm:size-9" onClick={close}
              >
                <Xmark aria-hidden className="size-4" />
              </Button>
            </div>
            <ol aria-label="初始化进度" className="setup-steps">
              {STEPS.map((item, index) => (
                <li key={item.id} aria-current={step === item.id ? 'step' : undefined} data-complete={index < stepIndex}>
                  <span className="setup-number" aria-hidden>
                    {index < stepIndex ? <Check className="size-3.5" /> : index + 1}
                  </span>
                  <span>{item.label}</span>
                  {item.id === 'model' && <span className="setup-optional">可选</span>}
                </li>
              ))}
            </ol>
          </Modal.Header>
          <Modal.Body className="setup-body min-h-0 min-w-0 flex-1 overflow-y-auto">
            {leaving && (
              <section role="alertdialog" aria-label="未保存的 AI 配置" className="space-y-3">
                <h2 className="text-title font-semibold">AI 配置还没有保存</h2>
                <p className="text-ui leading-relaxed text-ink-2">已保存的作品会保留。要继续配置，还是放弃刚才的修改？</p>
                <div className="flex flex-wrap gap-2">
                  <Button ref={cancelLeave} onClick={() => setLeaving(null)}>继续配置</Button>
                  <Button variant="quiet" onClick={() => {
                    const intent = leaving;
                    setModelDirty(false);
                    setLeaving(null);
                    if (intent === 'complete') setup.complete();
                    else setup.dismiss();
                  }}>
                    放弃未保存配置并{leaving === 'complete' ? '进入创作' : '关闭'}
                  </Button>
                </div>
              </section>
            )}
            <div hidden={Boolean(leaving)} inert={Boolean(leaving)}>
              {!facts ? (
                <div className="space-y-3">
                  {setup.error ? (
                    <>
                      <p role="alert" className="text-ui text-red">{setup.error}</p>
                      <Button onClick={setup.retry}>重新读取作品状态</Button>
                    </>
                  ) : <p role="status" className="text-ui text-ink-2">正在确认作品与存储位置…</p>}
                </div>
              ) : (
                <>
                  {step === 'workspace' && (
                    <section aria-labelledby={titleId} className="space-y-4">
                      <div className="setup-intro">
                        <h2 id={titleId}>确认存储位置</h2>
                        <p>文稿、故事资料和对话都保存在这里。</p>
                      </div>
                      <div className="setup-folder">
                        <Folder aria-hidden className="size-5 shrink-0 text-accent-ink" />
                        <code tabIndex={0} aria-label="工作区完整路径">{workspaceRoot || '存储位置暂时无法确认'}</code>
                        {bridge && (
                          <Button size="sm" variant="quiet" onClick={() => void switchWorkspace()} disabled={locked}>
                            {busy ? '正在选择…' : '更改位置…'}
                          </Button>
                        )}
                      </div>
                      <p className="text-ui leading-relaxed text-ink-2">
                        {bridge ? '更换工作区后，原有文件仍留在原位置。' : '浏览器版使用启动时指定的文件夹。'}
                      </p>
                      {switchingWorkspace && <p role="status" className="text-ui text-ink-2">正在打开所选工作区，请稍候…</p>}
                    </section>
                  )}
                  {step === 'project' && (
                    <section aria-labelledby={titleId} className="space-y-4">
                      <div className="setup-intro">
                        <h2 id={titleId}>{named ? '作品已准备好' : hasPriorWork ? '给现有作品起个名字' : openingExisting ? '打开已有作品' : '给作品起个名字'}</h2>
                        <p>{named ? '可以配置 AI，也可以直接进入写作。' : hasPriorWork
                          ? '只补充作品信息，原有文稿、资料和对话都会保留。' : '每本作品都有独立的文稿、故事资料和对话。'}</p>
                      </div>
                      {named ? (
                        <p className="break-words rounded-control bg-field p-3 text-ui font-medium">{facts.name}</p>
                      ) : catalogError ? (
                        <>
                          <p role="alert" className="text-ui text-red">{catalogError}</p>
                          <Button onClick={() => setCatalogAttempt(value => value + 1)}>重新读取作品列表</Button>
                        </>
                      ) : !catalog ? <p role="status" className="text-ui text-ink-2">正在读取作品列表…</p> : (
                        <>
                          {!facts.exists && catalog.projects.length > 0 && (
                            <div role="group" aria-label="作品起步方式" className="flex flex-wrap gap-2">
                              {(['existing', 'new'] as const).map((mode) => (
                                <Button
                                  key={mode} size="sm" variant={projectMode === mode ? 'secondary' : 'quiet'}
                                  aria-pressed={projectMode === mode} disabled={locked || needsCheck}
                                  onClick={() => { setProjectMode(mode); setError(null); }}
                                >
                                  {mode === 'existing' ? '打开已有作品' : '新建作品'}
                                </Button>
                              ))}
                            </div>
                          )}
                          {openingExisting ? (
                            <fieldset className="space-y-2">
                              <legend className="mb-2 text-ui font-medium">选择已有作品</legend>
                              {catalog.projects.map(project => (
                                <label key={project.id} className="flex min-h-11 cursor-pointer items-center gap-3 rounded-control bg-field px-3 py-2 text-ui">
                                  <input type="radio" name="existing-project" value={project.id} checked={selectedProject === project.id} onChange={() => setSelectedProject(project.id)} />
                                  <span className="min-w-0 break-words">{project.name}</span>
                                </label>
                              ))}
                            </fieldset>
                          ) : (
                            <form id={`${titleId}-project`} className="space-y-4" onSubmit={event => { event.preventDefault(); void saveProject(); }}>
                              <ProjectTextField
                                label="作品名称" value={name} inputRef={nameInput} onChange={setName} autoComplete="off"
                                disabled={busy || needsCheck} placeholder="先起个书名，之后可以改"
                              />
                              <ProjectTextField
                                label="作品简介（选填）" value={description} onChange={setDescription}
                                disabled={busy || needsCheck} placeholder="用一句话记下故事的起点"
                              />
                            </form>
                          )}
                        </>
                      )}
                    </section>
                  )}
                  <section hidden={step !== 'model'} inert={step !== 'model'} className="space-y-4">
                    <div className="setup-intro">
                      <h2>需要 AI 协作吗？</h2>
                      <p>{configuredModel ? `已配置模型 ${configuredModel}。可以直接开始写作。`
                        : 'AI 能帮你构思、起草和审校。也可以先自己写，之后再到设置里配置模型。'}</p>
                    </div>
                    {!showModel ? (
                      <Button variant="secondary" onClick={() => setShowModel(true)}>{configuredModel ? '查看 AI 配置' : '现在配置 AI'}</Button>
                    ) : (
                      <Suspense fallback={<p role="status" className="text-ui text-ink-2">正在准备 AI 配置…</p>}>
                        <ModelSettings projectId={projectId} embedded setupOnly onClose={() => {}} onDirtyChange={setModelDirty} />
                      </Suspense>
                    )}
                  </section>
                </>
              )}
              {error && <p role="alert" className="mt-4 break-words text-ui text-red">{error}</p>}
              {step === 'workspace' && notice && <p role="status" className="mt-4 text-ui text-ink-2">{notice}</p>}
            </div>
          </Modal.Body>
          {!leaving && (
            <Modal.Footer className="setup-footer flex shrink-0 flex-wrap items-center justify-between gap-2">
              {stepIndex > 0 && facts ? (
                <Button variant="quiet" disabled={locked || needsCheck} onClick={() => {
                  setError(null);
                  setup.setStep(STEPS[stepIndex - 1].id);
                }}>上一步</Button>
              ) : <Button variant="quiet" disabled={locked} onClick={close}>稍后设置</Button>}
              {facts && step === 'workspace' && (
                <Button variant="accent" disabled={!workspaceRoot || locked} onClick={() => { setError(null); setup.setStep('project'); }}>
                  使用此位置
                </Button>
              )}
              {facts && step === 'project' && (named ? (
                <Button variant="accent" onClick={() => setup.setStep('model')}>继续</Button>
              ) : needsCheck ? (
                <Button variant="accent" disabled={locked} onClick={() => void checkProject()}>
                  {busy ? '正在核对…' : '核对作品列表'}
                </Button>
              ) : openingExisting ? (
                <Button variant="accent" disabled={locked || !selectedProject || Boolean(catalogError)} onClick={() => {
                  setup.dismiss();
                  onOpenProject(selectedProject);
                }}>打开这本作品</Button>
              ) : (
                <Button type="submit" form={`${titleId}-project`} variant="accent" disabled={!name.trim() || !catalog || Boolean(catalogError) || locked}>
                  {busy ? '正在保存…' : facts.exists ? '保存名称并继续' : '创建作品并继续'}
                </Button>
              ))}
              {facts && step === 'model' && (
                <Button variant="accent" disabled={!named || locked} onClick={finish}>
                  {savingModel ? '正在保存 AI 配置…' : configuredModel ? '进入创作' : '先自己写，进入创作'}
                </Button>
              )}
            </Modal.Footer>
          )}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
