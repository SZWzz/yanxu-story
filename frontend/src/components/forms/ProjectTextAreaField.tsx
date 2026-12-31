import type { FocusEventHandler, ReactNode, Ref } from 'react';
import { Description, FieldError, Label, TextArea, TextField } from '@heroui/react';

import { PROJECT_FIELD_CLASS, PROJECT_FIELD_LABEL_CLASS, PROJECT_FIELD_DESCRIPTION_CLASS } from './fieldStyles';
import { cn } from '../../lib/utils';
import './project-fields.css';

export interface ProjectTextAreaFieldProps {
  id?: string;
  textareaRef?: Ref<HTMLTextAreaElement>;
  name?: string;
  ariaLabel?: string;
  label: string;
  value?: string;
  defaultValue?: string;
  onChange?: (value: string) => void;
  description?: ReactNode;
  error?: ReactNode;
  invalid?: boolean;
  placeholder?: string;
  autoComplete?: string;
  spellCheck?: boolean;
  maxLength?: number;
  rows?: number;
  disabled?: boolean;
  readOnly?: boolean;
  required?: boolean;
  autoFocus?: boolean;
  className?: string;
  labelClassName?: string;
  textareaClassName?: string;
  onBlur?: FocusEventHandler<HTMLTextAreaElement>;
}

/** Controlled multiline text field with an associated label and help/error text. */
export function ProjectTextAreaField({
  id,
  name,
  ariaLabel,
  textareaRef,
  label,
  value,
  defaultValue,
  onChange,
  description,
  error,
  invalid: invalidProp = false,
  placeholder,
  autoComplete,
  spellCheck,
  maxLength,
  rows = 3,
  disabled = false,
  readOnly = false,
  required = false,
  autoFocus = false,
  className = '',
  labelClassName = '',
  textareaClassName = '',
  onBlur,
}: ProjectTextAreaFieldProps) {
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
      <TextArea
        ref={textareaRef}
        aria-label={ariaLabel}
        aria-invalid={ariaInvalid || undefined}
        autoComplete={autoComplete}
        autoFocus={autoFocus}
        maxLength={maxLength}
        onBlur={onBlur}
        placeholder={placeholder}
        rows={rows}
        spellCheck={spellCheck}
        className={cn(PROJECT_FIELD_CLASS, 'textarea min-h-16 w-full min-w-0 resize-y px-3 py-2', textareaClassName)}
      />
      {description ? <Description className={PROJECT_FIELD_DESCRIPTION_CLASS}>{description}</Description> : null}
      {error ? <FieldError className="text-ui leading-5 text-red">{error}</FieldError> : null}
    </TextField>
  );
}
