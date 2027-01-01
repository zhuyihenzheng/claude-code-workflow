#!/usr/bin/env python3
"""改修記録：影響調査で挙がった箇所すべてに判断を残し、漏れを機械で見つける。別の人や別の AI ツールへの引き継ぎにも使う。

  python scripts/change_record.py new 注文日範囲 --target t_order.order_date --target order/search   記録を作る
  python scripts/change_record.py update 注文日範囲     調査し直して、増えた箇所を「未判断」で足す（書いた判断は残す）
  python scripts/change_record.py check                 判断の漏れを調べる（verify.py からも実行される）
  python scripts/change_record.py close 注文日範囲      漏れがなければ状態を「完了」にする

記録は docs/changes/<名前>.md。「判断」は 変更する／変更不要／未判断、「変更不要」には理由を書く。
「調べきれなかった箇所」は、確かめた方法と結果を「確認結果」に書く。
終了コード：0 = 漏れなし（記録がない場合を含む）、1 = 漏れがある、2 = 検査できていない。標準ライブラリのみ（Python 3.9+）。
"""
import argparse
import datetime
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import impact  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FOLDER = 'docs/changes'
OPEN, CLOSED = '作業中', '完了'
DECISIONS = ('変更する', '変更不要', '未判断')
LEVELS = ('普通', '高')
PLACES, UNRESOLVED = '## 影響箇所と判断', '## 調べきれなかった箇所'
EMPTY = {'', '-', '未確認', '未記入'}


class RecordError(Exception):
    pass


def cells(line):
    line = re.sub(r'(?<!\\)\|$', '', line.strip()[1:])
    return [c.strip().replace(r'\|', '|') for c in re.split(r'(?<!\\)\|', line)]


def table(text, heading):
    """Rows of the table under a heading, without its two header lines."""
    part = text.split(heading + '\n', 1)[1].split('\n## ', 1)[0] if heading + '\n' in text else ''
    return [cells(line) for line in part.splitlines() if line.startswith('|')][2:]


def field(text, name):
    match = re.search(r'^- ' + name + r'：(.*)$', text, re.M)
    return match.group(1).strip() if match else ''


def investigate(root, targets):
    """({file: how it is related}, {(file, reason)}) over all targets."""
    places, unresolved = {}, []
    for target in targets:
        try:
            result = impact.investigate(root, target)
        except impact.NotFound as error:
            raise RecordError(f'対象が見つかりません：{error}。改修で名前を変えた場合は記録の「- 対象：」を新しい名前に直し、'
                              '削除した場合は対象の後ろに「（削除済み）」と書く') from None
        except ValueError as error:
            raise RecordError(str(error)) from None
        for section, title, _columns in impact.SECTIONS:
            for row in result['found'][section]:
                path = re.sub(r':\d+$', '', row['place'])
                if section != 'uses' and not path.startswith(FOLDER + '/'):  # 「uses」 is what the target depends on.
                    places.setdefault(path, {}).setdefault(title, row['name'])
        for row in result['unresolved']:
            key = (re.sub(r':\d+$', '', row['place']), row['reason'])
            if key not in unresolved:
                unresolved.append(key)
    return {path: '、'.join(f'{title}（{name}）' for title, name in found.items()) for path, found in places.items()}, unresolved


def escape(text):
    return text.replace('|', r'\|').replace('\n', ' ')


def place_rows(places, old):
    lines = ['| 箇所 | 関係 | 判断 | 理由 |', '|---|---|---|---|']
    for path, how in places.items():
        decision, reason = old.get(path, ('未判断', ''))
        lines.append(f'| `{path}` | {escape(how)} | {decision} | {escape(reason)} |')
    return lines


def unresolved_rows(unresolved, old):
    lines = ['| 箇所 | 調べきれない理由 | 確認結果 |', '|---|---|---|']
    return lines + [f'| `{path}` | {escape(reason)} | {escape(old.get((path, reason), "未確認"))} |' for path, reason in unresolved]


def decisions(text):
    places = {row[0].strip('`'): (row[2], row[3]) for row in table(text, PLACES) if len(row) == 4}
    unresolved = {(row[0].strip('`'), row[1]): row[2] for row in table(text, UNRESOLVED) if len(row) == 3}
    return places, unresolved


def create(root, path, targets):
    if path.exists():
        raise RecordError(f'{path.name} はすでにあります。調査し直す場合は update を使ってください')
    places, unresolved = investigate(root, targets)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join([
        f'# 改修記録：{path.stem}', '', f'- 状態：{OPEN}', '- 段階：未記入（普通／高。基準は `legacy-change` skill）',
        f'- 対象：{"、".join(f"`{t}`" for t in targets)}', f'- 作成日：{datetime.date.today().isoformat()}',
        '- 承認：未記入（段階が「高」の場合、計画を承認した人）', '- 第二レビュー：未記入（段階が「高」の場合、実装とは別の AI ツールと結果）', '',
        '## 依頼と変更点', '', '<!-- 依頼の原文、設計書のどの項目が何から何に変わるか -->', '',
        PLACES, '', *place_rows(places, {}), '', UNRESOLVED, '', *unresolved_rows(unresolved, {}), '',
        '## 次にすること', '', '<!-- 途中で引き継ぐ場合に、終わったこと、残っていること、分かった注意点を書く -->', '']), encoding='utf-8')
    return len(places), len(unresolved)


