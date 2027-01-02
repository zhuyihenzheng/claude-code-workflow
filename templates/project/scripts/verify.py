#!/usr/bin/env python3
"""統一検証：変更内容に合う検査を選んで実行し、結果と証跡を 1 か所に残す。人、Claude Code、GitHub Copilot、CI が同じコマンドを使う。

  python scripts/verify.py                        変更したファイルに関係する検査を実行する（完了報告・コミットの前）
  python scripts/verify.py --quick                短時間で終わる検査だけを実行する（作業の途中）
  python scripts/verify.py --test OrderTest#search  テストを 1 つだけ実行する（作業の途中。検証結果には残さない）
  python scripts/verify.py --all                  変更に関係なくすべて実行する（CI）
  python scripts/verify.py --status               最後の検証結果が、今のコードに対するものかを確認する
  --only ID,ID で検査を絞る、--except ID,ID で除く（除いた検査は「未実行」と表示する）、--base REF で比較元を指定する

検査の内容は config/verify.json に書く。結果は次の 4 つだけで、実行していない検査を合格とは表示しない。
  合格 / 失敗 / 未実行（設定がない、環境が足りない、時間切れ、テストが 1 件も動いていない など） / 不適用（変更に関係しない）
証跡は target/verify/ に置く：summary.md（人と AI が読む）、result.json（機械用）、<検査>.log。
終了コード：0 = 必要な検査がすべて合格、1 = 失敗がある、2 = 未実行がある・検証できていない。標準ライブラリのみ（Python 3.9+）。
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
PASSED, FAILED, NOT_RUN, NOT_NEEDED = '合格', '失敗', '未実行', '不適用'
MARKS = {PASSED: '✅', FAILED: '❌', NOT_RUN: '⚠️', NOT_NEEDED: '➖'}
TEST_NAME = re.compile(r'[A-Za-z_][\w.$]*(?:#[A-Za-z_]\w*)?')
# Build output is not source: writing it during the run must not make the result look outdated.
OUTPUT_DIRS = ('target', 'build', 'node_modules', '__pycache__')
KEYS = {'id', 'name', 'when', 'run', 'quick', 'needs', 'junit', 'incomplete_codes', 'github_args', 'app', 'timeout', 'todo', 'env',
        'nothing_to_check'}


class VerifyError(Exception):
    pass


def glob_regex(pattern):
    out = ''
    for token in re.findall(r'\*\*/|\*\*|\*|\?|[^*?]+', pattern):
        out += {'**/': '(?:.*/)?', '**': '.*', '*': '[^/]*', '?': '[^/]'}.get(token) or re.escape(token)
    return re.compile(out)


def load_config(root):
    path = root / 'config/verify.json'
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        checks = config['checks']
        ids = [c['id'] for c in checks]
        if not checks or len(set(ids)) != len(ids):
            raise ValueError('checks が空か、id が重複している')
        for check in checks:
            unknown = set(check) - KEYS
            if unknown or not re.fullmatch(r'[a-z0-9-]+', check['id']) or not check['name'] or not check['when']:
                raise ValueError(f'検査 {check["id"]} の書き方が正しくない（未知の項目：{"、".join(sorted(unknown)) or "なし"}）')
            if check.get('needs') and check['needs'] not in ids[:ids.index(check['id'])]:
                raise ValueError(f'検査 {check["id"]} の needs は、それより前の検査の id にする')
            if 'run' not in check or check['run'] is not None and not (check['run'] and all(isinstance(a, str) for a in check['run'])):
                raise ValueError(f'検査 {check["id"]} の run は、文字列の配列か null にする')
        return config
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise VerifyError(f'config/verify.json を読めません：{error!r}') from None


# --- git -------------------------------------------------------------------

def git(root, *args, env=None):
    try:
        run = subprocess.run(['git', '-C', str(root), '-c', 'core.quotepath=off', *args], capture_output=True,
                             env={**os.environ, **(env or {})})
    except OSError:
        return None
    return run.stdout.decode('utf-8', 'replace') if run.returncode == 0 else None


def find_base(root, asked):
    """The commit the change started from: where this branch left the base branch."""
    candidates = [asked] if asked else []
    if not asked:
        head = git(root, 'symbolic-ref', '--quiet', '--short', 'refs/remotes/origin/HEAD')
        candidates = [head.strip()] if head else ['origin/main', 'origin/master', 'main', 'master']
    for ref in candidates:
        base = None if ref.startswith('-') else git(root, 'merge-base', 'HEAD', ref)
        if base:
            return base.strip(), ref
    if asked:
        raise VerifyError(f'比較元が見つかりません：{asked}')
    return None, None


def changed_files(root, base):
    """Files that differ from the base: committed, staged, unstaged and untracked, including deleted ones."""
    diff = git(root, 'diff', '--name-only', '--no-renames', '-z', base, '--')
    untracked = git(root, 'ls-files', '--others', '--exclude-standard', '-z')
    if diff is None or untracked is None:
        raise VerifyError('変更したファイルを git から取得できません')
    prefix = (git(root, 'rev-parse', '--show-prefix') or '').strip()
    names = {n[len(prefix):] for n in diff.split('\0') if n.startswith(prefix)} | set(untracked.split('\0'))
    return sorted(n for n in names if n and not set(n.split('/')[:-1]) & set(OUTPUT_DIRS))


def fingerprint(root):
    """Hash of the working tree's content. Committing the same content does not change it; editing any file does."""
    index, objects = (git(root, 'rev-parse', '--git-path', name) for name in ('index', 'objects'))
    if index is None or objects is None:
        return None
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp) / 'index'
        source = root / index.strip()
        if source.is_file():
            shutil.copy2(source, copy)
        (Path(temp) / 'objects').mkdir()
        env = {'GIT_INDEX_FILE': str(copy), 'GIT_OBJECT_DIRECTORY': str(Path(temp) / 'objects'),
               'GIT_ALTERNATE_OBJECT_DIRECTORIES': str((root / objects.strip()).resolve())}
        excluded = [f':(exclude,glob)**/{name}/**' for name in OUTPUT_DIRS]
        if git(root, 'add', '-A', '--', '.', *excluded, env=env) is None:
            return None
        tree = git(root, 'write-tree', env=env)
    return tree.strip() if tree else None


