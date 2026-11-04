import type { FocusEventHandler, ReactNode } from 'react';
import { Description, FieldError, Label, TextArea, TextField } from '@heroui/react';

import './project-fields.css';

export interface ProjectTextAreaFieldProps {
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
      <Label className={`text-meta text-ink-3 ${labelClassName}`}>{label}</Label>
      <TextArea
        aria-label={ariaLabel}
        aria-invalid={ariaInvalid || undefined}
        autoComplete={autoComplete}
        autoFocus={autoFocus}
        maxLength={maxLength}
        onBlur={onBlur}
        placeholder={placeholder}
        rows={rows}
        spellCheck={spellCheck}
        className={`textarea min-h-16 w-full min-w-0 resize-y rounded-chip border border-line bg-inset px-2 py-1.5 text-ui leading-5 text-ink placeholder:text-ink-3/70 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent ${textareaClassName}`}
      />
      {description ? <Description className="text-meta text-ink-3">{description}</Description> : null}
      {error ? <FieldError className="text-meta text-red">{error}</FieldError> : null}
    </TextField>
  );
}
