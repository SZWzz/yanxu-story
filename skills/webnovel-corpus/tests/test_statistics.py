SCRIPT = 'analyze_webnovel.py'
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("subject", ROOT / "scripts" / SCRIPT)
subject = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subject)

class AnalysisTests(unittest.TestCase):
    def test_punctuation_and_candidates(self):
        r = subject.analyze([{'num':1, 'title':'夜', 'content':'这一剑终于斩断了命运！所有人都抬起头来！·'}])
        self.assertEqual(r['标点统计']['！'], 2)
        self.assertEqual(r['标点统计']['·'], 1)
        self.assertTrue(r['金句候选'])
        self.assertEqual(r['金句候选'][0]['chapter_num'], 1)
    def test_phrase_count_not_arbitrary_chunks(self):
        r = subject.analyze([{'num':1, 'title':'夜', 'content':'然而他没有停下，然而他仍在前行。'}])
        self.assertEqual(r['固定词组频次']['然而'], 2)
        self.assertNotIn('热词', r)
    def test_empty_invalid_input(self):
        for rows in ([], [{'num':1, 'title':'夜', 'content':None}]):
            with self.assertRaises(ValueError): subject.analyze(rows)

    def test_phrase_does_not_cross_chapters_and_empty_chapter_reported(self):
        rows = [{'num':1,'title':'','content':'就'}, {'num':2,'title':'','content':'在这时'}, {'num':3,'title':'','content':''}]
        report = subject.analyze(rows)
        self.assertEqual(report['固定词组频次']['就在这时'], 0)
        self.assertEqual(report['空章索引'], [3])
        self.assertEqual(report['总正文字符数'], 4)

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