# --- running ---------------------------------------------------------------

def decode(data):
    for encoding in ('utf-8', 'cp932'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', 'replace')


def command(args, test=''):
    mvnw = 'mvnw.cmd' if os.name == 'nt' else './mvnw'
    return [a.replace('{python}', sys.executable).replace('{mvnw}', mvnw).replace('{test}', test) for a in args]


def start(args, root, log, env=None):
    program = args[0]
    if '/' in program or program.endswith('.cmd'):
        path = root / program
        if not path.is_file():
            raise FileNotFoundError(program)
        program = str(path)
    elif not shutil.which(program):
        raise FileNotFoundError(program)
    group = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session': True}
    return subprocess.Popen([program, *args[1:]], cwd=root, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            env={**os.environ, 'PYTHONUTF8': '1', **(env or {})}, **group)


def stop(process):
    """Stop a command together with the processes it started (Maven forks a JVM for the application)."""
    if os.name == 'nt':
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], capture_output=True)
    else:
        for sign in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, sign)
                process.wait(15)
            except ProcessLookupError:
                break
            except subprocess.TimeoutExpired:
                continue
    process.wait()


def answers(url):
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=3) as response:
            return response.status < 500
    except urllib.error.HTTPError as error:
        return error.code < 500
    except (OSError, ValueError):
        return False


def start_app(app, root, log):
    """Start the changed code. An application that is already running may be an old build, so it is not used."""
    if answers(app['ready']):
        raise VerifyError(f'{app["ready"]} ですでに別のアプリケーションが動いている（古いコードの可能性がある）。停止してから実行する')
    process = start(command(app['run']), root, log)
    deadline = time.monotonic() + app.get('timeout', 180)
    while time.monotonic() < deadline:
        if answers(app['ready']):
            return process
        if process.poll() is not None:
            raise VerifyError('アプリケーションが起動せずに終了した')
        time.sleep(0.5)
    stop(process)
    raise VerifyError(f'アプリケーションが {app.get("timeout", 180)} 秒以内に起動しなかった')


