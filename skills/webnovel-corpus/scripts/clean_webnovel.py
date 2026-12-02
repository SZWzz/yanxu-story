#!/usr/bin/env python3
"""Conservative chapter cleaning with a complete audit log. Python 3.10+."""
import argparse
import sys
import hashlib
import importlib.util
import json
from pathlib import Path
import re

# Only explicit author-note markers are automatically removed. Ambiguous lines stay.
NOTE = re.compile(r'^(?:作者的话|作者有话说|作话|题外话)\s*[：:].*$')
SUSPECT = re.compile(r'^(?:PS\s*[：:.]|求(?:月票|推荐|收藏|订阅|打赏|追读)|作者|笔名|本章)', re.I)

class Cleaner:
    def __init__(self, extra=None, dedupe=False):
        self.extra = {s.strip() for s in (extra or []) if s.strip()}
        self.dedupe = dedupe
        self.log = []
        self.flagged = []
        self.stats = {'chapters':0, 'paras_in':0, 'paras_out':0, 'noise_removed':0, 'dedup_removed':0}

    def is_noise(self, line):
        s = line.strip()
        return bool(NOTE.fullmatch(s)) or s in self.extra

    def clean_chapter(self, cidx, content, chapter_index=None):
        out = []
        previous = None
        for lineno, p in enumerate(content.split('\n'), 1):
            self.stats['paras_in'] += 1
            s = p.strip()
            entry = {'chapter_index':chapter_index, 'chapter_num':cidx, 'line':lineno, 'text':p}
            rule = None
            if self.is_noise(p):
                rule = 'custom_exact_line' if s in self.extra else 'explicit_author_note'
                self.stats['noise_removed'] += 1
            elif self.dedupe and p and p == previous:
                rule = 'adjacent_exact_duplicate'
                self.stats['dedup_removed'] += 1
            if rule:
                self.log.append({**entry, 'rule':rule})
            else:
                out.append(p)
                if SUSPECT.match(s):
                    self.flagged.append({**entry, 'rule':'ambiguous_keep'})
            previous = p
        self.stats['paras_out'] += len(out)
        return '\n'.join(out)

    def process_chapters(self, chapters):
        validate_chapters(chapters)
        result = []
        for i, c in enumerate(chapters, 1):
            self.stats['chapters'] += 1
            result.append({**c, 'content':self.clean_chapter(c['num'], c['content'], i)})
        return result


def load_chapters(path, is_json, encoding='utf-8-sig', parser_report=None):
    if is_json:
        return validate_chapters(json.loads(Path(path).read_text(encoding='utf-8-sig')))
    script = Path(__file__).resolve().with_name('parse_webnovel.py')
    if not script.is_file():
        raise ValueError('TXT 入口需要本技能 scripts/parse_webnovel.py；请恢复完整技能包，或使用章节 JSON')
    spec = importlib.util.spec_from_file_location('webnovel_parser', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.parse_webnovel(Path(path).read_text(encoding=encoding), parser_report)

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


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('src', type=Path)
    ap.add_argument('dst', type=Path)
    ap.add_argument('--json', action='store_true', help='输入为章节数组 JSON；.json 后缀也自动识别')
    ap.add_argument('--encoding', default='utf-8-sig')
    ap.add_argument('--extra', default='', help='竖线分隔的完整行字面文本，不是正则表达式')
    ap.add_argument('--dedupe', action='store_true', help='仅删除相邻且全文完全相同的非空行')
    ap.add_argument('--log', type=Path, help='默认 <输出文件>.log.json')
    args = ap.parse_args()
    try:
        parser_report = {}
        chapters = load_chapters(args.src, args.json or args.src.suffix.lower()=='.json', args.encoding, parser_report)
        cleaner = Cleaner(extra=args.extra.split('|'), dedupe=args.dedupe)
        result = cleaner.process_chapters(chapters)
        report = {
            'schema_version':1, 'source_name':args.src.name,
            'source_sha256':hashlib.sha256(args.src.read_bytes()).hexdigest(),
            'options':{'dedupe':args.dedupe, 'extra':sorted(cleaner.extra)},
            'stats':cleaner.stats, 'removed_lines':cleaner.log, 'flagged_lines':cleaner.flagged,
            'empty_chapters':[i for i,c in enumerate(result,1) if not c['content'].strip()],
            'parser_report':parser_report,
        }
        logpath = args.log or Path(str(args.dst)+'.log.json')
        if args.dst.resolve() == logpath.resolve():
            raise ValueError('正文与日志输出路径不能相同')
        write_outputs(args.src, {args.dst:dump(result), logpath:dump(report)})
        print(dump({'output':str(args.dst), 'log':str(logpath), 'stats':cleaner.stats,
                    'flagged':len(cleaner.flagged), 'empty_chapters':report['empty_chapters']}))
    except (OSError, ValueError, LookupError) as exc:
        ap.exit(2, f'清洗失败：{exc}\n')

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    main()