def targets_of(text):
    found = re.findall(r'`([^`]+)`(（削除済み）)?', field(text, '対象'))
    if not found:
        raise RecordError('「- 対象：」に調査の対象がありません')
    return [name for name, removed in found if not removed]


def update(root, path):
    text = path.read_text(encoding='utf-8')
    places, unresolved = investigate(root, targets_of(text))
    old_places, old_unresolved = decisions(text)
    for known in old_places:  # A decision stays even when the change removed the connection.
        places.setdefault(known, next(row[1] for row in table(text, PLACES) if row[0].strip('`') == known))
    for heading, rows in ((PLACES, place_rows(places, old_places)), (UNRESOLVED, unresolved_rows(unresolved, old_unresolved))):
        if heading + '\n' not in text:
            raise RecordError(f'見出し「{heading}」がありません')
        before, after = text.split(heading + '\n', 1)
        rest = after.split('\n## ', 1)
        text = before + heading + '\n\n' + '\n'.join(rows) + '\n' + ('\n## ' + rest[1] if len(rest) > 1 else '')
    path.write_text(text, encoding='utf-8')
    return len([p for p in places if p not in old_places]), len([u for u in unresolved if u not in old_unresolved])


def problems(root, path):
    text = path.read_text(encoding='utf-8')
    places, unresolved = decisions(text)
    found = []
    level = field(text, '段階')
    if level not in LEVELS:
        found.append('段階が「普通」でも「高」でもない')
    for name in ('承認', '第二レビュー') if level == '高' else ():
        value = field(text, name)
        if not value or value.startswith('未記入'):
            found.append(f'段階が「高」なのに、{name}が書かれていない')
    found += [f'表の列の数が合わない行がある：{" | ".join(row)[:80]}' for heading, size in ((PLACES, 4), (UNRESOLVED, 3))
              for row in table(text, heading) if len(row) != size]
    if not places:
        found.append(f'「{PLACES}」の表がない')
    for place, (decision, reason) in places.items():
        if decision not in DECISIONS:
            found.append(f'{place}：判断が正しくない（{decision}）')
        elif decision == '未判断':
            found.append(f'{place}：未判断')
        elif decision == '変更不要' and reason in EMPTY:
            found.append(f'{place}：「変更不要」の理由がない')
    found += [f'{place}：{reason} → 確認結果がない' for (place, reason), result in unresolved.items() if result in EMPTY]
    if field(text, '状態') != CLOSED:  # Later changes move the code on, so a finished record is not investigated again.
        now, now_unresolved = investigate(root, targets_of(text))
        found += [f'{place}：記録にない影響箇所（{how}）' for place, how in now.items() if place not in places]
        found += [f'{place}：記録にない、調べきれなかった箇所（{reason}）' for place, reason in now_unresolved if (place, reason) not in unresolved]
    return found


def check(root, paths):
    bad = 0
    for path in paths:
        try:
            found = problems(root, path)
        except RecordError as error:
            raise RecordError(f'{path.relative_to(root).as_posix()}：{error}') from None
        for problem in found:
            print(f'{path.relative_to(root).as_posix()}：{problem}')
        bad += len(found)
    if not paths:
        print('change_record: 改修記録はありません')
    else:
        print(f'change_record: {f"NG {bad} 件（漏れた箇所は update で追加できる）" if bad else "OK"}（{len(paths)} 件の記録）')
    return 1 if bad else 0


def main():
    parser = argparse.ArgumentParser(description='影響箇所への判断を記録し、漏れを検出する')
    parser.add_argument('command', choices=('new', 'update', 'check', 'close'))
    parser.add_argument('name', nargs='?', help='記録の名前（docs/changes/<名前>.md）')
    parser.add_argument('--target', action='append', default=[], help='影響調査の対象（impact.py と同じ書き方。複数指定できる）')
    args = parser.parse_args()
    folder = ROOT / FOLDER
    if args.name and not re.fullmatch(r'[\w-]+', args.name):
        parser.error('名前に使えるのは、文字、数字、_、- だけです')
    if args.command != 'check' and not args.name:
        parser.error('記録の名前を指定してください')
    if (args.command == 'new') != bool(args.target):
        parser.error('--target は new のときに 1 つ以上指定してください')
    path = folder / f'{args.name}.md'
    try:
        if args.command == 'new':
            places, unresolved = create(ROOT, path, args.target)
            print(f'作成しました：{FOLDER}/{path.name}（影響箇所 {places} ファイル、調べきれなかった箇所 {unresolved} 件）')
            return 0
        if args.name and not path.is_file():
            raise RecordError(f'{FOLDER}/{path.name} がありません')
        if args.command == 'update':
            places, unresolved = update(ROOT, path)
            print(f'更新しました：増えた影響箇所 {places} ファイル、増えた調べきれなかった箇所 {unresolved} 件')
            return 0
        paths = [path] if args.name else sorted(p for p in folder.glob('*.md') if p.name != 'README.md')
        code = check(ROOT, paths)
        if args.command == 'close' and code == 0:
            path.write_text(re.sub(r'^- 状態：.*$', f'- 状態：{CLOSED}', path.read_text(encoding='utf-8'), count=1, flags=re.M), encoding='utf-8')
            print(f'状態を「{CLOSED}」にしました')
        return code
    except (RecordError, OSError, UnicodeDecodeError) as error:
        print(f'検査できません：{error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    sys.exit(main())
