import { createContext, useContext, useEffect, useRef } from 'react';

export type MaterialEditTarget = 'profile' | 'attributes';
export type MaterialEditAction = () => void;
export type RegisterMaterialEditAction = (target: MaterialEditTarget, action: MaterialEditAction) => () => void;

/** Scoped to one detail card. Commands still enter the existing draft coordinator. */
export const MaterialEditActionsContext = createContext<RegisterMaterialEditAction | null>(null);

export function useMaterialEditAction(target: MaterialEditTarget, action: MaterialEditAction, enabled: boolean) {
  const register = useContext(MaterialEditActionsContext);
  const current = useRef(action);
  current.current = action;
  useEffect(() => {
    if (!register || !enabled) return;
    return register(target, () => current.current());
  }, [register, target, enabled]);
}

export function focusMaterialEditor(element: HTMLElement | null) {
  window.requestAnimationFrame(() => {
    if (!element?.isConnected) return;
    element.scrollIntoView?.({ block: 'nearest' });
    element.querySelector<HTMLElement>('input:not([type="hidden"]):not(:disabled), textarea:not(:disabled)')?.focus({ preventScroll: true });
  });
}
