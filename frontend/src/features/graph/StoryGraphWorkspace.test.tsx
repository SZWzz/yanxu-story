import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createRelationship,
  fetchRelationTypes,
  fetchStoryGraph,
  type StoryGraphProjection,
} from '../../services/story';
import { StoryGraphWorkspace } from './StoryGraphWorkspace';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchStoryGraph: vi.fn(),
  fetchRelationTypes: vi.fn(),
  createRelationship: vi.fn(),
}));

/**
 * 图谱工作面的合同不在“画得像不像”，在四条读法事实：
 * 1. 全量读法无参，节点/关系数与范围字样必须来自响应，不写死；
 * 2. 侧栏的「它指向 / 谁指向它」只能由这一次响应里的 edges 筛出来，不另开接口；
 * 3. 受限记录留在图上（虚线 + 身份未披露），不给名字也不给「打开资料」；
 * 4. 三种读法之间必须能互相回到「全项目」。
 */
function projection(over: Partial<StoryGraphProjection> = {}): StoryGraphProjection {
  return {
    project_id: 'alpha',
    nodes: [
      { id: 'ent_1', type: 'entity', kind: 'character', label: '示例人物', status: 'active', level: 0 },
      { id: 'ent_2', type: 'entity', kind: 'place', label: '城北驿站', status: 'active', level: 1 },
      { id: 'chap_1', type: 'chapter', label: '第二章 决裂之后', status: 'draft', level: 1 },
      { id: 'thread_1', type: 'thread', label: '那封没有署名的信', status: 'open', level: 1 },
    ],
    edges: [
      {
        id: 'rel_1', source: 'ent_1', target: 'ent_2', source_type: 'entity', target_type: 'entity',
        family: 'relationship', type: 'belongs', label: '所属', status: 'active', level: 1,
      },
      {
        id: 'thread:thread_1:ent_1', source: 'thread_1', target: 'ent_1', source_type: 'thread', target_type: 'entity',
        family: 'thread', type: 'thread_entity', label: '推进中', status: 'active', level: 1,
      },
    ],
    scope: {
      purpose: 'author_view', viewer_entity_id: null, at_position_id: null,
      reader_position_id: null, filtered: false, limited: false,
    },
    page: null,
    withheld: [],
    ...over,
  };
}

const okFull = { kind: 'ok' as const, graph: projection() };
const originalResizeObserver = globalThis.ResizeObserver;
const originalDomMatrix = window.DOMMatrixReadOnly;
const originalOffsetWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth');
const originalOffsetHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
const originalGetBBox = Object.getOwnPropertyDescriptor(SVGElement.prototype, 'getBBox');

beforeEach(() => {
  class GraphResizeObserver {
    constructor(private readonly callback: ResizeObserverCallback) {}

    observe(target: Element) {
      const isNode = target.classList.contains('react-flow__node');
      const width = isNode ? 180 : 640;
      const height = isNode ? 28 : 480;
      const contentRect = { x: 0, y: 0, top: 0, right: width, bottom: height, left: 0, width, height, toJSON: () => ({}) };
      this.callback([{ target, contentRect } as ResizeObserverEntry], this as unknown as ResizeObserver);
    }

    unobserve() {}
    disconnect() {}
  }
  globalThis.ResizeObserver = GraphResizeObserver as unknown as typeof ResizeObserver;
  window.DOMMatrixReadOnly = class {
    m22 = 1;
    constructor(_transform?: string) {}
  } as unknown as typeof DOMMatrixReadOnly;
  Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
    configurable: true,
    get() { return this.classList.contains('react-flow__node') ? 180 : 640; },
  });
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
    configurable: true,
    get() { return this.classList.contains('react-flow__node') ? 28 : 480; },
  });
  Object.defineProperty(SVGElement.prototype, 'getBBox', {
    configurable: true,
    value: () => ({ x: 0, y: 0, width: 36, height: 16 }),
  });
  vi.clearAllMocks();
  vi.mocked(fetchStoryGraph).mockResolvedValue(okFull);
  vi.mocked(fetchRelationTypes).mockResolvedValue({ kind: 'ok', types: [{ id: 'friend', label: '朋友', direction: 'symmetric' }] });
  vi.mocked(createRelationship).mockResolvedValue({
    kind: 'ok',
    row: {} as never,
    sync: null,
  });
});

afterEach(() => {
  globalThis.ResizeObserver = originalResizeObserver;
  window.DOMMatrixReadOnly = originalDomMatrix;
  if (originalOffsetWidth) Object.defineProperty(HTMLElement.prototype, 'offsetWidth', originalOffsetWidth);
  else delete (HTMLElement.prototype as { offsetWidth?: number }).offsetWidth;
  if (originalOffsetHeight) Object.defineProperty(HTMLElement.prototype, 'offsetHeight', originalOffsetHeight);
  else delete (HTMLElement.prototype as { offsetHeight?: number }).offsetHeight;
  if (originalGetBBox) Object.defineProperty(SVGElement.prototype, 'getBBox', originalGetBBox);
  else delete (SVGElement.prototype as { getBBox?: () => DOMRect }).getBBox;
});

