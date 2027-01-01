import { act, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { ReactFlowProvider, useReactFlow, useStoreApi } from '@xyflow/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createRelationship,
  fetchRelationTypes,
  fetchStoryGraph,
  fetchStoryTimeModel,
  fetchStoryTimeline,
  type StoryGraphProjection,
} from '../../services/story';
import { StoryGraphWorkspace } from './StoryGraphWorkspace';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchStoryGraph: vi.fn(),
  fetchStoryTimeline: vi.fn(),
  fetchStoryTimeModel: vi.fn(),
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
  it('读取中不把未知的图谱误报成零个节点', () => {
    vi.mocked(fetchStoryGraph).mockImplementationOnce(() => new Promise(() => {}));
    renderWorkspace();
    expect(screen.getByText('正在读取图谱…')).toBeTruthy();
    expect(screen.queryByText(/0 个节点/)).toBeNull();
    expect(screen.queryByText('从故事资料连接起图谱')).toBeNull();
  });

  it('切换项目时立即清空旧图谱，不用旧项目焦点查询新项目', async () => {
    const props = { projectId: 'alpha', projectName: '旧项目', onOpenEntity: vi.fn() };
    const { rerender } = render(<StoryGraphWorkspace {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: '示例人物' }));
    fireEvent.click(screen.getByRole('button', { name: '以它为焦点看邻域' }));
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenCalledTimes(2));
    vi.mocked(fetchStoryGraph).mockResolvedValueOnce({
      kind: 'ok', graph: projection({ project_id: 'beta', nodes: [], edges: [] }),
    });
    rerender(<StoryGraphWorkspace {...props} projectId="beta" projectName="新项目" />);
    expect(screen.queryByRole('button', { name: '示例人物' })).toBeNull();
    expect(fetchStoryGraph).toHaveBeenLastCalledWith('beta', { mode: 'full' });
    await screen.findByText(/0 个节点 · 0 条关系 · 全项目/);
  });

  it('切回全项目后，迟到的焦点请求不能覆盖当前图谱', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: '示例人物' }));
    let finish!: () => void;
    vi.mocked(fetchStoryGraph).mockImplementationOnce(() => new Promise((resolve) => {
      finish = () => resolve({ kind: 'ok', graph: projection({ nodes: [], edges: [] }) });
    }));
    fireEvent.click(screen.getByRole('button', { name: '以它为焦点看邻域' }));
    fireEvent.click(await screen.findByRole('button', { name: '切回全项目' }));
    await waitFor(() => expect(fetchStoryGraph).toHaveBeenCalledTimes(3));
    await act(async () => finish());
    expect(screen.queryByRole('button', { name: '示例人物' })).toBeTruthy();
  });

  it('选中节点默认突出直接关联，可恢复全图且不改变服务端读取范围', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: '示例人物' }));
    const unrelated = screen.getByRole('button', { name: '第二章 决裂之后' }).closest('.react-flow__node')!;
    const related = screen.getAllByRole('button', { name: '城北驿站' })
      .find(button => button.closest('.react-flow__node'))!.closest('.react-flow__node')!;
    await waitFor(() => expect(unrelated.classList.contains('graph-node-muted')).toBe(true));
    expect(related.classList.contains('graph-node-muted')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: /筛选/ }));
    const emphasis = screen.getByRole('button', { name: '突出直接关联' });
    expect(emphasis.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(emphasis);
    await waitFor(() => expect(unrelated.classList.contains('graph-node-muted')).toBe(false));
    expect(fetchStoryGraph).toHaveBeenCalledExactlyOnceWith('alpha', { mode: 'full' });
  });
  it('locates a search result with its relationship context restored', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.change(screen.getByRole('searchbox', { name: '搜索节点' }), { target: { value: '示例' } });
    const results = await screen.findByRole('region', { name: '节点搜索结果' });
    fireEvent.click(within(results).getByRole('button', { name: '定位示例人物' }));
    expect(screen.getByRole('searchbox', { name: '搜索节点' })).toHaveProperty('value', '');
    const details = screen.getByRole('complementary', { name: '选中节点' });
    expect(within(details).getByRole('heading', { name: '示例人物' })).toBeTruthy();
    expect(within(details).getByRole('button', { name: '城北驿站' })).toBeTruthy();
    expect(createRelationship).not.toHaveBeenCalled();
  });

  it('keeps a queued node lookup when the workspace renders before the next frame', async () => {
    const { result } = renderHook(() => ({ flow: useReactFlow(), store: useStoreApi() }), {
      wrapper: ({ children }) => (
        <ReactFlowProvider>
          <StoryGraphWorkspace projectId="alpha" projectName="示例" onOpenEntity={vi.fn()} />
          {children}
        </ReactFlowProvider>
      ),
    });
    await screen.findByRole('button', { name: '示例人物' });
    const { flow, store } = result.current;
    const target = { nodes: [{ id: 'alpha::entity:ent_1' }], minZoom: 1, maxZoom: 1.25 };
    act(() => { void flow.fitView(target); });
    expect(store.getState().fitViewQueued).toBe(true);
    // React Flow applies the queued fit on the next frame. Render once before then.
    fireEvent.click(screen.getByRole('button', { name: /筛选/ }));
    expect(store.getState().fitViewOptions).toMatchObject(target);
  });

  it('starts dense graphs with labels on selection and lets the author show all labels', async () => {
    const base = projection();
    vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: projection({ edges: Array.from({ length: 31 }, (_, index) => ({ ...base.edges[0], id: `edge_${index}` })) }) });
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: /筛选/ }));
    const toggle = await screen.findByRole('button', { name: '显示全部关系名称' });
    expect(toggle.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-pressed')).toBe('true');
    expect(createRelationship).not.toHaveBeenCalled();
  });

  it('retries a failed graph read without leaving the workspace', async () => {
    vi.mocked(fetchStoryGraph).mockResolvedValueOnce({ kind: 'failed', detail: '离线' });
    renderWorkspace();
    await screen.findByRole('alert');
    fireEvent.click(screen.getByRole('button', { name: '重新读取图谱' }));
    await screen.findByRole('button', { name: '示例人物' });
    expect(fetchStoryGraph).toHaveBeenCalledTimes(2);
  });

  it('clears unmatched graph filters and restores the current graph', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.change(screen.getByRole('searchbox', { name: '搜索节点' }), { target: { value: '没有这个名字' } });
    fireEvent.click(await screen.findByRole('button', { name: '清除图谱筛选' }));
    expect(screen.getByRole('searchbox', { name: '搜索节点' })).toHaveProperty('value', '');
    await screen.findByRole('button', { name: '示例人物' });
  });

  it('offers a material entry for an empty graph without creating anything', async () => {
    vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: projection({ nodes: [], edges: [] }) });
    const onOpenMaterials = vi.fn();
    render(<StoryGraphWorkspace projectId="alpha" projectName="空故事" onOpenEntity={vi.fn()} onOpenMaterials={onOpenMaterials} />);
    const open = await screen.findByRole('button', { name: '前往故事资料' });
    expect(screen.queryByRole('searchbox', { name: '搜索节点' })).toBeNull();
    expect(screen.queryByRole('button', { name: '连接资料' })).toBeNull();
    expect(screen.queryByRole('button', { name: '筛选' })).toBeNull();
    expect(screen.queryByRole('button', { name: '重置布局' })).toBeNull();
    expect(screen.getByRole('radiogroup', { name: '图谱范围' })).toBeTruthy();
    fireEvent.click(open);
    expect(onOpenMaterials).toHaveBeenCalledOnce();
    expect(createRelationship).not.toHaveBeenCalled();
  });

  it('closes the selected detail and returns focus to its canvas node', async () => {
    renderWorkspace();
    const node = await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(node);
    const detail = screen.getByRole('complementary', { name: '选中节点' });
    fireEvent.click(within(detail).getByRole('button', { name: '关闭节点详情' }));
    expect(screen.queryByRole('complementary', { name: '选中节点' })).toBeNull();
    expect(document.activeElement).toBe(node);
  });

  it('exposes graph range as an accessible single-selection group', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });

    const range = screen.getByRole('radiogroup', { name: '图谱范围' });
    fireEvent.click(within(range).getByRole('radio', { name: '按视角人物' }));

    expect(screen.getByRole('button', { name: /选一个人物/ })).toBeTruthy();
    expect(fetchStoryGraph).toHaveBeenCalledWith('alpha', { mode: 'full' });
  });

  it('reads the whole project unbounded and shows counts and chips', async () => {
    renderWorkspace();

    await waitFor(() => expect(fetchStoryGraph).toHaveBeenCalledWith('alpha', { mode: 'full' }));
    await screen.findByText(/4 个节点 · 2 条关系 · 全项目/);
    expect(screen.getByText('决裂之后的小说 · 4 个节点 · 2 条关系 · 全项目')).toBeTruthy();
    // 数字来自响应；作者文案只陈述当前视图的显示上限，不给全量图假装一个伪造的总数。
    fireEvent.click(screen.getByRole('button', { name: /筛选/ }));
    expect(screen.getByRole('button', { name: /资料 2/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /章节 1/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /故事线 1/ })).toBeTruthy();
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
    expect(within(sidebar).getByText('关联总数').parentElement?.textContent).toBe('关联总数1');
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

    await waitFor(() => expect(screen.getByTestId('graph-summary').textContent).toContain('邻域'));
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

/**
 * 2026-11-23 审计 P1-1：图谱面漏出原始英文 ID。
 *
 * 图谱面自己维护了一份 `KIND_LABEL` / `STATUS_LABEL`，与 `storyLabels.ts` 的规范表漂移：
 * `world_rule`、`faction`、`planned`、`completed` 都直接显示成英文。
 * 同一份数据在故事资料面显示「世界规则」，在图谱面显示 `world_rule` —— 两个面互相矛盾。
 */
describe('图谱面不露原始枚举 ID', () => {
  const mixed = projection({
    nodes: [
      { id: 'ent_1', type: 'entity', kind: 'world_rule', label: '雾夜禁航', status: 'active', level: 0 },
      { id: 'ent_2', type: 'entity', kind: 'faction', label: '漕帮', status: 'active', level: 1 },
      { id: 'ent_3', type: 'entity', kind: 'fact', label: '船灯是青铜的', status: 'superseded', level: 1 },
      { id: 'chap_1', type: 'chapter', label: '第七章 一纸出门', status: 'planned', level: 1 },
      { id: 'chap_2', type: 'chapter', label: '第一章 入铺五年', status: 'completed', level: 1 },
      { id: 'thread_1', type: 'thread', label: '那封没有署名的信', status: 'dormant', level: 1 },
    ],
    edges: [],
  });

  async function openList() {
    vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: mixed });
    renderWorkspace();
    await screen.findByRole('button', { name: '雾夜禁航' });
    fireEvent.click(screen.getByRole('radio', { name: '清单' }));
    return screen.getByTestId('graph-list');
  }

  it('清单「类型」列显示中文，不显示 world_rule / faction / fact', async () => {
    const list = await openList();
    const types = [...list.querySelectorAll('[data-testid="graph-list-node"]')]
      .map((row) => row.querySelectorAll('td')[1]?.textContent?.trim());
    expect(types).toEqual(['世界规则', '势力', '事实', '章节', '章节', '故事线']);
    for (const raw of ['world_rule', 'faction', 'fact', 'thread']) {
      expect(list.textContent).not.toContain(raw);
    }
  });

  it('清单「状态」列显示中文，不显示 planned / completed / dormant / superseded', async () => {
    const list = await openList();
    const statuses = [...list.querySelectorAll('[data-testid="graph-list-node"]')]
      .map((row) => row.querySelectorAll('td')[2]?.textContent?.trim());
    expect(statuses).toEqual(['已确认', '已确认', '已被取代', '待写作', '已完成', '暂搁']);
    for (const raw of ['planned', 'completed', 'dormant', 'superseded']) {
      expect(list.textContent).not.toContain(raw);
    }
  });

  it('节点 tooltip 与节点详情都不含原始 ID', async () => {
    vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: mixed });
    renderWorkspace();
    const node = await screen.findByRole('button', { name: '雾夜禁航' });
    expect(node.getAttribute('title')).toBe('雾夜禁航 · 世界规则 · 已确认');
    fireEvent.click(node);
    const detail = screen.getByRole('complementary', { name: '选中节点' });
    expect(detail.textContent).toContain('世界规则');
    expect(detail.textContent).not.toContain('world_rule');
  });
});

