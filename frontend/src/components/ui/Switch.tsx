import { useId } from 'react';

/** Ported from beautiful-ui `components/atoms/Switch.tsx` @ ff0f74d. */

export function Switch({
  checked,
  onChange,
  label,
  disabled = false,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  /** Required: `role="switch"` with no accessible name is unreadable. */
  label: string;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <span className="inline-flex items-center gap-2">
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`relative h-6 w-10 shrink-0 rounded-full transition-colors duration-200
          disabled:cursor-not-allowed disabled:opacity-50
          ${checked ? 'bg-ink' : 'bg-line-strong'}`}
      >
        <span
          aria-hidden
          className="absolute top-0.5 left-0.5 size-5 rounded-full bg-white
            shadow-[0_1px_2px_rgba(0,0,0,0.2)] transition-transform duration-200"
          style={{
            transform: checked ? 'translateX(16px)' : 'translateX(0)',
            transitionTimingFunction: 'cubic-bezier(0.23, 1, 0.32, 1)',
          }}
        />
      </button>
      {/* The state is also text, so it survives a colour-blind or monochrome read. */}
      <label htmlFor={id} className="text-[13px] text-ink-2 select-none">
        {checked ? '开' : '关'}
      </label>
    </span>
  );
}
