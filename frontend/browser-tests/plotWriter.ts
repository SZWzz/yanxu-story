import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';

export async function listen(server: Server) {
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return (server.address() as AddressInfo).port;
}

function plotContent(second: boolean) {
  const nodes = [{ id: 'boarding', title: '从跳板上船', action: '展示船票' }];
  if (second) nodes.push({ id: 'search', title: '寻找失踪的姐妹', action: '查看船册' });
  return {
    nodes,
    edges: second ? [{ id: 'cause', from: 'boarding', to: 'search', route_id: 'route', kind: 'cause', reason: '船册只存放在船舱里' }] : [],
    routes: [{ id: 'route', title: '主线', node_ids: nodes.map(node => node.id) }],
    selected_route_id: 'route',
  };
}

// The second tool call needs the graph ID returned by the first one. A static
// plan cannot supply it. Serve only the provider protocol on localhost.
export function localWriter(chapterId: string, edited: string, draft: string, incremental = false) {
  const prompts: string[] = [];
  const audits: string[] = [];
  let step = -1;
  const server = createServer(async (req, res) => {
    if (req.method === 'GET') {
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ object: 'list', data: [{ id: 'stub-writer', object: 'model' }] }));
      return;
    }
    let raw = '';
    req.setEncoding('utf8');
    for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    const prompt = JSON.stringify(body.messages);
    const auditing = prompt.includes('只读剧情图审查员');
    if (auditing) audits.push(prompt);
    else prompts.push(prompt);
    const result = prompt.replaceAll('\\', '').match(/"graph_id"\s*:\s*"([a-f0-9]{32})"/)?.[1];
    const name = step === -1 ? 'read_blueprint' : step < 2 ? 'stage_plot_graph' : 'request_plot_confirmation';
    const batch = incremental ? { scenes: step === 0
      ? [{ title: '从跳板上船', action: '展示船票' }]
      : [{ title: '寻找失踪的姐妹', action: '查看船册', reason: '船册只存放在船舱里' }] }
      : { content: plotContent(step === 1) };
    const args = step === -1 ? { scope_key: 'chapter:' + chapterId }
      : step === 0 ? { chapter_id: chapterId, ...batch }
      : { graph_id: result, expected_revision: step, ...(step === 1 ? batch : {}) };
    const tool = !auditing && step < 3;
    const delta = auditing ? { content: JSON.stringify({ issues: prompt.includes(edited) ? [] : [{
      node_id: incremental ? 'n1' : 'boarding', severity: 'medium', message: '跳板上有守卫，需要交代如何避开盘问。',
      suggestion: '改从水下潜入渡船。', patch: { title: edited },
    }] }) } : tool ? { tool_calls: [{ id: 'plot-' + step, type: 'function', function: {
      name, arguments: JSON.stringify(args),
    } }] } : { content: prompt.includes(edited) ? draft : '剧情走向已备好，请审阅。' };
    if (!auditing) step++;
    const base = { id: 'chatcmpl-plot', model: 'stub-writer', created: Math.floor(Date.now() / 1000) };
    const finish = tool ? 'tool_calls' : 'stop';
    if (body.stream) {
      res.setHeader('Content-Type', 'text/event-stream');
      const frame = (delta: object, finish_reason: string | null = null) => res.write('data: ' + JSON.stringify({
        ...base, object: 'chat.completion.chunk', choices: [{ index: 0, delta, finish_reason }],
      }) + '\n\n');
      frame({ role: 'assistant' });
      frame(tool ? { tool_calls: [{ ...delta.tool_calls![0], index: 0 }] } : delta);
      frame({}, finish);
      res.end('data: [DONE]\n\n');
    } else {
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ ...base, object: 'chat.completion',
        choices: [{ index: 0, message: { role: 'assistant', ...delta }, finish_reason: finish }],
      }));
    }
  });
  return { server, prompts, audits };
}