/**
 * 2026-11-23 审计 P2-1 / P2-2：图谱清单没有排序，也没有类型筛选。
 *
 * 64 行按后端顺序排，想找「关系最多的」只能自己扫；画布有「只看 资料/章节/故事线」，
 * 切到清单就丢了筛选能力 —— 两个视图应该是同一份投影的两种读法，不是两套能力。
 */
describe('图谱清单的排序与筛选', () => {
  const sortable = projection({
    nodes: [
      { id: 'ent_1', type: 'entity', kind: 'character', label: '示例人物', status: 'active', level: 0 },
      { id: 'ent_2', type: 'entity', kind: 'place', label: '城北驿站', status: 'active', level: 1 },
      { id: 'ent_3', type: 'entity', kind: 'character', label: '阿九', status: 'active', level: 1 },
      { id: 'chap_1', type: 'chapter', label: '第二章 决裂之后', status: 'planned', level: 1 },
    ],
    edges: [
      { id: 'e1', source: 'ent_1', target: 'ent_2', source_type: 'entity', target_type: 'entity', family: 'relationship', type: 'belongs', label: '所属', status: 'active', level: 1 },
      { id: 'e2', source: 'ent_1', target: 'ent_3', source_type: 'entity', target_type: 'entity', family: 'relationship', type: 'friend', label: '朋友', status: 'active', level: 1 },
      { id: 'e3', source: 'ent_1', target: 'chap_1', source_type: 'entity', target_type: 'chapter', family: 'thread', type: 'appears_in', label: '出场', status: 'active', level: 1 },
    ],
  });

  async function openList() {
    vi.mocked(fetchStoryGraph).mockResolvedValue({ kind: 'ok', graph: sortable });
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(screen.getByRole('radio', { name: '清单' }));
    return screen.getByTestId('graph-list');
  }

  const names = (list: HTMLElement) =>
    [...list.querySelectorAll('[data-testid="graph-list-node"]')]
      .map((row) => row.querySelector('td button')?.textContent?.trim());

  it('点「关系」表头按度数排序，再点一次反向', async () => {
    const list = await openList();
    // 默认保持后端顺序，不替作者决定。
    expect(names(list)).toEqual(['示例人物', '城北驿站', '阿九', '第二章 决裂之后']);

    const degreeHeader = within(list).getByRole('button', { name: /关系/ });
    fireEvent.click(degreeHeader);
    // 示例人物 3 条，其余各 1 条；降序时示例人物在最前。
    expect(names(list)[0]).toBe('示例人物');
    expect(degreeHeader.closest('th')?.getAttribute('aria-sort')).toBe('descending');

    fireEvent.click(degreeHeader);
    expect(names(list)[0]).not.toBe('示例人物');
    expect(degreeHeader.closest('th')?.getAttribute('aria-sort')).toBe('ascending');
  });

  it('点「名称」表头按中文排序', async () => {
    const list = await openList();
    fireEvent.click(within(list).getByRole('button', { name: /名称/ }));
    const sorted = names(list);
    expect(sorted).toEqual([...sorted].sort((a, b) => a!.localeCompare(b!, 'zh-CN')));
  });

  it('清单视图下能按类型筛选，与画布共用同一个状态', async () => {
    const list = await openList();
    // 清单里也要有那组「只看」筛选（HeroUI 的 ToggleButtonGroup 是 toolbar + button）。
    fireEvent.click(screen.getByRole('button', { name: /筛选/ }));
    const filter = screen.getByRole('toolbar', { name: '图谱节点类型筛选' });
    // 筛选语义是「点亮的类型可见」：关掉「资料」就只剩章节。
    fireEvent.click(within(filter).getByRole('button', { name: /资料/ }));
    await waitFor(() => expect(names(list)).toEqual(['第二章 决裂之后']));

    // 切回画布，筛选仍然生效（同一份状态，不是两套）。
    fireEvent.click(screen.getByRole('radio', { name: '画布' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: '示例人物' })).toBeNull());
    // 画布节点按钮的可访问名是标题（`title` 属性带类型与状态）。
    await waitFor(() => {
      const canvasNodes = [...document.querySelectorAll('.react-flow__node button')]
        .map((node) => node.textContent?.trim());
      expect(canvasNodes).toEqual(['第二章 决裂之后']);
    });
  });
});

