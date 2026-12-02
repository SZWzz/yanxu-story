import type { ReactNode } from 'react';
import { Description, Label, Switch } from '@heroui/react';

import { PROJECT_FIELD_DESCRIPTION_CLASS } from './fieldStyles';
import './project-fields.css';

export interface ProjectSwitchProps {
  id?: string;
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  description?: ReactNode;
  disabled?: boolean;
  className?: string;
}

/** Controlled boolean field for project settings; persistence stays with its caller. */
export function ProjectSwitch({
  id,
  label,
  checked,
  onChange,
  description,
  disabled = false,
  className = '',
}: ProjectSwitchProps) {
  return (
    <Switch
      id={id}
      isSelected={checked}
      onChange={onChange}
      isDisabled={disabled}
      className={`flex min-w-0 flex-col gap-1 text-ui text-ink ${className}`}
    >
      <Switch.Content className="flex min-w-0 items-center gap-3">
        <Switch.Control className="shrink-0">
          <Switch.Thumb />
        </Switch.Control>
        <Label className="text-ui text-ink">{label}</Label>
      </Switch.Content>
      {description ? <Description className={`pl-11 ${PROJECT_FIELD_DESCRIPTION_CLASS}`}>{description}</Description> : null}
    </Switch>
  );
}
