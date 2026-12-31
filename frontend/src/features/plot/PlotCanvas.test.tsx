import { render, screen, fireEvent } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { Position, type ReactFlowProps } from '@xyflow/react';
import { readStorageJson, writeStorageJson } from '../../lib/storage';
import { useThemeStore } from '../../state/theme';
import { PlotCanvas } from './PlotCanvas';

const flow = vi.hoisted(() => ({ current: {} as ReactFlowProps }));
vi.mock('@xyflow/react', async importOriginal => ({
  ...await importOriginal<typeof import('@xyflow/react')>(),
  Handle: () => null,
  EdgeLabelRenderer: ({ children }: { children: ReactNode }) => children,
  BaseEdge: () => null,
  ReactFlow: (props: ReactFlowProps) => {
    flow.current = props;
    return <>
      {props.nodes?.map(node => {
        const Card = props.nodeTypes?.[node.type!];
        return Card && <div key={node.id} onClick={event => props.onNodeClick?.(event, node)}>
          <Card {...node} type={node.type!} isConnectable={false} selected={!!node.selected} dragging={false}
            draggable={false} deletable={false} selectable={false} zIndex={1} positionAbsoluteX={0} positionAbsoluteY={0} />
        </div>;
      })}
      {props.edges?.map(edge => {
        const Arrow = props.edgeTypes?.[edge.type!];
        return <div key={edge.id}>
          <button onClick={event => props.onEdgeClick?.(event, edge)}>{edge.id}</button>
          {Arrow && <Arrow id={edge.id} type={edge.type} source={edge.source} target={edge.target} data={edge.data}
            sourceX={0} sourceY={0} targetX={0} targetY={48}
            sourcePosition={Position.Bottom} targetPosition={Position.Top} />}
        </div>;
      })}
      <button type="button" onClick={() => props.onNodesChange?.([
        { type: 'dimensions', id: 'a', dimensions: { width: 224, height: 83 } },
        { type: 'position', id: 'a', position: { x: 85, y: 100 }, dragging: false },
      ])}>模拟拖动</button>
    </>;
  },
}));

function plot(scope: string) {
  return {
    scope, scenes: [{ id: 'a', title: '收信', action: '她拆开信。', outcome: '原来是旧友相邀。' },
      { id: 'b', title: '赴约' }],
    edges: [{ id: 'c', kind: 'cause' as const, route_id: 'r', from: 'a', to: 'b', reason: '旧友邀她去城外赴约' }],
    shared: new Set<string>(), selected: ['a'], locate: null, readOnly: false,
    issueCounts: new Map([['a', 2]]),
    onReview: vi.fn(), select: vi.fn(), inspect: vi.fn(), insert: vi.fn(), connect: vi.fn(),
  };
}

describe('画布坐标与剧情隔离', () => {
  it('长章节首次显示保留可读字号，按选中场次或章首定位，已有视图继续保留', () => {
    const props = plot('chapter');
    const scenes = Array.from({ length: 9 }, (_, i) => ({ id: 's' + i, title: '场景 ' + i }));
    const { rerender } = render(<PlotCanvas {...props} scenes={scenes} edges={[]} selected={['s7']} />);
    expect(flow.current.fitViewOptions?.minZoom).toBeGreaterThanOrEqual(1);
    expect(flow.current.fitViewOptions?.nodes).toEqual([{ id: 's7' }]);
    rerender(<PlotCanvas key="new" {...props} scenes={scenes} edges={[]} selected={[]} />);
    expect(flow.current.fitViewOptions?.nodes?.[0].id).toBe('s0');
    const view = { x: 11, y: -73, zoom: 0.6 };
    writeStorageJson('storyide:plot-layout:v1:chapter:view', view);
    rerender(<PlotCanvas key="cached" {...props} scenes={scenes} edges={[]} selected={[]} />);
    expect(flow.current.fitView).toBe(false);
    expect(flow.current.defaultViewport).toEqual(view);
  });

  it('单击顺序线不改图，只有显式加号可以插入，因果线仍可编辑', () => {
    const props = plot('insert');
    const { rerender } = render(<PlotCanvas {...props} />);
    fireEvent.click(screen.getByText('order:b'));
    expect(props.insert).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '在第 1 场后插入场景' }));
    expect(props.insert).toHaveBeenCalledExactlyOnceWith(1);
    fireEvent.click(screen.getByText('link:c'));
    expect(props.connect).toHaveBeenCalledExactlyOnceWith('a', 'b', props.edges[0]);
    rerender(<PlotCanvas {...props} readOnly />);
    expect(screen.queryByRole('button', { name: /插入场景/ })).toBeNull();
    fireEvent.click(screen.getByText('link:c'));
    expect(props.connect).toHaveBeenCalledTimes(1);
  });

  it('卡片同时显示行动和结果，选中时能读到转折缘由，批注独立操作', () => {
    const props = plot('review');
    render(<PlotCanvas {...props} />);
    expect(screen.getByText('她拆开信。')).toBeTruthy();
    expect(screen.getByText('原来是旧友相邀。')).toBeTruthy();
    const relation = flow.current.edges?.find(e => e.id === 'link:c');
    const { container } = render(<svg><text>{relation?.label}</text></svg>);
    expect(container.textContent).toContain('旧友邀她去城外赴约');
    fireEvent.click(screen.getByRole('button', { name: '第 1 场的 2 条建议' }));
    expect(props.onReview).toHaveBeenCalledExactlyOnceWith('a');
    expect(props.select).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('收信'));
    expect(props.select).toHaveBeenCalledExactlyOnceWith('a', false);
    expect(props.onReview).toHaveBeenCalledTimes(1);
  });

  it('首次测量自动适配，因果线避让顺序插入点，拖动只保存布局', () => {
    const props = plot('a');
    useThemeStore.setState({ resolved: 'dark' });
    render(<PlotCanvas {...props} />);
    expect(flow.current.fitView).toBe(true);
    expect(flow.current.nodes?.[0]?.ariaLabel).toContain('2 条审查建议');
    expect(flow.current.nodes?.[1]?.ariaLabel).not.toContain('审查建议');
    expect(flow.current.edges?.[1].targetHandle).toBe('relation');
    fireEvent.click(screen.getByText('模拟拖动'));
    expect(flow.current.nodes?.[0].measured).toEqual({ width: 224, height: 83 });
    expect(flow.current.colorMode).toBe('dark');
    expect(readStorageJson('storyide:plot-layout:v1:a')).toEqual({ a: { x: 85, y: 100 } });
    expect(props.insert).not.toHaveBeenCalled();
    expect(props.connect).not.toHaveBeenCalled();
    expect(props.scenes[0]).toEqual(plot('a').scenes[0]);
  });
});