/**
 * 2026-11-24 创作者缺失功能 4：时间线读法。
 *
 * `story_positions` 与 `story_events` 的数据早就在，但此前没有视图 ——
 * 多线叙事靠它查矛盾。
 */
describe('图谱 · 时间线读法', () => {
  it('切到时间线时按故事时点排出位置与事件', async () => {
    vi.mocked(fetchStoryTimeline).mockResolvedValue({
      kind: 'ok',
      timeline: {
        positions: [
          {
            id: 'pos_1', label: '第一幕', ordinal: 10, calendar_label: '第三年·春', chapter_id: null,
            events: [], occurred: [{ id: 'ev_1', title: '开场' }], planned: [],
          },
          {
            id: 'pos_2', label: '第二幕', ordinal: 20, calendar_label: '', chapter_id: null,
            events: [], occurred: [], planned: [{ id: 'ev_2', title: '伏笔' }],
          },
        ],
        unplaced_events: [],
        total_positions: 2,
        total_events: 2,
      },
    });
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(screen.getByRole('radio', { name: '时间线' }));

    const timeline = await screen.findByTestId('graph-timeline');
    expect(within(timeline).getByText('第一幕')).toBeTruthy();
    expect(within(timeline).getByText('第三年·春')).toBeTruthy();
    expect(within(timeline).getByText('开场')).toBeTruthy();
    expect(within(timeline).getByText('伏笔')).toBeTruthy();
  });

  it('没有时点时给可行动的空态，不是空白', async () => {
    vi.mocked(fetchStoryTimeline).mockResolvedValue({
      kind: 'ok',
      timeline: { positions: [], unplaced_events: [], total_positions: 0, total_events: 0 },
    });
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(screen.getByRole('radio', { name: '时间线' }));

    expect(await screen.findByText('还没有故事时点')).toBeTruthy();
  });

  it('还没归位的事件单独列出来，不静默丢掉', async () => {
    vi.mocked(fetchStoryTimeline).mockResolvedValue({
      kind: 'ok',
      timeline: {
        positions: [{
          id: 'pos_1', label: '第一幕', ordinal: 10, calendar_label: '', chapter_id: null,
          events: [], occurred: [], planned: [],
        }],
        unplaced_events: [{ id: 'ev_x', title: '还没归位的事' }],
        total_positions: 1,
        total_events: 1,
      },
    });
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });
    fireEvent.click(screen.getByRole('radio', { name: '时间线' }));

    expect(await screen.findByText(/还没归位的事件/)).toBeTruthy();
    expect(screen.getByText('还没归位的事')).toBeTruthy();
  });
});

