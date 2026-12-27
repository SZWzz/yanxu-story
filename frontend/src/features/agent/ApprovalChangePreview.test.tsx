import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApprovalChangePreview } from './ApprovalChangePreview';

describe('作者先读修改内容', () => {
  it('把服务端文件写入模式转换为作者可读的动作，保留实际目标', () => {
    render(<ApprovalChangePreview preview={{ summary: '将replace写入 文稿/灯塔.md' }} target="文稿/灯塔.md" />);
    expect(screen.getByRole('region', { name: '变更摘要' }).textContent).toContain('将替换文件：文稿/灯塔.md');
  });
  it('真实write_file形状直接呈现服务端diff，不把hash猜成修改前正文', () => {
    render(<ApprovalChangePreview preview={{ summary: '替换章节末段', target: '章节/1.md', diff: '--- before\n+++ after\n@@ -1 +1 @@\n-他没有回头。\n+他终于回头。', before_hash: 'hash-before', after_hash: 'hash-after' }} target="章节/1.md" />);
    fireEvent.click(screen.getByText('查看正文差异'));
    const diff = screen.getByRole('list', { name: '正文差异预览' });
    expect(diff.textContent).toContain('他没有回头。');
    expect(diff.textContent).toContain('他终于回头。');
    expect(diff.textContent).not.toContain('hash-before');
    expect(screen.queryByText('未提供修改前内容')).toBeNull();
  });
  it('呈现服务端摘要和逐字段前后对比，查看目标只发起导航', () => {
    const open = vi.fn();
    render(<ApprovalChangePreview preview={{ summary: '补齐人物动机', target: '人物/顾宁.md', before: { summary: '寻找失踪的兄长' }, after: { summary: '为兄长洗清嫌疑' }, changed_fields: ['summary'], approval_baseline: { source_fingerprint: 'private-baseline' } }} target="人物/顾宁.md" onOpenTarget={open} />);
    const summary = screen.getByRole('region', { name: '变更摘要' });
    expect(summary.textContent).toContain('补齐人物动机');
    expect(summary.textContent).not.toContain('private-baseline');
    fireEvent.click(screen.getByText('查看修改对比（1 项）'));
    expect(within(summary).getByText('修改前')).toBeTruthy();
    expect(within(summary).getByText('修改后')).toBeTruthy();
    expect(summary.textContent).toContain('寻找失踪的兄长');
    expect(summary.textContent).toContain('为兄长洗清嫌疑');
    fireEvent.click(screen.getByRole('button', { name: '查看当前文稿' }));
    expect(open).toHaveBeenCalledOnce();
  });

  it('长内容明确标注节选，不伪造缺失的修改前版本', () => {
    render(<ApprovalChangePreview preview={{ summary: '替换正文', after: { content: '潮'.repeat(4000) }, changed_fields: ['content'] }} target={null} />);
    fireEvent.click(screen.getByText('查看修改对比（1 项）'));
    const summary = screen.getByRole('region', { name: '变更摘要' });
    expect(summary.textContent).toContain('未提供修改前内容');
    expect(summary.textContent).toContain('此处为节选');
    expect(screen.queryByRole('button', { name: '查看当前文稿' })).toBeNull();
  });

  it('使用中文标签和可读值展示嵌套对象与数组，不直接输出原始 JSON', () => {
    render(
      <ApprovalChangePreview
        preview={{
          summary: '更新章节设定',
          before: { participant_entity_ids: ['沈青'], style_profile: { pov_distance: 'omniscient' } },
          after: { participant_entity_ids: ['沈青', '顾遥'], style_profile: { pov_distance: 'close_third' } },
          changed_fields: ['participant_entity_ids', 'style_profile'],
        }}
        target="蓝图/第八章"
      />,
    );
    fireEvent.click(screen.getByText('查看修改对比（2 项）'));
    const summary = screen.getByRole('region', { name: '变更摘要' });
    const text = summary.textContent ?? '';
    expect(text).toContain('出场人物');
    expect(text).toContain('文风设置');
    expect(text).toContain('沈青、顾遥');
    expect(text).not.toContain('["沈青"');
    expect(text).not.toContain('{"pov_distance"');
  });
});
