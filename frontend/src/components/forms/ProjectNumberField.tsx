import type { FocusEventHandler, ReactNode } from 'react';
import { Description, FieldError, Label, NumberField } from '@heroui/react';

import { PROJECT_FIELD_CLASS, PROJECT_FIELD_LABEL_CLASS, PROJECT_FIELD_DESCRIPTION_CLASS } from './fieldStyles';
import { cn } from '../../lib/utils';
import './project-fields.css';

export interface ProjectNumberFieldProps {
  id?: string;
  name?: string;
  ariaLabel?: string;
  label: string;
  value?: number | null;
  defaultValue?: number;
  onChange?: (value: number | undefined) => void;
  onBlur?: FocusEventHandler<HTMLInputElement>;
  description?: ReactNode;
  /** 单位或固定尾注（如 `px`）；数字本身对作者没有意义时不能只给一个裸数。 */
  suffix?: ReactNode;
  error?: ReactNode;
  invalid?: boolean;
  minValue?: number;
  maxValue?: number;
  step?: number;
  disabled?: boolean;
  readOnly?: boolean;
  required?: boolean;
  autoFocus?: boolean;
  className?: string;
}

/** NumberField with Yanxu's compact field style and accessible help/error wiring. */
export function ProjectNumberField({
  id,
  name,
  ariaLabel,
  label,
  value,
  defaultValue,
  onChange,
  onBlur,
  description,
  suffix,
  error,
  invalid: invalidProp = false,
  minValue,
  maxValue,
  step,
  disabled = false,
  readOnly = false,
  required = false,
  autoFocus = false,
  className = '',
}: ProjectNumberFieldProps) {
  const invalid = Boolean(error);
  const ariaInvalid = invalid || invalidProp;
  const fieldValueProps = value === undefined
    ? { defaultValue }
    : { value: value === null ? Number.NaN : value };
  const handleChange = (next: number) => {
    onChange?.(Number.isFinite(next) ? next : undefined);
  };

  return (
    <NumberField
      id={id}
      name={name}
      {...fieldValueProps}
      onChange={handleChange}
      minValue={minValue}
      maxValue={maxValue}
      step={step}
      isDisabled={disabled}
      isReadOnly={readOnly}
      isRequired={required}
      isInvalid={ariaInvalid}
      className={`flex min-w-0 flex-col gap-1 ${className}`}
    >
      <Label className={PROJECT_FIELD_LABEL_CLASS}>{label}</Label>
      <NumberField.Group className={cn(PROJECT_FIELD_CLASS, 'flex h-9 w-full min-w-0 items-center px-3 focus-within:ring-2 focus-within:ring-accent')}>
        <NumberField.Input
          aria-label={ariaLabel}
          aria-invalid={ariaInvalid || undefined}
          autoFocus={autoFocus}
          onBlur={onBlur}
          className="h-full w-full min-w-0 flex-1 rounded-none border-0 bg-transparent p-0 text-ui text-ink shadow-none outline-none focus-visible:outline-none focus-visible:ring-0"
        />
        {suffix ? <span className="shrink-0 text-meta text-ink-3">{suffix}</span> : null}
      </NumberField.Group>
      {description ? <Description className={PROJECT_FIELD_DESCRIPTION_CLASS}>{description}</Description> : null}
      {error ? <FieldError className="text-ui leading-5 text-red">{error}</FieldError> : null}
    </NumberField>
  );
}