def junit_files(root, patterns):
    return {p: (p.stat().st_mtime_ns, p.stat().st_ino) for pattern in patterns or [] for p in root.glob(pattern)}


def junit_cases(root, patterns, before):
    """(run, skipped, [failure]) from the JUnit XML files written by this run; those left by an earlier run do not count."""
    ran, skipped, failures = 0, 0, []
    for path, stamp in sorted(junit_files(root, patterns).items()):
        if before.get(path) == stamp:
            continue
        try:
            suite = ET.parse(path).getroot()
        except ET.ParseError:
            failures.append(f'{path.name}：結果のファイルが壊れている')
            continue
        for case in suite.iter('testcase'):
            bad = next((case.find(k) for k in ('failure', 'error') if case.find(k) is not None), None)
            if case.find('skipped') is not None:
                skipped += 1
                continue
            ran += 1
            if bad is not None:
                text = ' '.join((bad.get('message') or bad.text or '').split())[:200]
                failures.append(f'{case.get("classname", "").split(".")[-1]}#{case.get("name")}：{text}')
    return ran, skipped, failures


def execute(check, root, log_path, test=''):
    """(status, detail, exit code) of one check."""
    before = junit_files(root, check.get('junit'))
    app = None
    with log_path.open('wb') as log:
        try:
            if check.get('app'):
                with log_path.with_name(log_path.stem + '-app.log').open('wb') as app_log:
                    app = start_app(check['app'], root, app_log)
            args = command(check['run'], test)
            if os.environ.get('GITHUB_ACTIONS') == 'true':
                args += check.get('github_args', [])
            log.write(('$ ' + ' '.join(args) + '\n').encode())
            log.flush()
            process = start(args, root, log, check.get('env'))
            try:
                code = process.wait(check.get('timeout', 1800))
            except subprocess.TimeoutExpired:
                return NOT_RUN, f'{check.get("timeout", 1800)} 秒で終わらなかった', None
            finally:
                if process.poll() is None:
                    stop(process)
        except FileNotFoundError as error:
            return NOT_RUN, f'コマンドがない：{error}', None
        except (OSError, VerifyError) as error:
            return NOT_RUN, str(error), None
        finally:
            if app:
                stop(app)
    detail = ''
    if check.get('junit'):
        ran, skipped, failures = junit_cases(root, check['junit'], before)
        detail = f'テスト {ran} 件を実行' + (f'、スキップ {skipped} 件' if skipped else '') + (f'、失敗 {len(failures)} 件' if failures else '')
        if failures:
            return FAILED, detail + '\n' + '\n'.join(failures[:10]) + (f'\nほか {len(failures) - 10} 件' if len(failures) > 10 else ''), code
        if code == 0 and ran == 0:
            return NOT_RUN, detail + '（1 件も動いていないため、合格にしない）', code
    if code == 0:
        nothing = re.search(check['nothing_to_check'], decode(log_path.read_bytes())) if check.get('nothing_to_check') else None
        return (NOT_NEEDED, f'対象がない：{nothing.group()}', code) if nothing else (PASSED, detail, code)
    if code in check.get('incomplete_codes', []):
        return NOT_RUN, '検査が完了しなかった（設定の誤りなど）', code
    return FAILED, '終了コード ' + str(code), code


def tail(path, lines=25):
    if not path.is_file():
        return ''
    text = [re.sub(r'\x1b\[[\d;]*m', '', line).rstrip() for line in decode(path.read_bytes()).splitlines()]
    return '\n'.join(line for line in text if line)[-4000:] if len(text) <= lines else '\n'.join([x for x in text if x][-lines:])[-4000:]


# --- result ----------------------------------------------------------------

