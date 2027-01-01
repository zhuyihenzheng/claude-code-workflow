import contextlib
import http.server
import io
import json
import os
from pathlib import Path
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / 'templates/project'
sys.path.insert(0, str(PROJECT / 'scripts'))
import verify  # noqa: E402

JUNIT = '<testsuite><testcase classname="a.OrderTest" name="finds"/>{}</testsuite>'


def py(code):
    return ['{python}', '-c', code]


class Verify(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.git('init', '-q', '-b', 'main')
        self.write('.gitignore', 'target/\n')
        self.write('src/A.java', 'class A { }')
        self.checks({'id': 'ok', 'name': 'OK', 'when': ['**'], 'run': py('')})
        self.commit()
        self.git('switch', '-qc', 'work')

    def git(self, *args):
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], cwd=self.root, check=True, capture_output=True)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'x')

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def checks(self, *checks, **extra):
        self.write('config/verify.json', json.dumps({'checks': list(checks), **extra}))

    def run_cli(self, *args):
        out = io.StringIO()
        with mock.patch.object(verify, 'ROOT', self.root), mock.patch.object(sys, 'argv', ['verify.py', *args]), \
                mock.patch.dict(os.environ, {'GITHUB_ACTIONS': '', 'GITHUB_STEP_SUMMARY': ''}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return verify.main(), out.getvalue()

    def statuses(self):
        data = json.loads((self.root / 'target/verify/result.json').read_text(encoding='utf-8'))
        return {r['id']: r['status'] for r in data['results']}

    def test_only_the_checks_that_concern_the_changed_files_run(self):
        self.checks({'id': 'java', 'name': 'J', 'when': ['**/*.java'], 'run': py('')}, {'id': 'docs', 'name': 'D', 'when': ['docs/**'], 'run': py('')})
        self.commit()
        self.git('branch', '-f', 'main')
        self.write('docs/設計 書.md', 'x')
        self.assertEqual(0, self.run_cli()[0])
        self.assertEqual({'java': '不適用', 'docs': '合格'}, self.statuses())
        (self.root / 'src/A.java').unlink()
        self.run_cli()
        self.assertEqual('合格', self.statuses()['java'], '削除したファイルも変更に含む')
        self.commit()
        self.run_cli()
        self.assertEqual('合格', self.statuses()['java'], 'コミット済みの変更も含む')

    def test_nothing_changed_is_not_a_pass(self):
        self.git('branch', '-f', 'main')
        code, out = self.run_cli()
        self.assertEqual(2, code)
        self.assertIn('変更がない', out)
        self.assertEqual(0, self.run_cli('--all')[0])

    def test_what_did_not_run_is_never_shown_as_passed(self):
        cases = {
            'unset': {'run': None, 'todo': '起動方法を書く'},
            'missing': {'run': ['no-such-program-x']},
            'wrapper': {'run': ['./no-such-wrapper']},
            'incomplete': {'run': py('raise SystemExit(2)'), 'incomplete_codes': [2]},
            'timeout': {'run': py('import time; time.sleep(30)'), 'timeout': 1},
            'zero-tests': {'run': py(''), 'junit': ['target/TEST-*.xml']},
        }
        self.checks(*({'id': i, 'name': i, 'when': ['**'], **c} for i, c in cases.items()))
        code, out = self.run_cli('--all')
        self.assertEqual(2, code)
        self.assertEqual(dict.fromkeys(cases, '未実行'), self.statuses())
        self.assertIn('起動方法を書く', out)
        text = (self.root / 'target/verify/summary.md').read_text(encoding='utf-8')
        self.assertIn('**判定：未完了**（未実行 6 件）', text)
        self.assertNotIn('合格 |', text)

    def test_an_empty_check_is_not_applicable_instead_of_passed(self):
        self.checks({'id': 'spec', 'name': 'S', 'when': ['**'], 'run': py('print("no pairs registered")'), 'nothing_to_check': 'no pairs'},
                    {'id': 'ok', 'name': 'O', 'when': ['**'], 'run': py('')})
        self.assertEqual(0, self.run_cli('--all')[0])
        self.assertEqual('不適用', self.statuses()['spec'])

    def test_failures_win_and_show_the_end_of_the_log(self):
        self.checks({'id': 'bad', 'name': 'B', 'when': ['**'], 'run': py('print("直し方：X"); raise SystemExit(1)')},
                    {'id': 'after', 'name': 'A', 'when': ['**'], 'run': py(''), 'needs': 'bad'})
        code, out = self.run_cli('--all')
        self.assertEqual(1, code)
        self.assertIn('直し方：X', out)
        self.assertEqual({'bad': '失敗', 'after': '未実行'}, self.statuses())

    def test_junit_results_left_by_an_earlier_run_do_not_count(self):
        self.write('target/TEST-old.xml', JUNIT.format(''))
        self.checks({'id': 't', 'name': 'T', 'when': ['**'], 'run': py(''), 'junit': ['target/TEST-*.xml']})
        self.assertEqual(2, self.run_cli('--all')[0])
        skipped = JUNIT.format('<testcase name="s"><skipped/></testcase>')
        write = f'open("target/TEST-new.xml", "w").write({skipped!r})'
        self.checks({'id': 't', 'name': 'T', 'when': ['**'], 'run': py(write), 'junit': ['target/TEST-*.xml']})
        code, out = self.run_cli('--all')
        self.assertEqual(0, code)
        self.assertIn('テスト 1 件を実行、スキップ 1 件', out)
        broken = JUNIT.format('<testcase classname="a.OrderTest" name="pages"><failure message="expected 2"/></testcase>')
        self.checks({'id': 't', 'name': 'T', 'when': ['**'], 'junit': ['target/TEST-*.xml'],
                     'run': py(f'open("target/TEST-other.xml", "w").write({broken!r})')})
        code, out = self.run_cli('--all')
        self.assertEqual(1, code, '終了コードが 0 でも、結果に失敗があれば失敗')
        self.assertIn('OrderTest#pages：expected 2', out)

    def test_status_follows_the_content_not_the_commit(self):
        self.assertEqual(2, self.run_cli('--status')[0])
        self.write('src/B.java', 'class B { }')
        self.assertEqual(0, self.run_cli()[0])
        self.assertEqual(0, self.run_cli('--status')[0])
        self.commit()
        self.assertEqual(0, self.run_cli('--status')[0], '同じ内容をコミットしても有効')
        self.write('src/C.java', 'class C { }')
        code, out = self.run_cli('--status')
        self.assertEqual(2, code)
        self.assertIn('今のコードに対するものではありません', out)
        before = subprocess.run(['git', 'status', '--porcelain'], cwd=self.root, capture_output=True, text=True).stdout
        self.assertEqual('?? src/C.java\n', before, 'git のインデックスは変えない')

    def test_files_changed_while_checking_make_the_result_unusable(self):
        self.checks({'id': 'gen', 'name': 'G', 'when': ['**'], 'run': py('open("src/G.java", "w").write("x")')})
        code, out = self.run_cli('--all')
        self.assertEqual(2, code)
        self.assertIn('検証中にファイルが変わった', out)
        self.assertEqual(2, self.run_cli('--status')[0])

    def test_quick_only_and_except(self):
        self.checks({'id': 'fast', 'name': 'F', 'when': ['**'], 'run': py(''), 'quick': True}, {'id': 'slow', 'name': 'S', 'when': ['**'], 'run': py('')})
        for args, code, slow in ((['--quick'], 2, '未実行'), (['--only', 'fast'], 2, '未実行'), (['--except', 'slow'], 0, '未実行'), ([], 0, '合格')):
            with self.subTest(args=args):
                found, out = self.run_cli('--all', *args)
                self.assertEqual((code, slow), (found, self.statuses()['slow']))
        self.run_cli('--all', '--except', 'slow')
        self.assertIn('（未実行 1 件）', (self.root / 'target/verify/summary.md').read_text(encoding='utf-8'))
        self.assertEqual(2, self.run_cli('--only', 'typo')[0])

    def test_a_single_test_accepts_only_a_test_name(self):
        self.checks({'id': 'ok', 'name': 'O', 'when': ['**'], 'run': py('')},
                    single_test={'run': ['{python}', '-c', 'import sys; print("arg", sys.argv[1])', '{test}']})
        code, out = self.run_cli('--test', 'a.OrderTest#finds')
        self.assertEqual(0, code)
        self.assertIn('arg a.OrderTest#finds', (self.root / 'target/verify/single-test.log').read_text(encoding='utf-8'))
        for name in ('A -DskipTests', 'A&calc', 'A#b;c', '-X', 'A,B', '../A', 'A%PATH%'):
            with self.subTest(name=name):
                self.assertEqual(2, self.run_cli(f'--test={name}')[0])

    def test_a_server_that_already_runs_is_not_used(self):
        class Quiet(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(404)
                self.end_headers()

            def log_message(self, *_args):
                pass

        # TCPServer, not HTTPServer: the latter looks the host name up, which takes over 30 seconds on macOS runners.
        class Server(socketserver.TCPServer):
            allow_reuse_address = True  # lets the application take over the port at once

        server = Server(('127.0.0.1', 0), Quiet)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f'http://127.0.0.1:{port}/'
        app = ('import http.server as h, socketserver as s; s.TCPServer.allow_reuse_address = True; '
               f's.TCPServer(("127.0.0.1", {port}), h.SimpleHTTPRequestHandler).serve_forever()')
        check = {'id': 'screen', 'name': 'S', 'when': ['**'], 'run': py(f'import urllib.request as u; u.urlopen("{url}")'),
                 'app': {'run': py(app), 'ready': url, 'timeout': 30}}
        self.checks(check)
        code, out = self.run_cli('--all')
        server.shutdown()
        server.server_close()
        self.assertEqual(2, code)
        self.assertIn('すでに別のアプリケーションが動いている', out)
        code, out = self.run_cli('--all')
        self.assertEqual(0, code, out)
        self.assertFalse(verify.answers(url), '確認が終わったらアプリケーションを止める')
        self.checks({**check, 'app': {**check['app'], 'run': py('print("port in use"); raise SystemExit(1)')}})
        self.assertIn('起動せずに終了した', self.run_cli('--all')[1])

    def test_a_broken_configuration_stops(self):
        for text in ('{', '{"checks": []}', '{"checks": [{"id": "a", "name": "A", "when": ["**"]}]}',
                     '{"checks": [{"id": "a", "name": "A", "when": ["**"], "run": ["x"], "ignore_failure": true}]}'):
            with self.subTest(text=text):
                self.write('config/verify.json', text)
                self.assertEqual(2, self.run_cli('--all')[0])

    def test_the_template_configuration_is_valid(self):
        config = verify.load_config(PROJECT)
        self.assertIsNone(next(c for c in config['checks'] if c['id'] == 'screen')['run'])
        for check in config['checks']:
            for part in check['run'] or []:
                if part.startswith('scripts/'):
                    self.assertTrue((PROJECT / part).is_file(), part)


if __name__ == '__main__':
    unittest.main()
