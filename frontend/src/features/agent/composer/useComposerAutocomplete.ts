import { useCallback, useMemo } from 'react';
import { parseSlashNamespace, type ComposerAutocompleteItem } from '../../../components/ui/ComposerAutocomplete';
import { flattenTree } from '../../../domain/tree';
import type { AgentSkillDescriptor } from '../../../services/agent';
import type { ModelSettings, SettingsStatus } from '../../../state/settings';
import { useTreeStore } from '../../../state/tree';
import { CONTEXT_KIND_KEYWORDS, CONTEXT_KIND_LABELS, MAX_SELECTED_SKILLS, WORKFLOWS } from '../composerSupport';
import { useComposerSuggestions } from './useComposerSuggestions';

interface AutocompleteOptions {
  projectId: string;
  sessionId: string | null;
  sessionTitle?: string;
  currentTargetChapterId: string | null;
  settings: ModelSettings | null;
  settingsStatus: SettingsStatus;
  selectedReasoningEffort: string | null;
  selectedSkills: AgentSkillDescriptor[];
  quotedCount: number;
  contextFor: () => Record<string, unknown>;
}

export function useComposerAutocomplete({
  projectId, sessionId, sessionTitle, currentTargetChapterId, settings, settingsStatus,
  selectedReasoningEffort, selectedSkills, quotedCount, contextFor,
}: AutocompleteOptions) {
  const { chapters, mentions, pov, skills, paletteTrigger, slashQuery, onAutocompleteQueryChange } =
    useComposerSuggestions(projectId, sessionId, contextFor);
  const { items: targetChapters, loading: targetChaptersLoading, hasMore: targetChaptersHasMore } = chapters;
  const { items: contextSuggestions, hasMore: contextSuggestionsHasMore } = mentions;
  const { items: povSuggestions, status: povSuggestionsStatus, error: povSuggestionsError } = pov;
  const { items: skillCatalog, status: skillCatalogStatus, error: skillCatalogError, query: skillQuery } = skills;
  // During a project switch the tree store changes its owner before the new
  // root arrives. Only list documents from a completed read for this project.
  const documentTree = useTreeStore(state => state.projectId === projectId && state.status === 'ready' ? state.tree : null);
  const targetDocuments = useMemo(
    () => flattenTree(documentTree?.root ?? []).filter((entry) => entry.kind === 'document' && entry.documentId),
    [documentTree],
  );
  const currentTargetChapter = targetChapters.find((chapter) => chapter.chapter_id === currentTargetChapterId);
  const currentTargetChapterLabel = currentTargetChapter?.title || sessionTitle || '本章';

  const extraSlashMatch = useCallback((query: string) => {
    const trimmed = query.trim();
    if (!trimmed) return false;
    const parsed = parseSlashNamespace(trimmed);
    const docNeedle = (parsed.namespace === 'target' ? parsed.arg : trimmed).toLocaleLowerCase();
    if (docNeedle && targetDocuments.some((entry) =>
      entry.kind === 'document' && `${entry.name} ${entry.path}`.toLocaleLowerCase().includes(docNeedle),
    )) return true;
    if (docNeedle && targetChapters.some((chapter) =>
      `${chapter.title} ${chapter.note_path}`.toLocaleLowerCase().includes(docNeedle),
    )) return true;
    if (
      paletteTrigger === '/' &&
      (skillCatalogStatus === 'loading' || povSuggestionsStatus === 'loading' || targetChaptersLoading)
    ) return true;
    return false;
  }, [paletteTrigger, povSuggestionsStatus, skillCatalogStatus, targetChapters, targetChaptersLoading, targetDocuments]);

  const isBinaryThinkingMode = Boolean(
    settings?.reasoningEffortOptions.some((option) => option.value === 'enabled'),
  );
  const reasoningControlLabel = isBinaryThinkingMode ? '思考模式' : '思考强度';
  const selectedReasoningEffortLabel = selectedReasoningEffort
    ? settings?.reasoningEffortOptions.find((option) => option.value === selectedReasoningEffort)?.label
      ?? selectedReasoningEffort
    : null;

  const slashItems = useMemo<ComposerAutocompleteItem[]>(() => {
    const parsedSlash = parseSlashNamespace(slashQuery);
    const activeSkillArg = parsedSlash.namespace === 'skill' ? parsedSlash.arg : slashQuery.trim();
    const skillRowsServerMatched = Boolean(activeSkillArg) && skillQuery === activeSkillArg;
    const skillsAtLimit = selectedSkills.length >= MAX_SELECTED_SKILLS;
    const rows: ComposerAutocompleteItem[] = WORKFLOWS.map((item) => ({
      id: `workflow:${item.key}`,
      label: item.label,
      description: item.hint,
      keywords: item.keywords,
      commandHint: item.commandHint,
      group: '写作任务',
      disabled: Boolean(item.needsSelection && quotedCount === 0),
    }));
    rows.push({
      id: 'creation:guide',
      label: '新作品起步',
      description: '先梳理蓝图，再按你的选择建立资料；也可以直接试写',
      keywords: ['guide', 'start', 'new', 'onboarding'],
      commandHint: '/guide',
      group: '创作起步',
    });
    // HUP-09：这是作者**显式**选择"先拟一份执行计划"，不是普通发送触发；普通问答不受影响。
    rows.push({
      id: 'plan:draft',
      label: '拟定执行计划',
      description: '先列出步骤和先后顺序，经你批准后再开始',
      keywords: ['plan'],
      commandHint: '/plan',
      group: '创作计划',
    });
    rows.push(
      {
        id: 'agent:pov:author',
        label: '知识范围 · 作者',
        description: '按作者掌握的资料回答，取消上一次的人物视角',
        keywords: ['pov', 'perspective', 'view', 'author'],
        commandHint: '/pov',
        group: '叙事视角',
      },
    );
    povSuggestions.forEach((suggestion) => rows.push({
      id: `agent:pov:${suggestion.sourceId}`,
      label: `知识范围 · 人物 · ${suggestion.label}`,
      description: `这次以${suggestion.label}为叙述视角`,
      keywords: ['pov', 'perspective', 'view', 'character'],
      group: '叙事视角',
      disabled: !suggestion.selectable,
    }));
    if (povSuggestionsStatus === 'loading') {
      rows.push({
        id: 'agent:pov:loading',
        label: '正在读取角色视角…',
        group: '叙事视角',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    } else if (povSuggestionsStatus === 'failed' || povSuggestionsStatus === 'unauthorized') {
      rows.push({
        id: 'agent:pov:unavailable',
        label: povSuggestionsError || '角色视角暂不可用',
        group: '叙事视角',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    } else if (povSuggestions.some((suggestion) => suggestion.kind === 'character') && povSuggestions.length >= 50) {
      rows.push({
        id: 'agent:pov:search-more',
        label: '人物较多；可在 / 中搜索具体人物',
        description: '搜索后从知识范围菜单明确选择',
        group: '叙事视角',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    rows.push({
      id: 'goal:create',
      label: '开启目标模式',
      description: '设定一个写作目标，在多轮对话中跟踪进度',
      keywords: ['goal', 'objective'],
      commandHint: '/goal',
      group: '创作计划',
    });
    rows.push({
      id: 'target:none',
      label: '未指定目标',
      description: '由当前写作任务决定是否生成可保存的稿件',
      keywords: ['target', 'none'],
      commandHint: '/target',
      group: '目标',
    });
    rows.push({
      id: currentTargetChapterId ? `target:chapter:${currentTargetChapterId}` : 'target:current-chapter',
      label: '本章',
      description: currentTargetChapterId
        ? `成果目标：${currentTargetChapterLabel}；不会创建或切换任务`
        : '请先选择章节或打开章节任务',
      keywords: ['target', 'chapter'],
      group: '目标',
      disabled: !currentTargetChapterId,
    });
    targetChapters.forEach((chapter, index) => {
      if (chapter.chapter_id === currentTargetChapterId) return;
      rows.push({
        id: `target:chapter:${chapter.chapter_id}`,
        label: `第 ${index + 1} 章 · ${chapter.title}`,
        description: chapter.note_path,
        keywords: ['target', 'chapter'],
        group: '目标',
      });
    });
    if (targetChaptersHasMore) {
      rows.push({
        id: 'target:chapter:more',
        label: '仅显示前 50 章，请输入关键字缩小范围',
        group: '目标',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    const targetDocNeedle = (parsedSlash.namespace === 'target' ? parsedSlash.arg : slashQuery.trim()).toLocaleLowerCase();
    const matchedDocuments = targetDocNeedle
      ? targetDocuments.filter((entry) =>
          entry.kind === 'document' &&
          `${entry.name} ${entry.path}`.toLocaleLowerCase().includes(targetDocNeedle),
        )
      : targetDocuments;
    matchedDocuments.slice(0, 12).forEach((entry) => {
      if (entry.kind !== 'document' || !entry.documentId) return;
      rows.push({
        id: `target:document:${entry.documentId}`,
        label: `文档 · ${entry.name}`,
        description: entry.path,
        keywords: ['target', 'doc', 'document'],
        group: '目标',
      });
    });
    if (!targetDocNeedle && targetDocuments.length > 12) {
      rows.push({
        id: 'target:document:more',
        label: `还有 ${targetDocuments.length - 12} 份文档；输入文档名过滤`,
        group: '目标',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    rows.push({
      id: 'target:chapter-details',
      label: '本章任务详情',
      description: '查看章节目标；创建或切换任务仍需明确操作',
      keywords: ['target', 'chapter', 'task'],
      group: '目标',
    });
    rows.push({
      id: 'agent:settings',
      label: 'AI 助手设置',
      description: '打开现有模型和 AI 助手设置',
      keywords: ['settings', 'model', 'config', 'provider', 'agent'],
      commandHint: '/settings',
      group: 'AI 助手',
    });
    rows.push({
      id: 'agent:compress-context',
      label: '整理对话',
      description: '先预览摘要，确认后助手才会在接下来的对话中使用',
      keywords: ['compact', 'compress', 'summarize', 'context', '压缩上下文'],
      commandHint: '/compact',
      group: 'AI 助手',
      disabled: sessionId === null,
    });
    const defaultReasoningValue = isBinaryThinkingMode
      ? settings?.effectiveReasoningEffort
      : settings?.reasoningEffort;
    const defaultReasoningLabel = settings?.reasoningEffortOptions.find(
      (option) => option.value === defaultReasoningValue,
    )?.label ?? defaultReasoningValue;
    const defaultReasoningDescription = defaultReasoningValue
      ? `当前模型默认：${defaultReasoningLabel}；仅对这条消息生效`
      : isBinaryThinkingMode ? '使用模型设置中的默认思考模式' : '使用模型设置中的默认档位';
    rows.push({
      id: 'agent:effort:default',
      label: `${reasoningControlLabel} · 使用模型默认`,
      description: defaultReasoningDescription,
      keywords: ['effort', 'thinking', 'reasoning', 'think', 'default'],
      commandHint: '/effort',
      group: 'AI 助手设置',
    });
    if (settingsStatus === 'ready' && settings) {
      settings.reasoningEffortOptions.forEach((option) => rows.push({
        id: `agent:effort:${option.value}`,
        label: `${reasoningControlLabel} · ${option.label}`,
        description: '仅对这条消息生效',
        keywords: ['effort', 'thinking', 'reasoning', 'think', option.value],
        group: 'AI 助手设置',
      }));
    }
    skillCatalog.forEach((skill) => {
      const alreadySelected = selectedSkills.some((item) => item.name === skill.name);
      rows.push({
        id: `agent:skill:${skill.name}`,
        label: `技能 · ${skill.name}`,
        description: skill.description,
        keywords: ['skill', 'skills', skill.name],
        serverMatched: skillRowsServerMatched,
        group: '助手技能',
        disabled: skillsAtLimit && !alreadySelected,
      });
    });
    if (skillsAtLimit) {
      rows.push({
        id: 'agent:skills-limit',
        label: `单次最多选择 ${MAX_SELECTED_SKILLS} 个技能`,
        group: '助手技能',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    if (skillCatalogStatus === 'loading') {
      rows.push({
        id: 'agent:skills-loading',
        label: '正在读取项目技能…',
        group: '助手技能',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    } else if (skillCatalogStatus === 'failed' || skillCatalogStatus === 'unauthorized') {
      rows.push({
        id: 'agent:skills-unavailable',
        label: skillCatalogError || '项目技能暂不可用',
        group: '助手技能',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    return rows;
  }, [
    currentTargetChapterId,
    currentTargetChapterLabel,
    quotedCount,
    settings,
    settingsStatus,
    sessionId,
    selectedSkills,
    skillCatalog,
    skillCatalogError,
    skillCatalogStatus,
    skillQuery,
    povSuggestions,
    povSuggestionsError,
    povSuggestionsStatus,
    targetChapters,
    targetChaptersHasMore,
    targetDocuments,
    slashQuery,
    isBinaryThinkingMode,
    reasoningControlLabel,
  ]);
  const mentionItems = useMemo<ComposerAutocompleteItem[]>(() => {
    const rows: ComposerAutocompleteItem[] = contextSuggestions.map((suggestion) => ({
      id: `source:${suggestion.sourceId}`,
      label: suggestion.label,
      displayToken: `@${suggestion.label}`,
      description: [
        suggestion.detail,
        suggestion.requiresConfirmation ? '选择后请在预览中核对当前版本' : '',
      ].filter(Boolean).join(' · '),
      keywords: CONTEXT_KIND_KEYWORDS[suggestion.kind],
      group: CONTEXT_KIND_LABELS[suggestion.kind],
      icon: suggestion.kind,
      disabled: !suggestion.selectable,
    }));
    if (contextSuggestionsHasMore) {
      rows.push({
        id: 'source:more',
        label: '仅显示前 50 项，请输入更多关键字缩小范围',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    return rows;
  }, [contextSuggestions, contextSuggestionsHasMore]);

  return {
    targetDocuments, targetChapters, currentTargetChapterLabel,
    contextSuggestions, povSuggestions, skillCatalog,
    reasoningControlLabel, selectedReasoningEffortLabel,
    autocomplete: {
      autocompleteItems: paletteTrigger === '/' ? slashItems : mentionItems,
      mentionAutocompleteItems: mentionItems,
      slashAutocompleteItems: slashItems,
      extraSlashMatch,
      onAutocompleteQueryChange,
      autocompleteLoading: paletteTrigger === '@' && mentions.status === 'loading',
      autocompleteError: paletteTrigger === '@' ? mentions.error : undefined,
    },
  };
}