describe('图谱视觉词汇', () => {
  it('故事线边在画布与清单上都显示「故事线」，不显示英文 thread', async () => {
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({
        edges: [
          {
            id: 'thread:thread_1:ent_1', source: 'thread_1', target: 'ent_1',
            source_type: 'thread', target_type: 'entity',
            family: 'thread', type: 'thread', label: '', status: 'open', level: 1,
          },
        ],
      }),
    });
    renderWorkspace();
    fireEvent.click(await screen.findByRole('radio', { name: '清单' }));
    const relations = await screen.findByRole('region', { name: '关系清单' });
    expect(relations.textContent).toContain('故事线');
    expect(relations.textContent).not.toContain('thread');
  });

  it('图例默认收起，展开后说明三类连接与虚线', async () => {
    renderWorkspace();
    const legend = await screen.findByTestId('graph-legend');
    expect(within(legend).queryByText('身份未披露')).toBeNull();
    fireEvent.click(within(legend).getByRole('button', { name: '展开图例' }));
    expect(legend.textContent).toContain('关系');
    expect(legend.textContent).toContain('事实');
    expect(legend.textContent).toContain('故事线');
    expect(legend.textContent).toContain('身份未披露');
  });

  it('图例可以收起，把高度还给画布', async () => {
    renderWorkspace();
    const legend = await screen.findByTestId('graph-legend');
    fireEvent.click(within(legend).getByRole('button', { name: '展开图例' }));
    expect(within(legend).getByText('身份未披露')).toBeTruthy();
    fireEvent.click(within(legend).getByRole('button', { name: '收起图例' }));

    expect(within(legend).queryByText('身份未披露')).toBeNull();
    expect(within(legend).getByRole('button', { name: '展开图例' }).getAttribute('aria-expanded')).toBe('false');
  });
});