def select(check, changed, args):
    """None when the check should run, else (status, reason)."""
    if changed is not None:
        patterns = [glob_regex(p) for p in check['when']]
        if not any(p.fullmatch(name) for p in patterns for name in changed):
            return NOT_NEEDED, '変更したファイルに関係しない'
    if check['id'] in args.excluded:
        return NOT_RUN, '--except で除外した'
    if args.only and check['id'] not in args.only:
        return NOT_RUN, '--only で対象にしなかった'
    if args.quick and not check.get('quick'):
        return NOT_RUN, '--quick のため省略した'
    if check['run'] is None:
        return NOT_RUN, f'未設定：{check.get("todo", "config/verify.json の run を設定する")}'
    return None


def overall(results, excluded=()):
    counted = [r for r in results if r['id'] not in excluded]
    if any(r['status'] == FAILED for r in results):
        return FAILED, 1
    if any(r['status'] == NOT_RUN for r in counted):
        return '未完了', 2
    if not any(r['status'] == PASSED for r in counted):
        return '未完了', 2
    return PASSED, 0


def summary(data):
    left = [r for r in data['results'] if r['status'] == NOT_RUN]
    lines = ['# 検証結果', '', f'**判定：{data["verdict"]}**' + (f'（未実行 {len(left)} 件）' if left else ''), '',
             f'- 実行日時：{data["finished"]}', f'- コミット：{data["commit"] or "なし"}' + ('（未コミットの変更を含む）' if data['dirty'] else ''),
             f'- 内容の識別子：{data["tree"] or "取得できない"}', f'- 対象：{data["scope"]}', '',
             '| 検査 | 結果 | 内容 | 時間 | ログ |', '|---|---|---|---|---|']
    for row in data['results']:
        detail = row['detail'].replace('|', r'\|').replace('\n', '<br>')
        log = f'`{row["log"]}`' if row['log'] else ''
        lines.append(f'| {row["name"]}（{row["id"]}） | {MARKS[row["status"]]} {row["status"]} | {detail} | '
                     f'{row["seconds"]}s | {log} |')
    lines += ['', '生成物：`python scripts/verify.py`。手で編集しない。コードを変えた後は無効になる（`--status` で確認する）。', '']
    return '\n'.join(lines)


def status(root):
    path = root / 'target/verify/result.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        print('検証結果がありません。python scripts/verify.py を実行してください。')
        return 2
    print(f'判定：{data["verdict"]}（{data["finished"]}、{data["scope"]}）')
    for row in data['results']:
        if row['status'] in (FAILED, NOT_RUN):
            print(f'  {row["status"]}：{row["name"]}（{row["id"]}）{row["detail"].splitlines()[0] if row["detail"] else ""}')
    if not data['tree'] or data['tree'] != fingerprint(root):
        print('この結果は今のコードに対するものではありません。python scripts/verify.py を実行し直してください。')
        return 2
    print('今のコードに対する結果です。')
    return data['exit']


def run_single_test(config, root, name):
    spec = config.get('single_test')
    if not spec:
        raise VerifyError('config/verify.json に single_test がありません')
    if not TEST_NAME.fullmatch(name):
        raise VerifyError(f'テスト名は クラス または クラス#メソッド で指定する：{name}')
    out = root / 'target/verify'
    out.mkdir(parents=True, exist_ok=True)
    log = out / 'single-test.log'
    result, detail, _code = execute({'timeout': 900, **spec}, root, log, name)
    print(f'{result}：{name}（{detail}）')
    if result != PASSED:
        print(tail(log))
    print(f'ログ：{log.relative_to(root).as_posix()}')
    return {PASSED: 0, FAILED: 1}.get(result, 2)


