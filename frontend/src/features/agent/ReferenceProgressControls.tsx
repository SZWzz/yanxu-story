import { Label, ListBox, Select } from '@heroui/react';
import { NavArrowDown } from 'iconoir-react';
import { useEffect, useState } from 'react';

import type { StoryPositionRow } from '../../services/story';
import './composer-popovers.css';

const UNLIMITED_STORY_POSITION = '__unlimited_story_position__';
const SAME_AS_STORY_POSITION = '__same_as_story_position__';

function PositionSelect({
  label,
  value,
  options,
  disabled,
  onChange,
}: {
  label: string;
  value: string;
  options: Array<{ id: string; label: string }>;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    };
    // Own the nested popup even while focus is transferring into its portal.
    window.addEventListener('keydown', closeOnEscape, true);
    return () => window.removeEventListener('keydown', closeOnEscape, true);
  }, [open]);
  return (
    <Select
      value={value}
      isDisabled={disabled}
      isOpen={open}
      onOpenChange={setOpen}
      onChange={(nextValue) => onChange(typeof nextValue === 'string' ? nextValue : '')}
      className="composer-progress-select"
    >
      <Label>{label}</Label>
      <Select.Trigger
        aria-label={label}
        data-testid={`reference-progress-${label === '故事进度' ? 'story' : 'reader'}`}
        className="flex min-h-9 w-full min-w-0 items-center justify-between gap-2 rounded-control border border-line-soft bg-field px-2.5 text-left text-ui text-ink transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
      >
        <Select.Value className="min-w-0 flex-1 truncate" />
        <Select.Indicator aria-hidden className="shrink-0 text-ink-3">
          <NavArrowDown className="size-3.5" aria-hidden />
        </Select.Indicator>
      </Select.Trigger>
      <Select.Popover
        placement="top start"
        className="composer-progress-options max-h-[min(240px,calc(100dvh-24px))] w-[var(--trigger-width)] max-w-[calc(100vw-24px)] overflow-hidden rounded-card bg-surface p-1 text-ink shadow-raised"
      >
        <ListBox
          aria-label={`${label}选项`}
          className="max-h-[min(232px,calc(100dvh-32px))] overflow-y-auto outline-none"
        >
          {options.map((option) => (
            <ListBox.Item
              key={option.id}
              id={option.id}
              textValue={option.label}
              className="flex min-h-9 w-full items-center justify-between gap-2 rounded-control px-2.5 text-left text-ui text-ink data-[focused=true]:bg-hover data-[selected=true]:bg-accent-tint data-[selected=true]:text-accent-ink"
            >
              <span className="min-w-0 break-words whitespace-normal">{option.label}</span>
              <ListBox.ItemIndicator className="shrink-0 text-accent" />
            </ListBox.Item>
          ))}
        </ListBox>
      </Select.Popover>
    </Select>
  );
}

function positionOptions(positions: StoryPositionRow[]) {
  return positions.map((position) => ({
    id: position.id,
    label: position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`,
  }));
}

export function ReferenceProgressControls({
  storyPositionId,
  readerPositionId,
  storyPositions,
  disabled,
  onStoryPositionChange,
  onReaderPositionChange,
}: {
  storyPositionId: string;
  readerPositionId: string;
  storyPositions: StoryPositionRow[];
  disabled: boolean;
  onStoryPositionChange: (value: string) => void;
  onReaderPositionChange: (value: string) => void;
}) {
  const storyOptions = [
    { id: UNLIMITED_STORY_POSITION, label: '不限定故事进度' },
    ...positionOptions(storyPositions),
  ];
  const readerOptions = [
    { id: SAME_AS_STORY_POSITION, label: '与故事进度相同' },
    ...positionOptions(storyPositions),
  ];

  return (
    <>
      <PositionSelect
        label="故事进度"
        value={storyPositionId || UNLIMITED_STORY_POSITION}
        options={storyOptions}
        disabled={disabled}
        onChange={(value) => onStoryPositionChange(
          value === UNLIMITED_STORY_POSITION ? '' : value,
        )}
      />
      <PositionSelect
        label="读者已看到"
        value={readerPositionId || SAME_AS_STORY_POSITION}
        options={readerOptions}
        disabled={disabled}
        onChange={(value) => onReaderPositionChange(
          value === SAME_AS_STORY_POSITION ? '' : value,
        )}
      />
    </>
  );
}
