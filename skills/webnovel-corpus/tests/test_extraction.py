SCRIPT = 'parse_webnovel.py'
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("subject", ROOT / "scripts" / SCRIPT)
subject = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subject)

class ParserTests(unittest.TestCase):
    def test_supported_headers(self):
        rows = subject.parse_webnovel("简介\n第一章 初来\n章节更新时间：昨天\n正文甲\n第2 归来\n章节更新时间：今天\n正文乙")
        self.assertEqual([c['num'] for c in rows], [1, 2])
        self.assertEqual(rows[0]['content'], '正文甲')
    def test_no_chapters_is_error(self):
        with self.assertRaises(ValueError): subject.parse_webnovel('只有简介')
    def test_scene_break_preserved(self):
        self.assertIn('——', subject.parse_webnovel('第1章 夜\n正文\n——\n翌日')[0]['content'])
    def test_missing_chapter_word_requires_metadata(self):
        rows = subject.parse_webnovel('第1章 夜\n第2 名受害者出现了\n正文')
        self.assertEqual(len(rows), 1)
        self.assertIn('受害者', rows[0]['content'])

    def test_number_conversion_and_warnings(self):
        self.assertEqual(subject.chapter_number('一万零五十五'), 10055)
        self.assertEqual(subject.chapter_number('二〇二六'), 2026)
        report = {}
        rows = subject.parse_webnovel('第1章 一\n正文\n第3章 三\n第3章 重号\n正文', report)
        self.assertEqual([c['num'] for c in rows], [1,3,3])
        kinds = {w['type'] for w in report['warnings']}
        self.assertEqual(kinds, {'number_jump', 'duplicate_number', 'empty_chapter'})
    def test_metadata_inside_body_is_not_removed(self):
        text = '第1章 一\n正文\n章节更新时间：这是角色读到的一行字'
        self.assertIn('章节更新时间', subject.parse_webnovel(text)[0]['content'])

class OutputTests(unittest.TestCase):
    def test_existing_output_preserved_and_no_partial_files(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            src, first, second = (Path(td)/n for n in ('in', 'first', 'second'))
            src.write_text('source', encoding='utf-8')
            second.write_text('keep', encoding='utf-8')
            with self.assertRaises(ValueError):
                subject.write_outputs(src, {first:'new', second:'replace'})
            self.assertFalse(first.exists())
            self.assertEqual(second.read_text(encoding='utf-8'), 'keep')
            with self.assertRaises(ValueError): subject.write_outputs(src, {src:'replace'})
            self.assertEqual(src.read_text(encoding='utf-8'), 'source')

if __name__ == "__main__": unittest.main()
