import type { AgentChildRunView } from '../../domain/agentStream';

export function childDisplayTitle(child: AgentChildRunView): string {
  return child.role?.trim() || child.subagent_type?.trim()
    || (child.profile === 'staged-collaboration' ? '写作助手' : '只读分析助手');
}

export interface ChildThread {
  child: AgentChildRunView;
  root: AgentChildRunView;
  name: string;
}

/** Keep branches distinct. Only explicit author replies fold into the previous picker entry. */
export function childThreads(runs: AgentChildRunView[]): ChildThread[] {
  if (!runs.length) return [];
  const byId = new Map(runs.map(run => [run.child_run_id, run]));
  const order = new Map(runs.map((run, index) => [run.child_run_id, index]));
  const continued = new Set(runs.filter(run => run.author_followup).map(run => run.continued_from_child_run_id));
  const threads = runs.filter(run => !continued.has(run.child_run_id)).map(child => {
    let root = child;
    const seen = new Set<string>();
    while (root.author_followup && root.continued_from_child_run_id && !seen.has(root.child_run_id)) {
      seen.add(root.child_run_id);
      const previous = byId.get(root.continued_from_child_run_id);
      if (!previous) break;
      root = previous;
    }
    return { child, root, name: childDisplayTitle(root) };
  }).sort((a, b) => order.get(a.root.child_run_id)! - order.get(b.root.child_run_id)!);

  // Number before splitting the timeline into batches, so labels also match the sidebar.
  const byName = new Map<string, ChildThread[]>();
  for (const thread of threads) {
    const group = byName.get(thread.name) ?? [];
    group.push(thread);
    byName.set(thread.name, group);
  }
  for (const group of byName.values()) {
    if (group.length > 1) group.forEach((thread, index) => { thread.name += ' ' + (index + 1); });
  }
  return threads;
}
