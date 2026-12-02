SCRIPT = 'clean_webnovel.py'
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("subject", ROOT / "scripts" / SCRIPT)
subject = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subject)

class CleanerTests(unittest.TestCase):
    def test_preserve_narrative(self):
        text = '作者站在门口，手里握着刀。\n笔名只是伪装。\n哈哈！\n——\n求月票的人是小说中的作家。'
        self.assertEqual(subject.Cleaner().clean_chapter(1, text), text)
    def test_clear_note_removed_and_logged(self):
        c = subject.Cleaner()
        self.assertEqual(c.clean_chapter(7, '剧情。\n作者的话：明天加更\n结尾。'), '剧情。\n结尾。')
        self.assertEqual(c.log[0]['line'], 2)
        self.assertEqual(c.log[0]['chapter_num'], 7)
        self.assertEqual(c.log[0]['text'], '作者的话：明天加更')
    def test_dedupe_only_adjacent_exact(self):
        p = '长长的相同开头' * 10
        text = p + '甲\n' + p + '乙\n' + p + '乙\n转场\n' + p + '甲'
        c = subject.Cleaner(dedupe=True)
        out = c.clean_chapter(1, text)
        self.assertEqual(out.splitlines(), [p+'甲', p+'乙', '转场', p+'甲'])
        self.assertEqual(len(c.log), 1)
    def test_txt_dependency(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'book.txt'
            path.write_text('第1章 夜\n正文', encoding='utf-8')
            self.assertEqual(subject.load_chapters(path, False)[0]['content'], '正文')
    def test_empty_and_invalid_schema(self):
        for rows in ([], [{'num': 1, 'title': '夜'}]):
            with self.assertRaises(ValueError): subject.Cleaner().process_chapters(rows)
    def test_extra_is_literal_whole_line(self):
        c = subject.Cleaner(extra=['家人们'])
        self.assertEqual(c.clean_chapter(1, '家人们都在等他。\n家人们'), '家人们都在等他。')
    def test_preserve_extra_fields_and_input(self):
        rows = [{'num': 1, 'title': '夜', 'content': '正文', 'source_id': 'abc'}]
        out = subject.Cleaner().process_chapters(rows)
        self.assertEqual(out[0]['source_id'], 'abc')
        self.assertEqual(rows[0]['content'], '正文')

    def test_blanks_indent_and_ambiguous_notes_preserved(self):
        text = '  正文\n\n\nPS：角色写在纸上的话\n正文'
        c = subject.Cleaner()
        self.assertEqual(c.clean_chapter(1, text), text)
        self.assertEqual(c.flagged[0]['line'], 4)
    def test_dedupe_does_not_cross_blank_or_removed_line(self):
        text = '重复\n\n重复\n作者的话：明天更新\n重复'
        c = subject.Cleaner(dedupe=True)
        self.assertEqual(c.clean_chapter(1,text), '重复\n\n重复\n重复')
        self.assertEqual(c.stats['dedup_removed'], 0)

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
