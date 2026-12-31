import { describe, expect, it } from 'vitest';
import { formatAppLink, parseAppLink } from '../domain/appLinks';
import { notePlotEvent, usePlotNavigation } from './plotNavigation';

describe('chapter plot navigation', () => {
  it('opens plot targets independently of blueprints and round trips a node', () => {
    const link = 'yanxu://plot/chapter/c?graph=g&node=n1';
    expect(parseAppLink(link)).toEqual({ kind: 'plot', chapterId: 'c', graphId: 'g', nodeId: 'n1' });
    expect(formatAppLink(parseAppLink(link)!)).toEqual(link);
    expect(parseAppLink(link.replace('plot', 'plan'))).toBeNull();
    expect(parseAppLink(link.replace('graph=g&', ''))).toBeNull();
    expect(parseAppLink('yanxu://blueprint/chapter/c?tab=plot')).toBeNull();
    expect(parseAppLink('yanxu://plot/chapter/c?tab=workflow')).toBeNull();
  });
  it('opens on first persisted batch only and refreshes without stealing focus', () => {
    const event = { sequence: 4, type: 'plot_build_started', payload: { graph_id: 'g', chapter_id: 'c', revision: 1 } };
    notePlotEvent('a', 's', event);
    const initial = usePlotNavigation.getState();
    expect(initial.request).toMatchObject({ projectId: 'a', sessionId: 's', graphId: 'g', chapterId: 'c' });
    initial.consume();
    notePlotEvent('a', 's', event);
    notePlotEvent('a', 's', { ...event, sequence: 5, type: 'plot_batch_saved' });
    expect(usePlotNavigation.getState().request).toBeNull();
    expect(usePlotNavigation.getState().refresh).toBeGreaterThan(initial.refresh);
  });
});
