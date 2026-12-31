export function UserPrompt({ text }: { text: string }) {
  if (!text) return null;
  return (
    <p className="max-w-[min(var(--answer-max),88%)] self-end rounded-card border border-accent-ring/35 bg-accent-tint/85 px-4 py-3 text-body whitespace-pre-wrap break-words text-ink">
      {text}
    </p>
  );
}
