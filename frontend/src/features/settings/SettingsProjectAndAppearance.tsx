import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { ProjectNumberField } from '../../components/forms/ProjectNumberField';
import { ProjectSwitch } from '../../components/forms/ProjectSwitch';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { fetchWordCount, saveWordCountTarget, type WordCountReport } from '../../services/delivery';
import { fetchStoryProject, saveStoryProject, type StoryProject } from '../../services/retrieval';
import { useLayoutStore } from '../../state/layout';
import { useThemeStore } from '../../state/theme';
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
}: {
  projectId: string;
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
}) {
  const { state, setState, notice, setNotice, saving, setSaving } = useSettingsResource<StoryProject>(
    projectId,
    loadProject,
  );
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [wordCount, setWordCount] = useState<WordCountReport | null>(null);
  const [wordCountStatus, setWordCountStatus] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [wordCountError, setWordCountError] = useState('');
  const [targetWords, setTargetWords] = useState<number | null>(null);
  const [targetSaving, setTargetSaving] = useState(false);
  const [targetNotice, setTargetNotice] = useState<string | null>(null);
  const [targetError, setTargetError] = useState<string | null>(null);
  useEffect(() => {
    if (state.kind === 'ready') {
      setName(state.value.name);
      setDescription(state.value.description);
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
        : `字数读取失败：${result.detail}`);
    });
    return () => { live = false; };
  }, [projectId]);
  // 脏判定要在 early return 之前算完（hooks 不能被条件语句夹住）。
  const profileDirty = state.kind === 'ready' && (name !== state.value.name || description !== state.value.description);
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
    setTargetWords(wordCount?.target?.words ?? null);
    setTargetNotice(null);
    setTargetError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [discardToken]);
  if (state.kind === 'loading') return <p role="status" className="text-ui text-ink-3">读取项目中…</p>;
  if (state.kind === 'failed') return <p role="alert" className="text-ui text-red">项目读不到：{state.message}</p>;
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
    void saveStoryProject(projectId, { name, description }).then((outcome) => {
      setSaving(false);
      settleSave(outcome, setState, setNotice, '已保存。');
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
      : `保存失败：${result.detail}`);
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
      : `清除失败：${result.detail}`);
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
            <span className="w-28 shrink-0 text-ink-3">项目 id</span>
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
          <Button size="sm" disabled={!profileDirty || saving || name.trim() === ''} onClick={save}>
            {saving ? '正在保存…' : '保存'}
          </Button>
        </div>
      </section>

      <section aria-label="项目概览" className="space-y-3 border-t border-line pt-4">
        <h3 className="text-ui font-semibold text-ink">项目概览</h3>
        {counts ? (
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {([
              ['章节', counts.chapters],
              ['文稿', counts.documents],
              ['对话', counts.conversations],
              ['人物 / 实体', counts.entities],
              ['关系', counts.relationships],
              ['事实', counts.facts],
              ['故事线', counts.threads],
            ] as const).map(([label, count]) => (
              <div key={label} className="rounded-control bg-field px-3 py-2">
                <dt className="text-meta text-ink-3">{label}</dt>
                <dd className="text-title font-semibold text-ink tabular-nums">{count}</dd>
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
            <div className="grid gap-2 sm:grid-cols-2">
              <ProjectNumberField
                label="目标字数"
                value={targetWords}
                minValue={0}
                suffix="字"
                onChange={(next) => setTargetWords(next === undefined ? null : next)}
              />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" disabled={!targetDirty || targetSaving} onClick={() => void saveTarget()}>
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
    </GroupFrame>
  );
}

export function AppearanceGroup() {
  const theme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const sidebarCollapsed = useLayoutStore((state) => state.sidebarCollapsed);
  const setSidebarCollapsed = useLayoutStore((state) => state.setSidebarCollapsed);
  const dockWidthPx = useLayoutStore((state) => state.dockWidthPx);
  const setDockWidth = useLayoutStore((state) => state.setDockWidth);
  const dockSide = useLayoutStore((state) => state.dockSide);
  const setDockSide = useLayoutStore((state) => state.setDockSide);
  return (
    <GroupFrame
      title="外观"
      notice={null}
    >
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
      <ProjectSwitch
        checked={sidebarCollapsed}
        onChange={setSidebarCollapsed}
        label="侧栏默认折叠"
      />
      <ProjectNumberField
        label="文稿栏宽度"
        suffix="px"
        description="260–900 px；也可以直接拖动文稿分隔条。"
        minValue={260}
        maxValue={900}
        value={dockWidthPx}
        onChange={(next) => setDockWidth(next ?? 0)}
      />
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
    </GroupFrame>
  );
}
