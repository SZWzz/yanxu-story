import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { ProjectNumberField } from '../../components/forms/ProjectNumberField';
import { ProjectSwitch } from '../../components/forms/ProjectSwitch';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { fetchWordCount, saveWordCountTarget, type WordCountReport } from '../../services/delivery';
import { deleteProject } from '../../services/projects';
import { fetchStoryProject, saveStoryProject, type StoryProject } from '../../services/retrieval';
import { useLayoutStore, type NavRailMode } from '../../state/layout';
import { useThemeStore } from '../../state/theme';
import { useWritingPreferences } from '../../state/writingPreferences';
import { GroupFrame, settleSave, useSettingsResource } from './settingsShared';

const loadProject = (projectId: string) =>
  fetchStoryProject(projectId).then((result) =>
    result.kind === 'ok' ? { kind: 'ok' as const, settings: result.project } : result,
  );

function formatProjectTime(value: string | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleString('zh-CN') : value;
}

export function ProjectGroup({
  projectId,
  onDirtyChange,
  discardToken,
  onProjectDeleted,
}: {
  projectId: string;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
  onProjectDeleted?: () => void;
}) {
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<StoryProject>(
    projectId,
    loadProject,
  );
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [cadenceMode, setCadenceMode] = useState<'single_polish' | 'continuous_draft'>('single_polish');
  const [cadenceSaving, setCadenceSaving] = useState(false);
  const [cadenceNotice, setCadenceNotice] = useState<string | null>(null);
  const [cadenceError, setCadenceError] = useState<string | null>(null);
  const projectIdRef = useRef(projectId);
  const mountedRef = useRef(true);
  useEffect(() => {
    projectIdRef.current = projectId;
    setCadenceNotice(null);
    setCadenceError(null);
    setCadenceSaving(false);
  }, [projectId]);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const [wordCount, setWordCount] = useState<WordCountReport | null>(null);
  const [wordCountStatus, setWordCountStatus] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [wordCountError, setWordCountError] = useState('');
  const [targetWords, setTargetWords] = useState<number | null>(null);
  const [targetSaving, setTargetSaving] = useState(false);
  const [targetNotice, setTargetNotice] = useState<string | null>(null);
  const [targetError, setTargetError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleteUnknown, setDeleteUnknown] = useState(false);
  useEffect(() => {
    if (state.kind === 'ready') {
      setName(state.value.name);
      setDescription(state.value.description);
      setCadenceMode(state.value.draftingCadenceMode ?? 'single_polish');
    }
  }, [state]);
  useEffect(() => {
    let live = true;
    setWordCountStatus('loading');
    setWordCountError('');
    void fetchWordCount(projectId).then((result) => {
      if (!live) return;
      if (result.kind === 'ok') {
        setWordCount(result.report);
        setTargetWords(result.report.target?.words ?? null);
        setWordCountStatus('ready');
        return;
      }
      setWordCountStatus('failed');
      setWordCountError(result.kind === 'unauthorized'
        ? '需要登录才能读取字数。'
        : `字数读取失败：${authorErrorDetail(result.detail)}`);
    });
    return () => { live = false; };
  }, [projectId]);
  // 脏判定要在 early return 之前算完（hooks 不能被条件语句夹住）。
  const profileDirty = state.kind === 'ready' && (
    name !== state.value.name
    || description !== state.value.description
  );
  const targetDirty = wordCountStatus === 'ready' && (
    targetWords !== (wordCount?.target?.words ?? null)
  );
  useEffect(() => {
    onDirtyChange?.(profileDirty || targetDirty);
  }, [profileDirty, targetDirty, onDirtyChange]);
  useEffect(() => {
    if (discardToken === undefined || state.kind !== 'ready') return;
    setName(state.value.name);
    setDescription(state.value.description);
    setCadenceMode(state.value.draftingCadenceMode ?? 'single_polish');
    setTargetWords(wordCount?.target?.words ?? null);
    setTargetNotice(null);
    setTargetError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);
  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">正在读取项目信息…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">无法读取项目信息：{state.message}</p>;
  const value = state.value;
  const counts = value.counts;
  const blueprint = value.blueprint;
  const totalWords = wordCount?.total.words ?? null;
  const totalCharacters = wordCount?.total.characters ?? null;
  const targetWordsValue = wordCount?.target?.words ?? null;
  const progress = targetWordsValue && targetWordsValue > 0 && totalWords !== null
    ? Math.round((totalWords / targetWordsValue) * 100)
    : null;
  const save = () => {
    setSaving(true);
    void saveStoryProject(projectId, {
      name,
      description,
    }).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存。');
    });
  };
  const handleCadenceChange = (next: 'single_polish' | 'continuous_draft') => {
    if (cadenceSaving || next === cadenceMode) return;
    const prev = cadenceMode;
    const targetProjectId = projectId;
    setCadenceMode(next);
    setCadenceSaving(true);
    setCadenceNotice(null);
    setCadenceError(null);
    void saveStoryProject(targetProjectId, { draftingCadenceMode: next })
      .then((outcome) => {
        if (!mountedRef.current || projectIdRef.current !== targetProjectId) return;
        setCadenceSaving(false);
        if (outcome.kind === 'ok') {
          setState({ kind: 'ready', value: outcome.settings });
          setCadenceMode(outcome.settings.draftingCadenceMode ?? next);
          setCadenceNotice('已保存');
          return;
        }
        setCadenceMode(prev);
        setCadenceError(
          outcome.kind === 'unauthorized'
            ? '需要登录才能保存写作模式。'
            : outcome.kind === 'refused'
              ? `保存失败：${outcome.message}`
              : `保存失败：${authorErrorDetail(outcome.detail)}`,
        );
      })
      .catch(() => {
        if (!mountedRef.current || projectIdRef.current !== targetProjectId) return;
        setCadenceSaving(false);
        setCadenceMode(prev);
        setCadenceError('保存失败，请检查服务是否在线。');
      });
  };
  const saveTarget = async () => {
    setTargetSaving(true);
    setTargetNotice(null);
    setTargetError(null);
    const result = await saveWordCountTarget(projectId, {
      words: targetWords,
      characters: null,
    });
    setTargetSaving(false);
    if (result.kind === 'ok') {
      setWordCount((current) => current ? { ...current, target: result.target } : current);
      setTargetWords(result.target?.words ?? null);
      setTargetNotice('字数目标已保存。');
      return;
    }
    setTargetError(result.kind === 'unauthorized'
      ? '需要登录才能保存字数目标。'
      : `保存失败：${authorErrorDetail(result.detail)}`);
  };
  const clearTarget = async () => {
    setTargetSaving(true);
    setTargetNotice(null);
    setTargetError(null);
    const result = await saveWordCountTarget(projectId, null);
    setTargetSaving(false);
    if (result.kind === 'ok') {
      setWordCount((current) => current ? { ...current, target: null } : current);
      setTargetWords(null);
      setTargetNotice('已清除字数目标。');
      return;
    }
    setTargetError(result.kind === 'unauthorized'
      ? '需要登录才能清除字数目标。'
      : `清除失败：${authorErrorDetail(result.detail)}`);
  };
  return (
    <GroupFrame
      title="项目"
      notice={notice}
    >
      <section aria-label="项目基本信息" className="space-y-3">
        <ProjectTextField
          label="项目名字"
          name="project-name"
          value={name}
          onChange={setName}
        />
        <ProjectTextField
          label="项目简介"
          name="project-description"
          value={description}
          onChange={setDescription}
        />
        <div className="grid gap-2 sm:grid-cols-2">
          <div className="flex gap-2 text-ui">
            <span className="w-28 shrink-0 text-ink-3">项目编号</span>
            <span className="break-all">{value.id}{value.isImplicit ? '（还没命名）' : ''}</span>
          </div>
          <div className="flex gap-2 text-ui">
            <span className="w-28 shrink-0 text-ink-3">项目状态</span>
            <span>{value.isImplicit ? '未命名' : '已命名'}</span>
          </div>
          {value.createdAt ? (
            <div className="flex gap-2 text-ui">
              <span className="w-28 shrink-0 text-ink-3">创建时间</span>
              <span>{formatProjectTime(value.createdAt)}</span>
            </div>
          ) : null}
          {value.updatedAt ? (
            <div className="flex gap-2 text-ui">
              <span className="w-28 shrink-0 text-ink-3">更新时间</span>
              <span>{formatProjectTime(value.updatedAt)}</span>
            </div>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="accent" disabled={!profileDirty || saving || name.trim() === ''} onClick={save}>
            {saving ? '正在保存…' : '保存'}
          </Button>
        </div>
      </section>

      <section aria-label="写作模式" className="space-y-3 border-t border-line pt-4">
        <h3 className="text-ui font-semibold text-ink">写作模式</h3>
        <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-center" data-testid="drafting-cadence-mode-row">
          <span className="shrink-0 text-ui text-ink-2 sm:w-28">草稿节奏</span>
          <div className="min-w-0 max-w-full overflow-x-auto">
            <SegmentedControl
              ariaLabel="草稿节奏模式"
              options={['single_polish', 'continuous_draft'] as const}
              value={cadenceMode}
              disabled={cadenceSaving}
              labels={{
                single_polish: '逐章精修（默认）',
                continuous_draft: '连续草稿模式',
              }}
              onChange={(next) => handleCadenceChange(next)}
            />
          </div>
          {cadenceSaving ? (
            <span role="status" className="text-meta text-ink-3">保存中…</span>
          ) : cadenceNotice ? (
            <span role="status" data-testid="cadence-save-notice" className="text-meta text-green">{cadenceNotice}</span>
          ) : null}
        </div>
        {cadenceError ? (
          <p role="alert" data-testid="cadence-save-error" className="text-meta text-red">{cadenceError}</p>
        ) : null}
        <p className="text-meta text-ink-3">
          连续写草稿时，保存或定稿后可以直接写下一章。待做的章末回顾和需要留意的问题，随时可以在蓝图中查看。
        </p>
      </section>

      <section aria-label="项目概览" className="space-y-3 border-t border-line pt-4">
        <h3 className="text-ui font-semibold text-ink">项目概览</h3>
        {counts ? (
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {([
              ['章节', counts.chapters],
              ['文稿', counts.documents],
              ['对话', counts.conversations],
              ['人物与其他设定', counts.entities],
              ['关系', counts.relationships],
              ['事实', counts.facts],
              ['故事线', counts.threads],
              ['已采用蓝图', blueprint ? blueprint.chaptersAdopted : 0],
            ] as const).map(([label, count]) => (
              <div key={label} className="rounded-control border border-line-soft bg-field/70 px-3 py-2.5">
                <dt className="text-meta text-ink-3">{label}</dt>
                <dd className="mt-1 text-title font-semibold text-ink tabular-nums">{count}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-ui text-ink-3">项目统计暂不可用。</p>
        )}
        {blueprint ? (
          <p className="text-ui text-ink-2">
            全书蓝图：{blueprint.bookAdopted ? '已采用' : '未采用'} · 章节蓝图：{blueprint.chaptersAdopted} 章已采用
          </p>
        ) : null}
      </section>

      <section aria-label="全书字数目标" className="space-y-3 border-t border-line pt-4">
        <h3 className="text-ui font-semibold text-ink">全书字数</h3>
        {wordCountStatus === 'loading' ? (
          <p role="status" className="text-ui text-ink-3">正在读取全书字数…</p>
        ) : null}
        {wordCountStatus === 'failed' ? (
          <p role="alert" className="text-ui text-orange">{wordCountError}</p>
        ) : null}
        {wordCountStatus === 'ready' && wordCount ? (
          <>
            <p className="text-ui text-ink-2">
              当前 {totalWords?.toLocaleString('zh-CN') ?? '—'} 字
              {totalCharacters !== null ? `（${totalCharacters.toLocaleString('zh-CN')} 字符）` : ''}
              {targetWordsValue
                ? ` / 目标 ${targetWordsValue.toLocaleString('zh-CN')} 字${progress !== null ? `（${progress}%）` : ''}`
                : ' · 未设目标'}
            </p>
            <div className="max-w-[240px]">
              <ProjectNumberField
                label="目标字数"
                value={targetWords}
                minValue={0}
                suffix="字"
                onChange={(next) => setTargetWords(next === undefined ? null : next)}
              />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="accent" disabled={!targetDirty || targetSaving} onClick={() => void saveTarget()}>
                {targetSaving ? '正在保存…' : '保存目标'}
              </Button>
              <Button
                size="sm"
                variant="quiet"
                disabled={targetSaving || targetWordsValue === null}
                onClick={() => void clearTarget()}
              >
                清除目标
              </Button>
            </div>
            {targetNotice ? <p role="status" className="text-ui text-green">{targetNotice}</p> : null}
            {targetError ? <p role="alert" className="text-ui text-red">{targetError}</p> : null}
          </>
        ) : null}
      </section>

      <section aria-label="危险操作" className="space-y-3 border-t border-red/30 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-ui font-semibold text-red">危险操作</h3>
            <p className="text-meta text-ink-3">删除后将无法从项目列表打开这部作品。请先备份当前项目。</p>
          </div>
          {!deleteOpen ? (
            <Button
              size="sm"
              variant="quiet"
              className="border border-red/40 text-red hover:bg-red-tint"
              onClick={() => {
                setDeleteOpen(true);
                setDeleteConfirmText('');
                setDeleteError(null);
                setDeleteUnknown(false);
              }}
            >
              删除当前项目…
            </Button>
          ) : null}
        </div>
        {deleteOpen ? (
          <div className="space-y-3 rounded-card border border-red/40 bg-red-tint/30 p-3">
            <p className="text-meta text-ink">
              请输入项目名称 <strong className="font-mono">{value.name || value.id}</strong> 以确认删除。
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <input
                aria-label="确认项目名称"
                value={deleteConfirmText}
                onChange={(e) => setDeleteConfirmText(e.target.value)}
                placeholder={value.name || value.id}
                className="h-8 min-w-[200px] flex-1 rounded-control border border-red/40 bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-red"
              />
              <Button
                size="sm"
                variant="danger"
                disabled={deleting || deleteUnknown || deleteConfirmText.trim() !== (value.name || value.id)}
                onClick={() => {
                  setDeleting(true);
                  setDeleteError(null);
                  void deleteProject(projectId).then((res) => {
                    if (!mountedRef.current || projectIdRef.current !== projectId) return;
                    setDeleting(false);
                    if (res.kind !== 'ok') {
                      setDeleteUnknown(res.kind === 'failed');
                      setDeleteError(
                        res.kind === 'unauthorized'
                          ? '需要登录后才能删除项目。'
                          : res.kind === 'refused'
                            ? res.message
                            : '无法确认项目删除结果，请刷新项目列表核对。',
                      );
                      return;
                    }
                    setDeleteOpen(false);
                    if (onProjectDeleted) onProjectDeleted();
                    else window.location.assign('/');
                  });
                }}
              >
                {deleting ? '正在删除…' : '确认删除项目'}
              </Button>
              <Button size="sm" variant="quiet" disabled={deleting} onClick={() => setDeleteOpen(false)}>
                取消
              </Button>
            </div>
            {deleteError ? <p role="alert" className="text-meta text-red">{deleteError}</p> : null}
          </div>
        ) : null}
      </section>
    </GroupFrame>
  );
}

export function AppearanceGroup() {
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const sidebarCollapsed = useLayoutStore((state) => state.sidebarCollapsed);
  const setSidebarCollapsed = useLayoutStore((state) => state.setSidebarCollapsed);
  const navRailMode = useLayoutStore((state) => state.navRailMode);
  const setNavRailMode = useLayoutStore((state) => state.setNavRailMode);
  const dockWidthPx = useLayoutStore((state) => state.dockWidthPx);
  const setDockWidth = useLayoutStore((state) => state.setDockWidth);
  const dockSide = useLayoutStore((state) => state.dockSide);
  const setDockSide = useLayoutStore((state) => state.setDockSide);
  const writing = useWritingPreferences((state) => state.preferences);
  const updateWriting = useWritingPreferences((state) => state.update);
  const resetWriting = useWritingPreferences((state) => state.reset);
  const gapPx = writing.paragraphGap === 'large' ? '1.5em' : writing.paragraphGap === 'small' ? '0.75em' : '0px';

  return (
    <GroupFrame
      title="外观与排版"
      description="这些设置适用于所有项目。排版修改也会同步到文稿里的「阅读偏好」。"
      notice={null}
    >
      <div className="space-y-4">
        <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-center" data-testid="theme-row">
          <span className="shrink-0 text-ui text-ink-2 sm:w-28">主题</span>
          <div className="min-w-0 max-w-full overflow-x-auto">
            <SegmentedControl
              ariaLabel="主题"
              options={['浅色', '深色', '跟随系统']}
              value={theme === 'dark' ? '深色' : theme === 'system' ? '跟随系统' : '浅色'}
              onChange={(label) => setTheme(label === '深色' ? 'dark' : label === '跟随系统' ? 'system' : 'light')}
            />
          </div>
        </div>
        <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-center" data-testid="nav-rail-mode-row">
          <span className="shrink-0 text-ui text-ink-2 sm:w-28">主导航栏样式</span>
          <div className="min-w-0 max-w-full overflow-x-auto">
            <SegmentedControl
              ariaLabel="主导航栏样式"
              options={['auto', 'expanded', 'compact'] as const}
              value={navRailMode}
              labels={{ auto: '自动', expanded: '展开', compact: '紧凑' }}
              onChange={(next: NavRailMode) => setNavRailMode(next)}
            />
          </div>
        </div>
        <ProjectSwitch
          checked={sidebarCollapsed}
          onChange={setSidebarCollapsed}
          label="侧栏默认折叠"
        />
        <div className="max-w-[240px]">
          <ProjectNumberField
            label="文稿栏宽度"
            suffix="px"
            description="可设为 260–900 像素，也可以拖动文稿分隔条调整。"
            minValue={260}
            maxValue={900}
            value={dockWidthPx}
            onChange={(next) => setDockWidth(next ?? 0)}
          />
        </div>
        <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-center" data-testid="dock-side-row">
          <span className="shrink-0 text-ui text-ink-2 sm:w-28">文稿位置</span>
          <div className="min-w-0 max-w-full overflow-x-auto">
            <SegmentedControl
              ariaLabel="文稿栏停靠方向"
              options={['left', 'right'] as const}
              value={dockSide}
              labels={{ left: '写作区在左', right: '写作区在右' }}
              onChange={(side) => setDockSide(side)}
            />
          </div>
        </div>
      </div>

      <section aria-label="阅读与排版" className="mt-6 space-y-4 border-t border-line pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-ui font-semibold text-ink">阅读与排版</h3>
            <p className="text-meta text-ink-3">修改即时应用到正文编辑器，并可在下方预览效果。</p>
          </div>
          <Button size="sm" variant="secondary" onClick={resetWriting}>
            恢复默认排版
          </Button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          {([
            ['fontSize', '字号', [[16, '标准 · 16'], [18, '较大 · 18'], [20, '大号 · 20']]],
            ['lineHeight', '行距', [[1.7, '紧凑 · 1.7'], [1.9, '舒展 · 1.9'], [2.2, '宽松 · 2.2']]],
            ['width', '正文宽度', [[640, '窄 · 640px'], [768, '标准 · 768px'], [896, '宽 · 896px']]],
          ] as const).map(([key, label, options]) => (
            <label key={key} className="flex flex-col gap-1">
              <span className="text-meta font-medium text-ink-2">{label}</span>
              <select
                aria-label={label}
                value={writing[key]}
                onChange={(event) => updateWriting({ [key]: Number(event.target.value) })}
                className="h-9 rounded-control border border-line-strong bg-field px-2.5 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {options.map(([value, text]) => (
                  <option key={value} value={value}>{text}</option>
                ))}
              </select>
            </label>
          ))}
          <label className="flex flex-col gap-1">
            <span className="text-meta font-medium text-ink-2">段间距</span>
            <select
              aria-label="段间距"
              value={writing.paragraphGap}
              onChange={(event) => updateWriting({
                paragraphGap: event.target.value === 'small' ? 'small' : event.target.value === 'large' ? 'large' : 'none',
              })}
              className="h-9 rounded-control border border-line-strong bg-field px-2.5 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <option value="none">按行高</option>
              <option value="small">略松</option>
              <option value="large">明显分段</option>
            </select>
          </label>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <ProjectSwitch
            checked={writing.indentFirstLine}
            onChange={(checked) => updateWriting({ indentFirstLine: checked })}
            label="首行缩进"
            description="正文段落缩进两字"
          />
          <ProjectSwitch
            checked={writing.typewriter}
            onChange={(checked) => updateWriting({ typewriter: checked })}
            label="打字机模式"
            description="光标行居中显示"
          />
          <ProjectSwitch
            checked={writing.focusParagraph}
            onChange={(checked) => updateWriting({ focusParagraph: checked })}
            label="聚焦段落"
            description="淡化非当前段落"
          />
        </div>

        <div className="rounded-card border border-line bg-page p-4">
          <p className="mb-2 text-meta font-medium text-ink-3">实时排版预览</p>
          <div
            data-testid="appearance-typography-preview"
            className="mx-auto transition-all duration-150"
            style={{
              fontSize: `${writing.fontSize}px`,
              lineHeight: String(writing.lineHeight),
              maxWidth: `${writing.width}px`,
            }}
          >
            <p
              className="text-ink"
              style={{
                textIndent: writing.indentFirstLine ? '2em' : '0',
                marginBottom: gapPx,
              }}
            >
              傍晚的驿站灯火刚亮，雨丝斜斜掠过青石檐角。她收起那封尚未拆封的信，指尖停在火漆的裂纹上，听见马蹄声从北坡缓缓驶近。
            </p>
            <p
              className={writing.focusParagraph ? 'text-ink opacity-35 transition-opacity' : 'text-ink'}
              style={{
                textIndent: writing.indentFirstLine ? '2em' : '0',
              }}
            >
              “如果今晚他不来，我们就按原计划先回城。”同行的人把风灯往桌心推了半寸，低声说道。窗外的雾气正顺着石阶往上漫。
            </p>
          </div>
        </div>
      </section>
    </GroupFrame>
  );
}
