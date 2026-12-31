import { useLayoutEffect, useRef } from 'react';

// 只跨工作面保留少量插入点，不把手稿写进偏好或选中上次可能交给助手的文字。
const recent = new Map<string, { text: string; caret: number; top: number }>();

export function useWritingPosition(projectId: string | undefined, scope: string, visible: boolean) {
  const field = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const area = field.current;
    if (!projectId || !visible || !area) return;
    const key = JSON.stringify([projectId, scope]);
    const last = recent.get(key);
    if (last && last.text === area.value) {
      area.setSelectionRange(last.caret, last.caret);
      area.scrollTop = last.top;
    }
    const remember = () => {
      recent.delete(key);
      recent.set(key, { text: area.value, caret: area.selectionEnd, top: area.scrollTop });
      if (recent.size > 16) recent.delete(recent.keys().next().value!);
    };
    const events = ['select', 'scroll', 'input', 'blur', 'mouseup', 'keyup'];
    events.forEach(event => area.addEventListener(event, remember));
    return () => events.forEach(event => area.removeEventListener(event, remember));
  }, [projectId, scope, visible]);
  return field;
}