def verify(config, root, args):
    ids = [c['id'] for c in config['checks']]
    wrong = [i for i in (*args.only, *args.excluded) if i not in ids]
    if wrong:
        raise VerifyError(f'検査の id が違います：{"、".join(wrong)}（{"、".join(ids)} から選ぶ）')
    changed, scope = None, 'すべてのファイル（--all）'
    if not args.all:
        base, ref = find_base(root, args.base or config.get('base'))
        if base:
            changed = changed_files(root, base)
            scope = f'{ref}（{base[:10]}）から変更した {len(changed)} ファイル'
            if not changed:
                raise VerifyError(f'{scope}。変更がないため検証していません（すべて検証する場合は --all）')
        else:
            scope = 'すべてのファイル（比較元のブランチが見つからないため）'
    out = root / 'target/verify'
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob('*.log'), out / 'result.json', out / 'summary.md']:
        old.unlink(missing_ok=True)
    print(f'対象：{scope}')
    tree = fingerprint(root)
    results = []
    for check in config['checks']:
        began = time.monotonic()
        skipped = select(check, changed, args)
        needed = next((r for r in results if r['id'] == check.get('needs')), None)
        # A test record is also wanted when tests failed, but not when the build stopped before running any.
        if not skipped and needed and not (needed['status'] == PASSED or needed['status'] == FAILED and 'テスト' in needed['detail']):
            skipped = (NOT_RUN, f'先に必要な検査（{needed["name"]}）が{needed["status"]}のため')
        log = out / f'{check["id"]}.log'
        if skipped:
            (state, detail), code = skipped, None
        else:
            print(f'… {check["name"]}', flush=True)
            state, detail, code = execute(check, root, log)
        results.append({'id': check['id'], 'name': check['name'], 'status': state, 'detail': detail, 'exit': code,
                        'seconds': round(time.monotonic() - began, 1), 'log': log.relative_to(root).as_posix() if log.is_file() else None})
        if state != NOT_NEEDED:
            print(f'{MARKS[state]} {state}：{check["name"]}（{check["id"]}）' + (f' {detail}' if detail else ''), flush=True)
        if state == FAILED or state == NOT_RUN and code is not None:
            print('\n'.join(f'    {line}' if not line.startswith('::') else line for line in tail(log).splitlines()))
    verdict, code = overall(results, args.excluded)
    after = fingerprint(root)
    if tree != after:
        verdict, code = (verdict, code) if code == 1 else ('未完了', 2)
        print('⚠️ 検証中にファイルが変わったため、この結果は使えません。もう一度実行してください'
              '（検査が生成したファイルなら .gitignore に追加する）。')
    head = git(root, 'rev-parse', 'HEAD')
    data = {'verdict': verdict, 'exit': code, 'finished': datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %z'),
            'commit': head.strip()[:10] if head else None, 'dirty': bool((git(root, 'status', '--porcelain') or '').strip()),
            'tree': tree if tree == after else None, 'scope': scope, 'changed': changed, 'results': results}
    (out / 'result.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    text = summary(data)
    (out / 'summary.md').write_text(text, encoding='utf-8')
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as step:
            step.write(text)
    left = [r['name'] for r in results if r['status'] == NOT_RUN]
    print(f'判定：{verdict}' + (f'（未実行：{"、".join(left)}）' if left else '') + '　証跡：target/verify/summary.md')
    return code


def main():
    parser = argparse.ArgumentParser(description='変更内容に合う検査を実行し、結果と証跡を残す')
    def names(text):
        return [t for t in text.split(',') if t]

    parser.add_argument('--all', action='store_true', help='変更に関係なくすべて実行する')
    parser.add_argument('--quick', action='store_true', help='短時間で終わる検査だけを実行する')
    parser.add_argument('--only', type=names, default=[], metavar='ID,ID')
    parser.add_argument('--except', dest='excluded', type=names, default=[], metavar='ID,ID', help='実行しない検査（未実行と表示する）')
    parser.add_argument('--base', help='比較元のブランチまたはコミット')
    parser.add_argument('--test', metavar='CLASS#METHOD', help='テストを 1 つだけ実行する')
    parser.add_argument('--status', action='store_true', help='最後の結果が今のコードに対するものかを確認する')
    args = parser.parse_args()
    try:
        if args.status:
            return status(ROOT)
        config = load_config(ROOT)
        return run_single_test(config, ROOT, args.test) if args.test else verify(config, ROOT, args)
    except VerifyError as error:
        print(f'検証できません：{error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    sys.exit(main())
