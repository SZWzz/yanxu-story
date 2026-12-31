import { auditing, type PlotSummary } from './types';

/** Follow durable summaries outside the canvas, including after a brief network interruption. */
export function watchPlotSummaries<T extends PlotSummary>(
  read: (signal: AbortSignal) => Promise<T[]>, receive: (rows: T[]) => void,
) {
  let timer: ReturnType<typeof setTimeout>;
  let controller: AbortController;
  let active = false;
  let failures = 0;
  const check = async () => {
    clearTimeout(timer);
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;
    try {
      const rows = await read(signal);
      if (signal.aborted) return;
      receive(rows);
      failures = 0;
      active = rows.some(row => auditing(row.audit_status) || row.status === 'drafting' || row.status === 'confirmed_pending');
      if (active) timer = setTimeout(check, 3000);
    } catch {
      if (!signal.aborted && (active || ++failures <= 2)) timer = setTimeout(check, 6000);
    }
  };
  window.addEventListener('online', check);
  window.addEventListener('focus', check);
  void check();
  return () => {
    controller.abort();
    clearTimeout(timer);
    window.removeEventListener('online', check);
    window.removeEventListener('focus', check);
  };
}
