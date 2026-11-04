#!/usr/bin/env python3
"""Descriptive corpus statistics; does not infer narrative quality. Python 3.10+."""
import argparse
import sys
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import statistics

PHRASES = ('然而', '就在这时', '话音落下', '话音未落', '紧接着', '下一刻', '与此同时',
           '化作一道', '眼中闪过', '他顿了顿', '目光扫过', '签到', '返还', '模拟器')
PUNCTUATION = set('？?！!，,。.·“”\"；;：:、…——')

def validate_chapters(chapters):
    if not isinstance(chapters, list) or not chapters:
        raise ValueError("输入必须是非空章节数组")
    for i, c in enumerate(chapters, 1):
        if (not isinstance(c, dict) or type(c.get('num')) is not int
                or c['num'] < 0 or not isinstance(c.get('title'), str)
                or not isinstance(c.get('content'), str)):
            raise ValueError(f"第 {i} 条章节需要 num(非负整数)、title(字符串)、content(字符串)")
    return chapters

def write_outputs(src, outputs):
    paths = [Path(p).resolve() for p in outputs]
    if len(set(paths)) != len(paths) or Path(src).resolve() in paths:
        raise ValueError("输入与输出路径必须各不相同")
    for p in paths:
        if p.exists():
            raise ValueError(f"输出已存在，请使用新路径：{p}")
        if not p.parent.is_dir():
            raise ValueError(f"输出目录不存在：{p.parent}")
    created = []
    try:
        for path, content in outputs.items():
            with Path(path).open('x', encoding='utf-8', newline='\n') as f:
                created.append(Path(path))
                f.write(content)
    except BaseException:
        for p in created:
            p.unlink(missing_ok=True)
        raise


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + '\n'


def analyze(chapters):
    validate_chapters(chapters)
    lens = [len(c['content']) for c in chapters]
    text = '\n'.join(c['content'] for c in chapters)
    counts = Counter(ch for ch in text if ch in PUNCTUATION)
    candidates = []
    for idx, c in enumerate(chapters, 1):
        for m in re.finditer(r'[^。！？!?…\n]+[。！？!?…]?', c['content']):
            sentence = m.group().strip()
            if 5 <= len(sentence) <= 40 and sentence.endswith(('！','!')):
                candidates.append({'chapter_index':idx, 'chapter_num':c['num'],
                                   'offset':m.start(), 'text':sentence})
                if len(candidates) == 30: break
        if len(candidates) == 30: break
    return {
        'schema_version':2,
        '统计口径':{'章节字数':'Python Unicode 字符数，包含标点与正文中的空白；不是汉字数或 token 数',
                    '固定词组':'预设词表，逐章字面计数；各词组独立计数，不是中文分词或全量热词排行',
                    '金句候选':'按原文顺序最多 30 个 5–40 字符感叹句，仅供人工检查；不是质量评分',
                    '范围':'只描述输入样本；未计算爽点、钩子密度或读者留存'},
        '章节数':len(chapters),
        '章节字数分布':{'min':min(lens), 'median':statistics.median(lens), 'max':max(lens),
                         '小于1500字占比':round(sum(n<1500 for n in lens)/len(lens), 3)},
        '总正文字符数':sum(lens),
        '空章索引':[i for i,c in enumerate(chapters,1) if not c['content'].strip()],
        '标点统计':dict(sorted(counts.items())),
        '固定词组频次':{p:sum(c['content'].count(p) for c in chapters) for p in PHRASES},
        '金句候选':candidates,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('src', type=Path)
    ap.add_argument('-o', '--output', type=Path)
    args = ap.parse_args()
    try:
        raw = args.src.read_bytes()
        report = analyze(json.loads(raw.decode('utf-8-sig')))
        report['来源'] = {'filename':args.src.name, 'sha256':hashlib.sha256(raw).hexdigest()}
        if args.output:
            write_outputs(args.src, {args.output:dump(report)})
        print(dump(report))
    except (OSError, ValueError) as exc:
        ap.exit(2, f'分析失败：{exc}\n')

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    main()
