import type { ReactNode } from 'react';
import { ComboBox, Description, Input, Label, ListBox } from '@heroui/react';

import type { ProjectSelectOption } from './ProjectSelect';
import { PROJECT_FIELD_CLASS, PROJECT_FIELD_LABEL_CLASS, PROJECT_FIELD_DESCRIPTION_CLASS } from './fieldStyles';
import { cn } from '../../lib/utils';
import './project-fields.css';

export interface ProjectComboBoxProps {
  id?: string;
  label: string;
  ariaLabel?: string;
  value: string;
  options: readonly ProjectSelectOption[];
  onChange: (value: string) => void;
  description?: ReactNode;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
}

/** Controlled searchable catalog field that keeps author-entered values as text. */
export function ProjectComboBox({
  id,
  label,
  ariaLabel,
  value,
  options,
  onChange,
  description,
  placeholder = '搜索或输入',
  disabled = false,
  className = '',
}: ProjectComboBoxProps) {
  const selectedKey = options.some((option) => option.id === value) ? value : null;

  return (
    <ComboBox
      id={id}
      className={cn('w-full min-w-0', className)}
      allowsCustomValue
      allowsEmptyCollection
      isDisabled={disabled}
      inputValue={value}
      selectedKey={selectedKey}
      onInputChange={onChange}
      onSelectionChange={(key) => {
        if (typeof key === 'string') onChange(key);
      }}
    >
      <Label className={PROJECT_FIELD_LABEL_CLASS}>{label}</Label>
      <ComboBox.InputGroup className="project-combobox-group flex min-w-0">
        <Input
          aria-label={ariaLabel}
          placeholder={placeholder}
          className={cn(PROJECT_FIELD_CLASS, 'h-9 w-full min-w-0 px-3')}
        />
        <ComboBox.Trigger className="project-combobox-trigger" aria-label={ariaLabel ? `${ariaLabel}选项` : undefined} />
      </ComboBox.InputGroup>
      {description ? <Description className={PROJECT_FIELD_DESCRIPTION_CLASS}>{description}</Description> : null}
      <ComboBox.Popover className="rounded-control border border-line bg-surface p-1 shadow-raised">
        <ListBox>
          {options.map((option) => (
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
      </ComboBox.Popover>
    </ComboBox>
  );
}
