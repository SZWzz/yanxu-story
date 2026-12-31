import type { PlotAuditIssue, PlotNode } from './types';

// Older reviews sometimes quote the storage vocabulary. Translate only in
// the reading view. In particular, an edit preview must match what is saved.
const terms = new Map(Object.entries({
  title: '场景标题', goal: '人物的目的', obstacle: '遇到的困难', action: '人物的动作',
  outcome: '结果', knowledge_delta: '这一场透露的信息', subtext: '言外之意', emotion: '人物的心情',
  time_anchor: '故事发生的时间', location: '地点', actor_ids: '出场人物', intentional_jump: '有意跳过的情节',
  source_beat_id: '大纲里的情节', node_id: '场景', node_ids: '场景顺序', thread_id: '线索', notes: '备注',
  predecessor_handoff: '上章结尾', reader: '读者', blueprint: '蓝图', chapter_end: '章末', beat: '情节',
}));

function translateReferences(text: string, scenes: PlotNode[], chinese: boolean): string {
  return text
    .replace(/\bposition\s*[=：:]?\s*(\d+)\b/gi, '第 $1 场')
    .replace(/(第 \d+ 场)\s*(?:的)?节点\s*(?:（[a-f\d]{8}…?）|[a-f\d]{8}…)?/gi, '$1')
    .replace(/\b(?:locked|modified_by)\s*=\s*(?:true|false|agent|author)\b[、，]?/g, '')
    .replaceAll('节点', '场景')
    .replaceAll('字段', '内容')
    .replace(/`?\b[\w-]+\b`?/g, token => {
      const word = token.replaceAll('`', '');
      const term = terms.get(word);
      if (term && (chinese || word.includes('_') || token.startsWith('`'))) return term;
      const scene = scenes.find(n => n.id === word);
      if (scene && /[\d_-]/.test(word)) {
        if (!scene.title) return '第 ' + (scenes.indexOf(scene) + 1) + ' 场';
        return /^「.*」$/.test(scene.title) ? scene.title : '「' + scene.title + '」';
      }
      if (/^n\d+$|^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(word)) return '这场戏';
      return token;
    })
    .replace(/(?<=[\u4e00-\u9fff」]) +(?=[\u4e00-\u9fff「])/g, '');
}

export function reviewText(text: string, scenes: PlotNode[] = []): string {
  const chinese = /[\u4e00-\u9fff]/.test(text);
  // The author's dialogue and book titles are evidence, even if they contain
  // words that happen to match scene IDs or the names of fields.
  return text.split(/(「[^」]*」|“[^”]*”|《[^》]*》|"[^"]*")/g)
    .map((part, i) => i % 2 ? part : translateReferences(part, scenes, chinese)).join('');
}

const priority = { high: 0, medium: 1, low: 2 };

export function reviewNotes(issues: PlotAuditIssue[], scenes: PlotNode[]): PlotAuditIssue[] {
  return scenes.flatMap((scene, index) => {
    const related = issues.filter(i => i.node_id === scene.id)
      .sort((a, b) => priority[a.severity] - priority[b.severity]);
    if (!related.length) return [];
    // An untouched blank scene is already flagged by the canvas. Explain it
    // once, however many reviewers noticed it. Never hide a proposed edit.
    if (related.every(i => !i.patch) && Object.entries(scene).every(([key, value]) =>
      ['id', 'modified_by', 'locked'].includes(key) || !value || (Array.isArray(value) && !value.length))) {
      const before = scenes[index - 1]?.title;
      const after = scenes[index + 1]?.title;
      const where = before && after ? '「' + before + '」和「' + after + '」之间的' : '';
      return [{ ...related[0], message: where + '这一场还没写。',
        suggestion: '想留着这场戏，可以先写一句谁做了什么。若前后两场能直接接上，就删掉这场。' }];
    }
    return related.map(item => ({
      ...item, message: reviewText(item.message, scenes), suggestion: reviewText(item.suggestion, scenes),
    }));
  });
}
