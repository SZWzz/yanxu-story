import type { ReactNode } from 'react';
import { Description, FieldError, Label, ListBox, Select } from '@heroui/react';

import './project-fields.css';

export interface ProjectSelectOption {
  id: string;
  label: string;
  disabled?: boolean;
}

export interface ProjectSelectProps {
  id?: string;
  label: string;
  ariaLabel?: string;
  value: string | null;
  options: readonly ProjectSelectOption[];
  onChange: (value: string | null) => void;
  description?: ReactNode;
  error?: ReactNode;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  labelClassName?: string;
  triggerClassName?: string;
  popoverClassName?: string;
}

/** A controlled single select; saved unknown IDs stay visible and cannot be overwritten silently. */
export function ProjectSelect({
  id,
  label,
  ariaLabel,
  value,
  options,
  onChange,
  description,
  error,
  placeholder = '选择',
  disabled = false,
  className = '',
  labelClassName = '',
  triggerClassName = '',
  popoverClassName = '',
}: ProjectSelectProps) {
  const selectedId = value === '' ? null : value;
  const knownOption = selectedId === null ? undefined : options.find((option) => option.id === selectedId);
  const displayOptions = selectedId !== null && !knownOption
    ? [
      ...options,
      { id: selectedId, label: `未识别的当前值（${selectedId}）`, disabled: true },
    ]
    : options;

  return (
    <Select
      id={id}
      value={selectedId}
      onChange={(next) => onChange(typeof next === 'string' ? next : null)}
      placeholder={placeholder}
      isDisabled={disabled}
      isInvalid={Boolean(error)}
      className={`w-full min-w-0 ${className}`}
      variant="secondary"
    >
      <Label className={`text-meta text-ink-3 ${labelClassName}`}>{label}</Label>
      <Select.Trigger
        aria-label={ariaLabel}
        className={`flex h-9 w-full min-w-0 items-center justify-between gap-2 rounded-control bg-field px-2 text-left text-ui text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${triggerClassName}`}
      >
        <Select.Value />
        <Select.Indicator />
      </Select.Trigger>
      <Select.Popover className={`rounded-control border border-line bg-surface p-1 shadow-raised ${popoverClassName}`}>
        <ListBox>
          {displayOptions.map((option) => (
            <ListBox.Item
              key={option.id}
              id={option.id}
              textValue={option.label}
              isDisabled={option.disabled}
              className="flex items-center justify-between gap-3 rounded-chip px-2 py-1.5 text-ui text-ink data-[focused=true]:bg-hover data-[selected=true]:bg-hover-2 data-[disabled=true]:opacity-60"
            >
              {option.label}
              <ListBox.ItemIndicator />
            </ListBox.Item>
          ))}
        </ListBox>
      </Select.Popover>
      {description ? <Description className="text-meta text-ink-3">{description}</Description> : null}
      {error ? <FieldError className="text-meta text-red">{error}</FieldError> : null}
    </Select>
  );
}