describe('图谱的缺口与上限', () => {
  it('有节点但没有一条边时说出来，而不是让作者以为图画坏了', async () => {
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({
        nodes: [
          { id: 'ent_1', type: 'entity', kind: 'character', label: '示例人物', status: 'active', level: 0 },
          { id: 'ent_2', type: 'entity', kind: 'place', label: '城北驿站', status: 'active', level: 0 },
        ],
        edges: [],
      }),
    });
    renderWorkspace();
    const hint = await screen.findByTestId('graph-no-edges');
    expect(hint.textContent).toContain('还没有关系');
  });

  it('选了「按视角人物」但没选人时给出提示，不假装这就是全图', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('radio', { name: '按视角人物' }));
    const hint = await screen.findByTestId('graph-pov-hint');
    expect(hint.textContent).toContain('视角人物');
  });

  it('焦点节点在画布上标出来', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: '示例人物' }));
    fireEvent.click(await screen.findByRole('button', { name: '以它为焦点看邻域' }));
    await waitFor(() => {
      expect(document.querySelector('[data-focus="true"]')).toBeTruthy();
    });
  });

  it('资料类别可以单独筛，不必把八种资料当一个桶', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: /筛选/ }));
    const group = await screen.findByRole('toolbar', { name: '资料类别' });
    fireEvent.click(within(group).getByRole('button', { name: /地点/ }));
    await waitFor(() => expect(screen.queryByRole('button', { name: '城北驿站' })).toBeNull());
    expect(screen.getByRole('button', { name: '示例人物' })).toBeTruthy();
  });

  it('筛选默认收起，展开后能看到只看、类别与关系名称', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });
    expect(screen.queryByRole('toolbar', { name: '图谱节点类型筛选' })).toBeNull();
    const toggle = screen.getByRole('button', { name: /筛选/ });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByRole('toolbar', { name: '图谱节点类型筛选' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '显示全部关系名称' })).toBeTruthy();
  });

  it('shows a filter indicator when relation names are not all shown', async () => {
    const base = projection();
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({ edges: Array.from({ length: 31 }, (_, index) => ({ ...base.edges[0], id: `edge_${index}` })) }),
    });
    renderWorkspace();
    const toggle = await screen.findByRole('button', { name: /筛选/ });
    expect(toggle.querySelector('[data-testid="graph-filter-indicator"]')?.textContent).toBe('1');
    expect(toggle.getAttribute('aria-description')).toContain('关系名称不是全部');
  });

  it('节点太多时只画关联最多的那一批，并说明截掉了多少', async () => {
    const nodes = Array.from({ length: 130 }, (_, index) => ({
      id: `ent_${index}`,
      type: 'entity' as const,
      kind: 'character',
      label: `人物${index}`,
      status: 'active',
      level: 0,
    }));
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({
        nodes,
        edges: [{
          id: 'rel_0', source: 'ent_0', target: 'ent_1', source_type: 'entity', target_type: 'entity',
          family: 'relationship', type: 'friend', label: '朋友', status: 'active', level: 1,
        }],
      }),
    });
    renderWorkspace();
    const cap = await screen.findByTestId('graph-node-cap');
    expect(cap.textContent).toContain('120');
    expect(cap.textContent).toContain('10');
  });
});