function renderWorkspace(onOpenEntity = vi.fn()) {
  render(<StoryGraphWorkspace projectId="alpha" projectName="决裂之后的小说" onOpenEntity={onOpenEntity} />);
  return onOpenEntity;
}

describe('StoryGraphWorkspace', () => {
  it('exposes graph range as an accessible single-selection group', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });

    const range = screen.getByRole('radiogroup', { name: '图谱范围' });
    fireEvent.click(within(range).getByRole('radio', { name: '按视角人物' }));

    expect(screen.getByRole('button', { name: /选一个人物/ })).toBeTruthy();
    expect(fetchStoryGraph).toHaveBeenCalledWith('alpha', { mode: 'full' });
  });

  it('reads the whole project unbounded and shows counts, chips and the focus-only limit', async () => {
    renderWorkspace();

    await waitFor(() => expect(fetchStoryGraph).toHaveBeenCalledWith('alpha', { mode: 'full' }));
    await screen.findByText(/4 个节点 · 2 条关系 · 全项目/);
    expect(screen.getByText('决裂之后的小说 · 4 个节点 · 2 条关系 · 全项目')).toBeTruthy();
    // 数字来自响应；作者文案只陈述当前视图的显示上限，不给全量图假装一个伪造的总数。
    expect(screen.getByRole('button', { name: /资料 2/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /章节 1/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /故事线 1/ })).toBeTruthy();
    expect(screen.getByText('当前视图最多显示 100 个节点、200 条边。')).toBeTruthy();
    expect(screen.queryByRole('complementary', { name: '选中节点' })).toBeNull();
    expect(screen.getByRole('button', { name: '示例人物' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '城北驿站' })).toBeTruthy();
  });

  it('hides the node sidebar when the graph has no nodes', async () => {
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({ nodes: [], edges: [] }),
    });
    renderWorkspace();

    await screen.findByText(/0 个节点 · 0 条关系 · 全项目/);
    expect(screen.getByTestId('graph-canvas')).toBeTruthy();
    expect(screen.queryByRole('complementary', { name: '选中节点' })).toBeNull();
    expect(screen.queryByText('点一个节点看它连着什么。')).toBeNull();
  });

  it('builds the node sidebar from this response only and can refocus and return', async () => {
    const onOpenEntity = renderWorkspace();

    await screen.findByRole('button', { name: '城北驿站' });
    fireEvent.click(screen.getByRole('button', { name: '城北驿站' }));

    const sidebar = screen.getByRole('complementary', { name: '选中节点' });
    expect(within(sidebar).getByText('中心度').parentElement?.textContent).toBe('中心度1');
    // 反向链接不是新接口：全量图一次就把 edges 给了，这里只是按方向筛一遍。
    expect(within(sidebar).getByRole('heading', { name: '谁指向它' })).toBeTruthy();
    expect(within(sidebar).getByText('示例人物')).toBeTruthy();

    fireEvent.click(within(sidebar).getByRole('button', { name: '打开资料' }));
    expect(onOpenEntity).toHaveBeenCalledWith('ent_2');

    fireEvent.click(within(sidebar).getByRole('button', { name: '以它为焦点看邻域' }));
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', {
      mode: 'focus', focusType: 'entity', focusId: 'ent_2', depth: 1,
    }));

    fireEvent.click(screen.getByRole('button', { name: '切回全项目' }));
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', { mode: 'full' }));
  });

  it('reads the POV graph by viewer only, keeps withheld records visible as unnamed, and never offers to open them', async () => {
    const limited = projection({
      nodes: [projection().nodes[0], projection().nodes[1]],
      // 一条指向未披露者的边：节点在、边在，但那一头没有名字 ⇒ 画虚线（Figma 215）。
      edges: [{
        id: 'rel_to_unnamed', source: 'ent_1', target: 'ent_9', source_type: 'entity', target_type: 'entity',
        family: 'relationship', type: 'knows', label: '认识', status: 'active', level: 1,
      }],
      scope: {
        purpose: 'pov_generation', viewer_entity_id: 'ent_1', at_position_id: null,
        reader_position_id: null, filtered: true, limited: true,
      },
      withheld: [{ record_type: 'entity', record_id: 'ent_9', reason: 'not_disclosed_in_scope', graph_kind: 'node' }],
    });
    vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: limited });
    renderWorkspace();

    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(within(screen.getByRole('radiogroup', { name: '图谱范围' })).getByRole('radio', { name: '按视角人物' }));
    fireEvent.click(screen.getByRole('button', { name: /选一个人物/ }));
    fireEvent.click(await screen.findByRole('option', { name: '示例人物' }));

    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', {
      mode: 'pov', viewerEntityId: 'ent_1',
    }));
    await screen.findByText('已按所选人物视角过滤。部分资料受当前范围限制，隐藏身份不会显示。');
    // 节点在、边在，只是不给名字：藏起来会让作者以为资料不存在。
    const unnamed = screen.getByRole('button', { name: '身份未披露' });
    // 指向未披露者那条边是虚线：它是"这一头有名字、那一头没有"的唯一画面证据。
    expect(document.querySelector('.react-flow__edge path[style*="stroke-dasharray"]')).not.toBeNull();
    fireEvent.click(unnamed);
    const sidebar = screen.getByRole('complementary', { name: '选中节点' });
    expect(within(sidebar).getByText(/能看到的只有形态/)).toBeTruthy();
    expect(within(sidebar).queryByRole('button', { name: '打开资料' })).toBeNull();
  });

  it('says a truncated focus read is bounded, using the page fields the server sent, and offers a way out', async () => {
    // 上限只在焦点图这一种读法上存在，所以这句话也只能在焦点态出现；
    // 三个数（画了什么 / 上限多少 / 还能不能续）全部照抄响应，不自己算一遍。
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({
        page: { depth: 1, node_limit: 3, edge_limit: 4, truncated: true, can_continue: true, continuation: 'cursor-1' },
      }),
    });
    renderWorkspace();

    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(screen.getByRole('button', { name: '示例人物' }));
    fireEvent.click(screen.getByRole('button', { name: '以它为焦点看邻域' }));

    const notice = await screen.findByTestId('graph-truncated');
    expect(notice.textContent).toContain('3 个节点');
    expect(notice.textContent).toContain('4 条边');
    expect(notice.textContent).toContain('还有没画出来的部分');

    // 出口之一：照当前焦点重读一遍（别人刚落地的资料不必切回全项目才能看见）。
    const before = vi.mocked(fetchStoryGraph).mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: '重读这一屏' }));
    await waitFor(() => expect(vi.mocked(fetchStoryGraph).mock.calls.length).toBe(before + 1));
    expect(vi.mocked(fetchStoryGraph).mock.calls.at(-1)?.[1]).toMatchObject({ mode: 'focus', depth: 1 });

    fireEvent.click(screen.getByRole('button', { name: '切回全项目' }));
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenLastCalledWith('alpha', { mode: 'full' }));
  });

  it('does not claim a bounded read when the focus page is not truncated', async () => {
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({
        page: { depth: 1, node_limit: 100, edge_limit: 200, truncated: false, can_continue: false, continuation: null },
      }),
    });
    renderWorkspace();

    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(screen.getByRole('button', { name: '示例人物' }));
    fireEvent.click(screen.getByRole('button', { name: '以它为焦点看邻域' }));

    await screen.findByText('当前视图最多显示 100 个节点、200 条边。');
    expect(screen.queryByTestId('graph-truncated')).toBeNull();
  });

  it('filters nodes by the search box without refetching', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });

    fireEvent.change(screen.getByLabelText('搜索节点'), { target: { value: '驿站' } });

    expect(screen.getByRole('button', { name: '城北驿站' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '示例人物' })).toBeNull();
    expect(fetchStoryGraph).toHaveBeenCalledTimes(1);
  });

  it('provides canvas zoom controls and enables handle connections in the full project view', async () => {
    renderWorkspace();

    await screen.findByRole('button', { name: '示例人物' });
    await waitFor(() => expect(fetchRelationTypes).toHaveBeenCalledWith('alpha'));
    expect(screen.getByRole('button', { name: '放大图谱' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '缩小图谱' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '适配画布' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '连接资料' }));
    expect(screen.getByRole('button', { name: /画布关系类型/ })).toBeTruthy();
    expect(screen.getByText('拖动连接点，或依次点选起点和目标资料。')).toBeTruthy();
    expect(document.querySelectorAll('[data-testid="graph-connectable-handle"]')).toHaveLength(4);
  });

  it('creates a saved relationship by selecting two visible entity nodes in connection mode', async () => {
    renderWorkspace();

    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(screen.getByRole('button', { name: '连接资料' }));
    fireEvent.click(screen.getByRole('button', { name: '示例人物' }));
    await screen.findByText('已选起点：示例人物。再选一份资料作为目标。');
    fireEvent.click(screen.getByRole('button', { name: '城北驿站' }));

    await waitFor(() => expect(createRelationship).toHaveBeenCalledWith('alpha', {
      source_entity_id: 'ent_1',
      target_entity_id: 'ent_2',
      relation_type: 'friend',
    }));
    await screen.findByText('关系已保存，正在更新图谱。');
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenCalledTimes(2));
  });

  it('does not offer relationship editing while reading a filtered POV graph', async () => {
    const limited = projection({
      nodes: [projection().nodes[0], projection().nodes[1]],
      scope: {
        purpose: 'pov_generation', viewer_entity_id: 'ent_1', at_position_id: null,
        reader_position_id: null, filtered: true, limited: true,
      },
    });
    vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: limited });
    renderWorkspace();

    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(within(screen.getByRole('radiogroup', { name: '图谱范围' })).getByRole('radio', { name: '按视角人物' }));
    fireEvent.click(screen.getByRole('button', { name: /选一个人物/ }));
    fireEvent.click(await screen.findByRole('option', { name: '示例人物' }));
    await screen.findByText('已按所选人物视角过滤。部分资料受当前范围限制，隐藏身份不会显示。');

    expect(screen.queryByRole('button', { name: '连接资料' })).toBeNull();
  });
});
