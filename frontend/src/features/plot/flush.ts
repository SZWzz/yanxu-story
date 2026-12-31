type Flush = (nodeIds: readonly string[]) => Promise<number>;
const editors = new Map<string, Flush>();
type Closed = { revision: number; ids: readonly string[]; blocked: boolean };
// 收栏时若有在途保存，保留结果和锚点，无需在内存里留整张图。
const closed = new Map<string, Closed>();

export function registerPlotFlush(projectId: string, sessionId: string, graphId: string, flush: Flush) {
  const key = JSON.stringify([projectId, sessionId, graphId]);
  closed.delete(key);
  editors.set(key, flush);
  return (result?: Closed) => {
    if (editors.get(key) !== flush) return;
    editors.delete(key);
    if (result) {
      closed.set(key, result);
      if (closed.size > 256) closed.delete(closed.keys().next().value!);
    }
  };
}

/** 对话只携带已落盘的版本号。未挂载时保留原始锚点，交给服务端核对。 */
export async function flushPlotForPrompt(
  projectId: string, sessionId: string, graphId: string, revision: number, nodeIds: readonly string[] = [],
) {
  const key = JSON.stringify([projectId, sessionId, graphId]);
  const flush = editors.get(key);
  if (flush) return flush(nodeIds);
  const last = closed.get(key);
  if (!last || revision > last.revision) return revision;
  if (last.blocked) throw new Error('上次离开时剧情图未保存，请先打开核对。');
  if (nodeIds.some(id => !last.ids.includes(id))) throw new Error('剧情节点已变化，请重新引用。');
  return last.revision;
}