describe('图谱搜索', () => {
  beforeEach(() => {
    vi.mocked(fetchStoryGraph).mockResolvedValue({
      kind: 'ok',
      graph: projection({
        nodes: [
          {
            id: 'ent_1', type: 'entity', kind: 'character', label: '示例人物', status: 'active', level: 0,
            aliases: ['示例人物别名'], summary: '守灯人，右手有旧伤。',
          },
          { id: 'ent_2', type: 'entity', kind: 'place', label: '城北驿站', status: 'active', level: 0 },
        ],
      }),
    });
  });

  it('按别名搜到资料，并说明是别名命中', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });

    fireEvent.change(screen.getByLabelText('搜索节点'), { target: { value: '示例人物别名' } });

    const results = await screen.findByRole('region', { name: '节点搜索结果' });
    expect(within(results).getByRole('button', { name: '定位示例人物' })).toBeTruthy();
    expect(within(results).getByTestId('graph-search-why').textContent).toContain('别名：示例人物别名');
  });

  it('按简介搜到资料', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: '示例人物' });

    fireEvent.change(screen.getByLabelText('搜索节点'), { target: { value: '旧伤' } });

    const results = await screen.findByRole('region', { name: '节点搜索结果' });
    expect(within(results).getByRole('button', { name: '定位示例人物' })).toBeTruthy();
    expect(within(results).getByText(/简介：/)).toBeTruthy();
  });

  it('embeds TimeModelPanel inside timeline mode for managing calendar and story positions', async () => {
    vi.mocked(fetchStoryTimeline).mockResolvedValue({
      kind: 'ok',
      timeline: {
        total_positions: 0,
        total_events: 0,
        positions: [],
        unplaced_events: [],
      },
    });
    vi.mocked(fetchStoryTimeModel).mockResolvedValue({
      kind: 'ok',
      timeModel: {
        settings: {
          project_id: 'alpha',
          calendar_name: '大曜历',
          era_name: '天启后',
          smallest_unit: '时辰',
          conventions: {},
          revision_id: 'rev_tm_1',
          updated_at: null,
        },
        positions: [],
        position_edges: [],
      },
    });

    renderWorkspace();
    await screen.findByTestId('graph-summary');
    fireEvent.click(screen.getByRole('radio', { name: '时间线' }));

    const configButton = await screen.findByRole('button', { name: /时间约定与时点管理/ });
    fireEvent.click(configButton);
    expect(await screen.findByTestId('story-time-model-panel')).toBeTruthy();
  });

  it('allows creating a relationship directly inside list view', async () => {
    vi.mocked(fetchRelationTypes).mockResolvedValue({
      kind: 'ok',
      types: [{ id: 'friend', label: '朋友', active: true } as never],
    });
    vi.mocked(createRelationship).mockResolvedValue({
      kind: 'ok',
      relationship: { id: 'rel_new', source_entity_id: 'ent_1', target_entity_id: 'ent_2', relation_type: 'friend' } as never,
    } as never);

    renderWorkspace();
    await screen.findByTestId('graph-summary');
    fireEvent.click(screen.getByRole('radio', { name: '清单' }));

    const list = await screen.findByTestId('graph-list');
    expect(within(list).getByRole('button', { name: '建立连接' })).toBeTruthy();
  });
});
