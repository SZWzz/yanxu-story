import { useLayoutEffect, useRef } from 'react';
import {
  Button as HeroButton,
  Description,
  Popover,
  Radio,
  RadioGroup,
  SearchField,
} from '@heroui/react';
import { Book } from 'iconoir-react';

import type { AgentContextSuggestion } from '../../services/agent';
import type { StoryPositionRow } from '../../services/story';
import { COMPOSER_TOOL_CONTROL, COMPOSER_TOOL_ICON } from './composerToolStyles';
import './composer-popovers.css';

type KnowledgeMode = 'author' | 'character' | 'inherit';
type KnowledgeScopeChoice = 'author' | 'inherit' | AgentContextSuggestion;
type SuggestionStatus = 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized';

export default function KnowledgeScopePopover({
  characters,
  compactLabel,
  collaboration,
  fullLabel,
  hasMore,
  mode,
  onClose,
  onQueryChange,
  onRetry,
  onSelect,
  onStoryPositionChange,
  positionsStatus = 'idle',
  query,
  selectedViewer,
  status,
  storyPositionId = '',
  storyPositions = [],
}: {
  characters: AgentContextSuggestion[];
  compactLabel?: string;
  fullLabel: string;
  collaboration?: React.ReactNode;
  hasMore: boolean;
  mode: KnowledgeMode;
  onClose: () => void;
  onQueryChange: (value: string) => void;
  onRetry: () => void;
  onSelect: (choice: KnowledgeScopeChoice) => void;
  onStoryPositionChange?: (positionId: string) => void;
  positionsStatus?: SuggestionStatus;
  query: string;
  selectedViewer: AgentContextSuggestion | null;
  status: SuggestionStatus;
  storyPositionId?: string;
  storyPositions?: StoryPositionRow[];
}) {
  const searchRef = useRef<HTMLInputElement>(null);
  const selectedValue = mode === 'author'
    ? 'author'
    : mode === 'inherit'
      ? 'inherit'
      : mode === 'character' && selectedViewer
        ? selectedViewer.sourceId
        : '';

  useLayoutEffect(() => {
    searchRef.current?.focus({ preventScroll: true });
  }, []);

  function selectValue(value: string) {
    if (value === 'author') {
      onSelect('author');
      return;
    }
    if (value === 'inherit') {
      onSelect('inherit');
      return;
    }
    const character = characters.find((item) => item.sourceId === value && item.selectable);
    if (character) onSelect(character);
  }

  function handleRadioKeyDownCapture(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      const radios = Array.from(
        event.currentTarget.querySelectorAll<HTMLInputElement>('input[type="radio"]:not(:disabled)'),
      );
      if (radios.length === 0) return;
      event.preventDefault();
      event.stopPropagation();
      const activeIndex = radios.indexOf(document.activeElement as HTMLInputElement);
      const delta = event.key === 'ArrowDown' || event.key === 'ArrowRight' ? 1 : -1;
      const nextIndex = activeIndex < 0 ? 0 : (activeIndex + delta + radios.length) % radios.length;
      radios[nextIndex]?.focus();
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      const target = document.activeElement as HTMLInputElement | null;
      if (target?.type === 'radio' && !target.disabled && event.currentTarget.contains(target)) {
        event.preventDefault();
        event.stopPropagation();
        selectValue(target.value);
      }
    }
  }

  return (
    <span className="absolute inset-0 z-50">
      <Popover isOpen onOpenChange={(isOpen) => { if (!isOpen) onClose(); }}>
        <Popover.Trigger>
          <HeroButton
            type="button"
            size="sm"
            variant="tertiary"
            data-testid="knowledge-scope-popover-trigger"
            aria-label={`本次知识范围：${fullLabel}`}
            aria-haspopup="dialog"
            className={`${COMPOSER_TOOL_CONTROL} min-w-0 max-w-36 border-line-strong bg-hover text-ink`}
          >
            <Book aria-hidden className={COMPOSER_TOOL_ICON} />
            <span className="truncate">{compactLabel ?? fullLabel}</span>
          </HeroButton>
        </Popover.Trigger>
        <Popover.Content
          placement="top start"
          offset={8}
          shouldFlip
          className="w-[min(360px,calc(100vw-16px))] max-h-[calc(100dvh-16px)] overflow-hidden rounded-window bg-surface p-0 text-ink shadow-overlay"
        >
          <Popover.Dialog
            aria-label="选择本次知识范围"
            data-testid="knowledge-scope-dialog"
            className="max-h-[calc(100dvh-16px)] overflow-y-auto p-3 outline-none"
          >
            <div
              onKeyDownCapture={(event) => {
                if (event.key !== 'Escape') return;
                event.preventDefault();
                event.stopPropagation();
                onClose();
              }}
            >
              <header className="flex min-h-8 items-start justify-between gap-3 border-b border-line-soft px-1 pb-2">
                <div className="min-w-0">
                  <Popover.Heading className="text-ui font-medium text-ink">本次知识范围</Popover.Heading>
                  <p className="mt-1 inline-block max-w-full break-words rounded-chip bg-inset px-2 py-0.5 text-meta text-ink-2">
                    当前视角：{fullLabel}
                  </p>
                </div>
                <HeroButton
                  type="button"
                  size="sm"
                  variant="ghost"
                  aria-label="关闭知识范围菜单"
                  className="size-7 shrink-0 rounded-full p-0 text-ink-3 hover:bg-hover hover:text-ink"
                  onPress={onClose}
                >
                  ×
                </HeroButton>
              </header>
              {collaboration}

              <section aria-label="人物视角筛选" className="mt-3">
                <h3 className="mb-2 px-1 text-meta font-medium text-ink-3">人物视角</h3>
                <SearchField
                  aria-label="搜索人物视角"
                  value={query}
                  onChange={onQueryChange}
                  variant="secondary"
                  className="composer-scope-search"
                >
                  <SearchField.Group className="flex h-9 w-full items-center gap-2 rounded-control border border-line bg-field px-2.5 focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20">
                    <SearchField.SearchIcon className="size-4 shrink-0 text-ink-3" />
                    <SearchField.Input
                      ref={searchRef}
                      aria-label="搜索人物视角"
                      data-testid="knowledge-scope-search"
                      placeholder="搜索人物…"
                      className="min-w-0 flex-1 border-0 bg-transparent p-0 text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:outline-none"
                    />
                    <SearchField.ClearButton aria-label="清空人物搜索" className="shrink-0 text-ink-3" />
                  </SearchField.Group>
                </SearchField>

                <div className="mt-2 max-h-48 overflow-y-auto" aria-live="polite" onKeyDownCapture={handleRadioKeyDownCapture}>
                  <RadioGroup
                    aria-label="人物视角"
                    value={selectedValue}
                    onChange={selectValue}
                    className="gap-1"
                  >
                    <div onClick={(event) => {
                      if (!(event.target as Element).closest('[data-slot="radio-content"]')) onSelect('inherit');
                    }}>
                    <Radio value="inherit" className="composer-scope-option">
                      <Radio.Content className="w-full text-left">
                        <Radio.Control>
                          <Radio.Indicator />
                        </Radio.Control>
                        <span className="min-w-0 font-medium">跟随任务默认</span>
                      </Radio.Content>
                      <Description>
                        按当前任务或章节默认规则自动判断
                      </Description>
                    </Radio>
                    </div>

                    <div onClick={(event) => {
                      if (!(event.target as Element).closest('[data-slot="radio-content"]')) onSelect('author');
                    }}>
                    <Radio value="author" className="composer-scope-option">
                      <Radio.Content className="w-full text-left">
                        <Radio.Control>
                          <Radio.Indicator />
                        </Radio.Control>
                        <span className="min-w-0 font-medium">作者</span>
                      </Radio.Content>
                      <Description>
                        按作者可用资料回答
                      </Description>
                    </Radio>
                    </div>

                    {status === 'loading' ? <p role="status" className="px-2 py-2 text-ui leading-5 text-ink-2">正在读取人物…</p> : null}
                    {status === 'unauthorized' ? <p role="status" className="px-2 py-2 text-ui leading-5 text-ink-2">登录后才能选择人物视角。</p> : null}
                    {status === 'failed' ? (
                      <div className="flex items-center justify-between gap-2 px-2 py-2 text-ui leading-5 text-orange">
                        <span>人物列表暂时读不到。</span>
                        <HeroButton
                          type="button"
                          size="sm"
                          variant="tertiary"
                          className="shrink-0 px-2 py-1 text-ink-2 hover:bg-hover"
                          onPress={onRetry}
                        >
                          重试
                        </HeroButton>
                      </div>
                    ) : null}
                    {status === 'ready' && characters.length === 0 ? (
                      <p className="px-2 py-2 text-ui leading-5 text-ink-2">
                        {query.trim() ? '没有找到这个人物。' : '暂时没有可选人物。'}
                      </p>
                    ) : null}
                    {status === 'ready' ? characters.map((character) => (
                      <Radio
                        key={character.sourceId}
                        value={character.sourceId}
                        aria-label={`以${character.label}为人物视角`}
                        isDisabled={!character.selectable}
                        className="composer-scope-option"
                      >
                        <Radio.Content className="w-full text-left">
                          <Radio.Control>
                            <Radio.Indicator />
                          </Radio.Control>
                          <span className="min-w-0 break-words font-medium">{character.label}</span>
                        </Radio.Content>
                      </Radio>
                    )) : null}
                  </RadioGroup>
                  {status === 'ready' && hasMore ? (
                    <p className="px-2 py-2 text-ui leading-5 text-ink-2">人物较多，可输入姓名缩小范围。</p>
                  ) : null}
                </div>
              </section>

              {mode === 'character' && onStoryPositionChange ? (
                <section
                  data-testid="pov-time-position-section"
                  className="mt-3 border-t border-line-soft px-1 pt-3"
                >
                  <label
                    htmlFor="pov-story-position-select"
                    className="mb-2 block text-meta font-medium text-ink-3"
                  >
                    故事时间点（可选）
                  </label>
                  <select
                    id="pov-story-position-select"
                    aria-label="人物视角故事时间点"
                    data-testid="pov-story-position-select"
                    value={storyPositionId}
                    disabled={positionsStatus === 'loading' || positionsStatus === 'unauthorized' || positionsStatus === 'failed'}
                    onChange={(event) => onStoryPositionChange(event.target.value)}
                    className="h-9 w-full rounded-control border border-line bg-field px-2.5 text-ui text-ink outline-none focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
                  >
                    <option value="">不限时间点（全部已发生）</option>
                    {storyPositions.map((position) => {
                      const label = position.label || position.id;
                      return (
                        <option key={position.id} value={position.id}>
                          {position.ordinal !== null ? `${position.ordinal} · ${label}` : label}
                        </option>
                      );
                    })}
                  </select>
                  {positionsStatus === 'loading' ? (
                    <p role="status" className="mt-2 text-meta text-ink-3">正在读取故事时间点…</p>
                  ) : null}
                  {positionsStatus === 'unauthorized' ? (
                    <p role="status" className="mt-2 text-meta text-ink-2">登录后才能选择故事时间点。</p>
                  ) : null}
                  {positionsStatus === 'failed' ? (
                    <p role="status" className="mt-2 text-meta text-orange">故事时间点暂时读不到，不影响人物视角选择。</p>
                  ) : null}
                </section>
              ) : null}
            </div>
          </Popover.Dialog>
        </Popover.Content>
      </Popover>
    </span>
  );
}
