import type { FocusEventHandler, HTMLInputTypeAttribute, InputHTMLAttributes, ReactNode, Ref } from 'react';
import { Description, FieldError, Input, Label, TextField } from '@heroui/react';

import { PROJECT_FIELD_CLASS, PROJECT_FIELD_LABEL_CLASS, PROJECT_FIELD_DESCRIPTION_CLASS } from './fieldStyles';
import { cn } from '../../lib/utils';
import './project-fields.css';

export interface ProjectTextFieldProps {
  id?: string;
  name?: string;
  ariaLabel?: string;
  label: string;
  value?: string;
  defaultValue?: string;
  onChange?: (value: string) => void;
  description?: ReactNode;
  error?: ReactNode;
  invalid?: boolean;
  type?: HTMLInputTypeAttribute;
  placeholder?: string;
  autoComplete?: string;
  inputMode?: InputHTMLAttributes<HTMLInputElement>['inputMode'];
  maxLength?: number;
  min?: number | string;
  max?: number | string;
  step?: number | string;
  disabled?: boolean;
  readOnly?: boolean;
  required?: boolean;
  autoFocus?: boolean;
  inputRef?: Ref<HTMLInputElement>;
  className?: string;
  labelClassName?: string;
  inputClassName?: string;
  inputRowClassName?: string;
  beforeInput?: ReactNode;
  inputTrailing?: ReactNode;
  onBlur?: FocusEventHandler<HTMLInputElement>;
  onKeyDown?: InputHTMLAttributes<HTMLInputElement>['onKeyDown'];
}

/** Controlled text input with one label and explicitly associated help/error text. */
export function ProjectTextField({
  id,
  name,
  ariaLabel,
  label,
  value,
  defaultValue,
  onChange,
  description,
  error,
  invalid: invalidProp = false,
  type = 'text',
  placeholder,
  autoComplete,
  inputMode,
  maxLength,
  min,
  max,
  step,
  disabled = false,
  readOnly = false,
  required = false,
  autoFocus = false,
  inputRef,
  className = '',
  labelClassName = '',
  inputClassName = '',
  inputRowClassName = '',
  beforeInput,
  inputTrailing,
  onBlur,
  onKeyDown,
}: ProjectTextFieldProps) {
  const invalid = Boolean(error);
  const ariaInvalid = invalid || invalidProp;
  const fieldValueProps = value === undefined ? { defaultValue } : { value };

  return (
    <TextField
      id={id}
      name={name}
      {...fieldValueProps}
      onChange={onChange}
      isDisabled={disabled}
      isReadOnly={readOnly}
      isRequired={required}
      isInvalid={invalid}
      className={`flex min-w-0 flex-col gap-1 ${className}`}
    >
      <Label className={cn(PROJECT_FIELD_LABEL_CLASS, labelClassName)}>{label}</Label>
      {beforeInput}
      <div className={`flex min-w-0 ${inputRowClassName}`}>
        <Input
          ref={inputRef}
          aria-label={ariaLabel}
          aria-invalid={ariaInvalid || undefined}
          type={type}
          placeholder={placeholder}
          autoComplete={autoComplete}
          inputMode={inputMode}
          maxLength={maxLength}
          min={min}
          max={max}
          step={step}
          autoFocus={autoFocus}
          onBlur={onBlur}
          onKeyDown={onKeyDown}
          className={cn(PROJECT_FIELD_CLASS, 'h-9 w-full min-w-0 px-3', inputClassName)}
        />
        {inputTrailing}
      </div>
      {description ? <Description className={PROJECT_FIELD_DESCRIPTION_CLASS}>{description}</Description> : null}
      {error ? <FieldError className="text-ui leading-5 text-red">{error}</FieldError> : null}
    </TextField>
  );
}
