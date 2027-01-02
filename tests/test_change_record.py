import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / 'templates/project'
sys.path.insert(0, str(PROJECT / 'scripts'))
import change_record  # noqa: E402

CSV = 'src/main/java/com/example/legacy/order/OrderCsvController.java'
FORM = 'src/main/java/com/example/legacy/order/OrderSearchForm.java'


class ChangeRecordTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'app'
        shutil.copytree(ROOT / 'tests/fixtures/legacy-app', self.root, ignore=shutil.ignore_patterns('target'))
        self.record = self.root / 'docs/changes/範囲.md'

    def run_cli(self, *args):
        out = io.StringIO()
        with mock.patch.object(change_record, 'ROOT', self.root), mock.patch.object(sys, 'argv', ['change_record.py', *args]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = change_record.main()
            except SystemExit as error:
                code = error.code
        return code, out.getvalue()

    def new(self, *targets):
        code, out = self.run_cli('new', '範囲', *(a for t in targets or ('order/search',) for a in ('--target', t)))
        self.assertEqual(0, code, out)

    def edit(self, pattern, new, count=0):
        text, done = re.subn(pattern, new, self.record.read_text(encoding='utf-8'), count=count, flags=re.M)
        self.assertTrue(done, pattern)
        self.record.write_text(text, encoding='utf-8')

    def decide_all(self):
        self.edit(r'^(- 段階：).*$', r'\1普通')
        self.edit(r'\| 未判断 \|  \|$', '| 変更不要 | 条件を使わない |')
        if '未確認' in self.record.read_text(encoding='utf-8'):
            self.edit(r'\| 未確認 \|$', '| コードを読んだ。a \\| b |')

    def test_no_records_is_not_a_pass(self):
        code, out = self.run_cli('check')
        self.assertEqual(0, code)
        config = json.loads((PROJECT / 'config/verify.json').read_text(encoding='utf-8'))
        self.assertRegex(out, next(c for c in config['checks'] if c['id'] == 'changes')['nothing_to_check'])
        (self.root / 'docs/changes').mkdir()
        (self.root / 'docs/changes/README.md').write_text('# 書式\n', encoding='utf-8')
        self.assertIn('改修記録はありません', self.run_cli('check')[1])

    def test_every_place_needs_a_decision_and_a_reason(self):
        self.new('t_order.order_date', 'order/search')
        code, out = self.run_cli('check')
        self.assertEqual(1, code)
        self.assertIn(f'{CSV}：未判断', out)
        self.assertIn(f'{FORM}：未判断', out, 'the form that receives the screen input')
        self.assertIn('TableMaintenance.java：getBean(…) で実行時に呼び出し先が決まる → 確認結果がない', out)
        self.assertIn('段階が', out)
        self.decide_all()
        self.assertEqual((0, True), (self.run_cli('check')[0], 'OK' in self.run_cli('check')[1]))
        self.edit(r'(OrderCsvController.*?\| 変更不要 \|) .* \|$', r'\1  |')
        self.assertIn(f'{CSV}：「変更不要」の理由がない', self.run_cli('check')[1])
        self.edit(r'(OrderCsvController.*?\|) 変更不要 \|  \|$', r'\1 たぶん不要 | x |')
        self.assertIn('判断が正しくない', self.run_cli('check')[1])
        self.edit(r'\| たぶん不要 \| x \|$', '| 変更する ||')
        self.assertEqual(0, self.run_cli('check')[0], 'an empty last cell without spaces is still a cell')
        self.edit(r'\| 変更する \|\|$', '| 変更する |')
        self.assertIn('表の列の数が合わない行がある', self.run_cli('check')[1])

    def test_a_place_missing_from_the_record_is_found_until_it_is_closed(self):
        self.new()
        self.decide_all()
        self.edit(r'^.*OrderSearchForm\.java.*\n', '')
        code, out = self.run_cli('close', '範囲')
        self.assertEqual(1, code)
        self.assertIn(f'{FORM}：記録にない影響箇所', out)
        self.assertIn('- 状態：作業中', self.record.read_text(encoding='utf-8'))
        self.assertEqual(0, self.run_cli('update', '範囲')[0])
        text = self.record.read_text(encoding='utf-8')
        self.assertEqual(1, text.count('| 未判断 |'), 'update adds only the new place and keeps the decisions')
        self.assertIn('## 次にすること', text)
        self.decide_all_again()
        self.assertEqual(0, self.run_cli('close', '範囲')[0])
        self.assertIn('- 状態：完了', self.record.read_text(encoding='utf-8'))
        (self.root / 'src/main/resources/templates/order/search.html').unlink()
        self.assertEqual(0, self.run_cli('check')[0], 'later changes do not reopen a finished record')

    def decide_all_again(self):
        self.edit(r'\| 未判断 \|  \|$', '| 変更する | 項目を追加 |')

    def test_update_is_stable_and_keeps_places_added_by_hand(self):
        self.new('t_order.order_date')
        self.decide_all()
        self.edit(r'^(\| `README\.md`.*)$', '\\1\n| `src/main/resources/messages.properties` | 手で追加 | 変更する | a \\\\| b |')
        before = self.record.read_text(encoding='utf-8')
        self.assertEqual(0, self.run_cli('update', '範囲')[0])
        once = self.record.read_text(encoding='utf-8')
        self.assertEqual(sorted(before.splitlines()), sorted(once.splitlines()))
        self.run_cli('update', '範囲')
        self.assertEqual(once, self.record.read_text(encoding='utf-8'))

    def test_a_high_risk_change_needs_an_approval_and_a_second_review(self):
        self.new()
        self.decide_all()
        self.edit(r'^- 段階：普通$', '- 段階：高')
        code, out = self.run_cli('check')
        self.assertEqual(1, code)
        self.assertIn('承認が書かれていない', out)
        self.assertIn('第二レビューが書かれていない', out)

    def test_a_removed_or_unknown_target_is_an_incomplete_check(self):
        self.new('order/search', 'OrderMapper.count')
        self.decide_all()
        self.edit(r'`OrderMapper\.count`', '`OrderMapper.gone`')
        code, out = self.run_cli('check')
        self.assertEqual(2, code)
        self.assertIn('（削除済み）', out)
        self.edit(r'`OrderMapper\.gone`', '`OrderMapper.gone`（削除済み）')
        self.assertEqual(0, self.run_cli('check')[0])

    def test_wrong_use_stops(self):
        for args in (('new', '範囲'), ('new', '../x', '--target', 'order/search'), ('update',), ('update', 'ない'), ('check', 'ない'),
                     ('new', 'x', '--target', 'no_such_thing')):
            with self.subTest(args=args):
                self.assertEqual(2, self.run_cli(*args)[0])
        self.assertFalse((self.root / 'docs/changes/x.md').exists())
        self.new()
        self.assertEqual(2, self.run_cli('new', '範囲', '--target', 'order/search')[0], 'an existing record is not overwritten')


if __name__ == '__main__':
    unittest.main()
