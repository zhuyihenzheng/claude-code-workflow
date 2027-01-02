import http.server
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
import urllib.parse

from tests.test_htmx_check import NODE, playwright_available

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'templates/project/scripts/page-check.mjs'
FORM = '''<!doctype html><meta charset="utf-8"><form action="/search" method="get">
<input id="name" name="{field}" value="{name}" maxlength="5"><button id="go" type="{kind}">検索</button></form>{body}'''


class App(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        name = dict(urllib.parse.parse_qsl(url.query)).get('name', '')
        rows = ''.join(f'<tr><td>{r}</td></tr>' for r in ('A1', 'B1', 'B2') if r.startswith(name))
        pages = {
            '/search': FORM.format(field='name', name=name, kind='submit', body=f'<table>{rows}</table>'),
            '/wrong-field': FORM.format(field='nmae', name='', kind='submit', body='<table></table>'),
            '/dead-button': FORM.format(field='name', name='', kind='button', body='<table><tr><td>B1</td></tr><tr><td>B2</td></tr></table>'),
            '/message': '<!doctype html><meta charset="utf-8"><p id="m">??E101_ja??</p>',
            '/script-error': '<!doctype html><meta charset="utf-8"><p id="m">OK</p><script>missing()</script>',
            '/slow': '<!doctype html><meta charset="utf-8"><p id="m">前</p><button id="go" onclick="setTimeout(() => {m.textContent=\'後\'}, 200)">x</button>',
        }
        body = pages.get(url.path)
        self.send_response(200 if body else 500)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write((body or '<p id="m">OK</p>').encode())

    def log_message(self, *_args):
        pass


@unittest.skipUnless(playwright_available() or os.environ.get('PAGE_CHECK_REQUIRED'), 'node / playwright がない')
class PageCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), App)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def run_cases(self, *cases, base=None):
        with tempfile.TemporaryDirectory() as temp:
            items = [{'id': f'T{i}', 'name': '名前', 'source': '設計書', **c} for i, c in enumerate(cases)]
            (Path(temp) / 'cases.json').write_text(json.dumps({
                'base': base or f'http://127.0.0.1:{self.server.server_port}', 'timeout': 1500, 'cases': items}), encoding='utf-8')
            run = subprocess.run([NODE, str(SCRIPT), 'cases.json'], cwd=temp, capture_output=True, text=True, encoding='utf-8', timeout=90)
            shots = len(list(Path(temp).glob('target/page-check/*.png')))
            xml = Path(temp, 'target/page-check/TEST-page-check.xml')
            return run.returncode, run.stdout + run.stderr, shots, xml.read_text(encoding='utf-8') if xml.is_file() else ''

    def test_a_submitted_form(self):
        code, out, shots, xml = self.run_cases(
            {'open': '/search', 'fill': {'#name': 'B'}, 'click': '#go',
             'expect': {'path': '/search', 'texts': {'td': ['B1', 'B2']}, 'value': {'#name': 'B'}, 'absent': {'table': 'A1'}}},
            {'open': '/slow', 'click': '#go', 'navigation': False, 'expect': {'contains': {'#m': '後'}}},
            {'open': '/error', 'expect': {'status': 500, 'contains': {'#m': 'OK'}}})
        self.assertEqual((0, 3), (code, shots), out)
        self.assertIn('tests="3" failures="0"', xml)

    def test_what_a_server_side_test_does_not_see(self):
        result = {'texts': {'td': ['B1', 'B2']}}
        code, out, _shots, xml = self.run_cases(
            {'open': '/wrong-field', 'fill': {'#name': 'B'}, 'click': '#go', 'expect': result},
            {'open': '/dead-button', 'click': '#go', 'expect': result},
            {'open': '/search', 'fill': {'#name': 'BBBBBBBB'}, 'click': '#go', 'expect': result},
            {'open': '/message', 'expect': {'absent': {'#m': 'x'}}},
            {'open': '/script-error', 'expect': {'contains': {'#m': 'OK'}}},
            {'open': '/error', 'expect': {'contains': {'#m': 'OK'}}},
            {'open': '/search', 'fill': {'#nothing': 'B'}, 'expect': result})
        self.assertEqual(1, code, out)
        self.assertIn('failures="7"', xml)
        for text in ('["A1","B1","B2"]（期待', '遷移しなかった', '未定義のメッセージが表示されている：??E101_ja??', 'スクリプトのエラー', 'HTTP 500', '#nothing が 0 件'):
            self.assertIn(text, out)

    def test_incomplete_checks_exit_2(self):
        good = {'open': '/search', 'expect': {'contains': {'td': 'A1'}}}
        self.assertEqual(2, self.run_cases()[0])
        self.assertEqual(2, self.run_cases({'open': '/search', 'expect': {}})[0], '画面の内容を確認しないケースは受け付けない')
        self.assertEqual(2, self.run_cases({**good, 'expects': {}})[0])
        self.assertEqual(2, self.run_cases(good, base='http://127.0.0.1:1')[0])


if __name__ == '__main__':
    unittest.main()
