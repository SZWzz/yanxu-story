import type { RefObject } from 'react';
import { LAYOUT } from '../domain/layout';
import { useLayoutStore } from '../state/layout';

export function DockSeparator({ regionRef, maxDock, setDragging }: {
  regionRef: RefObject<HTMLDivElement | null>; maxDock: number; setDragging: (dragging: boolean) => void;
}) {
  const dockWidthPx = useLayoutStore(state => state.dockWidthPx);
  const dockSide = useLayoutStore(state => state.dockSide);
  const setDockWidth = useLayoutStore(state => state.setDockWidth);
  const resizeDockBy = useLayoutStore(state => state.resizeDockBy);
  // 分隔条按写作区在哪一边量宽：“右边那根”与“左边那根”拉的方向是反的，
  // 数值本身是同一个（从正文那一侧量到屏边）。
  const startDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const node = event.currentTarget;
    node.setPointerCapture(event.pointerId);
    setDragging(true);

    const move = (moveEvent: PointerEvent) => {
      const bounds = regionRef.current?.getBoundingClientRect();
      if (!bounds) return;
      setDockWidth(
        dockSide === 'left' ? moveEvent.clientX - bounds.left : bounds.right - moveEvent.clientX,
      );
    };
    const stop = () => {
      node.removeEventListener('pointermove', move);
      node.removeEventListener('pointerup', stop);
      node.removeEventListener('pointercancel', stop);
      if (node.hasPointerCapture(event.pointerId)) node.releasePointerCapture(event.pointerId);
      setDragging(false);
    };
    node.addEventListener('pointermove', move);
    node.addEventListener('pointerup', stop);
    node.addEventListener('pointercancel', stop);
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="调整文稿工作区宽度"
      aria-valuenow={dockWidthPx}
      aria-valuemin={LAYOUT.dockMinPx}
      aria-valuemax={maxDock}
      tabIndex={0}
      onPointerDown={startDrag}
      onKeyDown={(event) => {
        // 方向键跟着分隔条的几何走：靠右时向左拉是变宽，靠左时正好相反。
        // Home / End 不跟几何走，它们量的是「最窄 / 最宽」。
        if (event.key === 'ArrowLeft') {
          event.preventDefault();
          resizeDockBy(dockSide === 'left' ? -LAYOUT.resizeStepPx : LAYOUT.resizeStepPx);
        } else if (event.key === 'ArrowRight') {
          event.preventDefault();
          resizeDockBy(dockSide === 'left' ? LAYOUT.resizeStepPx : -LAYOUT.resizeStepPx);
        } else if (event.key === 'Home') {
          event.preventDefault();
          setDockWidth(LAYOUT.dockMinPx);
        } else if (event.key === 'End') {
          event.preventDefault();
          setDockWidth(maxDock);
        }
      }}
      className="w-2 shrink-0 cursor-col-resize touch-none rounded-full bg-line hover:bg-line-strong"
    />
  );
}
