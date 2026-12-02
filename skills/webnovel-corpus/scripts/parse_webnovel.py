#!/usr/bin/env python3
"""Parse downloaded novel TXT into chapters; standard library, Python 3.10+."""
import argparse
import sys
import hashlib
import json
from pathlib import Path
import re

DIGITS = dict(zip('零〇一二两三四五六七八九', [0,0,1,2,2,3,4,5,6,7,8,9]))
UNITS = {'十':10, '百':100, '千':1000}
NUMBER = r'[0-9零〇一二两三四五六七八九十百千万]+'
TITLE = re.compile(r'^第\s*(' + NUMBER + r')\s*章\s*(.*)$')
FALLBACK = re.compile(r'^第\s*(' + NUMBER + r')\s+(.+)$')
UPDATE = re.compile(r'^章节更新时间\s*[：:]')


def chapter_number(s):
    if s.isascii() and s.isdigit():
        return int(s)
    if all(ch in DIGITS for ch in s):
        return int(''.join(str(DIGITS[ch]) for ch in s))
    total = section = digit = 0
    for ch in s:
        if ch in DIGITS:
            digit = DIGITS[ch]
        elif ch in UNITS:
            section += (digit or 1) * UNITS[ch]
            digit = 0
        elif ch == '万':
            total += (section + digit or 1) * 10000
            section = digit = 0
        else:
            raise ValueError(f'不支持的章节号：{s}')
    return total + section + digit


def parse_webnovel(text, report=None):
    lines = text.lstrip('\ufeff').splitlines()
    chapters, body, current = [], [], None
    skipped = []
    def flush():
        if current is not None:
            chapters.append({**current, 'content': '\n'.join(body).strip()})
    for i, raw in enumerate(lines):
        s = raw.strip()
        m = TITLE.fullmatch(s)
        if not m:
            candidate = FALLBACK.fullmatch(s)
            if candidate and any(UPDATE.match(x.strip()) for x in lines[i+1:i+4]):
                m = candidate
        if m:
            flush()
            current = {'num': chapter_number(m.group(1)), 'title': m.group(2).strip()}
            body = []
        elif current is None:
            skipped.append({'line': i+1, 'rule': 'preamble', 'text': raw})
        elif UPDATE.match(s) and not any(p.strip() for p in body):
            skipped.append({'line': i+1, 'rule': 'chapter_update', 'text': raw})
        else:
            body.append(raw)
    flush()
    if not chapters:
        raise ValueError('未识别到章节；支持“第1章 标题”“第一章 标题”，请检查格式和编码')
    if report is not None:
        warnings = []
        seen = set()
        for i, c in enumerate(chapters):
            if not c['content'].strip(): warnings.append({'chapter_index':i+1, 'type':'empty_chapter'})
            if c['num'] in seen: warnings.append({'chapter_index':i+1, 'type':'duplicate_number', 'num':c['num']})
            if i and c['num'] != chapters[i-1]['num'] + 1:
                warnings.append({'chapter_index':i+1, 'type':'number_jump', 'from':chapters[i-1]['num'], 'to':c['num']})
            seen.add(c['num'])
        report.update({'schema_version':1, 'chapter_count':len(chapters), 'warnings':warnings, 'removed_lines':skipped})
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
    ap.add_argument('prefix')
    ap.add_argument('--encoding', default='utf-8-sig', help='显式指定输入编码；解码错误会停止')
    args = ap.parse_args()
    try:
        raw = args.src.read_bytes()
        report = {'source_name':args.src.name, 'source_sha256':hashlib.sha256(raw).hexdigest(), 'encoding':args.encoding}
        chapters = parse_webnovel(raw.decode(args.encoding), report)
        outputs = {
            args.prefix+'.json': dump(chapters),
            args.prefix+'_全文.txt': '\n\n'.join(f'第{c["num"]}章 {c["title"]}\n{c["content"]}' for c in chapters)+'\n',
            args.prefix+'_章节目录.txt': ''.join(f'{c["num"]}\t{c["title"]}\t{len(c["content"])}\n' for c in chapters),
            args.prefix+'_解析报告.json': dump(report),
        }
        write_outputs(args.src, outputs)
        print(f'解析 {len(chapters)} 章；警告 {len(report["warnings"])} 条；输出 {len(outputs)} 个文件')
    except (OSError, ValueError, LookupError) as exc:
        ap.exit(2, f'解析失败：{exc}\n')

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    main()
