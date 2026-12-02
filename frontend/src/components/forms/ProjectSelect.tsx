import type { ReactNode } from 'react';
import { Description, FieldError, Label, ListBox, Select } from '@heroui/react';

import { PROJECT_FIELD_CLASS, PROJECT_FIELD_LABEL_CLASS, PROJECT_FIELD_DESCRIPTION_CLASS } from './fieldStyles';
import { cn } from '../../lib/utils';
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
      className={cn('w-full min-w-0', className)}
      variant="secondary"
    >
      <Label className={cn(PROJECT_FIELD_LABEL_CLASS, labelClassName)}>{label}</Label>
      <Select.Trigger
        aria-label={ariaLabel}
        className={cn(PROJECT_FIELD_CLASS, 'flex h-9 w-full min-w-0 items-center justify-between gap-2 px-3 text-left', triggerClassName)}
      >
        <Select.Value className="text-ui leading-5" />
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
              className="project-field-option flex items-center justify-between gap-3 rounded-chip px-2 py-1.5 text-ui text-ink data-[focused=true]:bg-hover data-[selected=true]:bg-hover-2 data-[disabled=true]:opacity-60"
            >
              {option.label}
              <ListBox.ItemIndicator />
            </ListBox.Item>
          ))}
        </ListBox>
      </Select.Popover>
      {description ? <Description className={PROJECT_FIELD_DESCRIPTION_CLASS}>{description}</Description> : null}
      {error ? <FieldError className="text-ui leading-5 text-red">{error}</FieldError> : null}
    </Select>
  );
}
