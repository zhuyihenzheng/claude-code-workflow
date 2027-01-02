#!/usr/bin/env python3
"""MyBatis の Mapper インターフェースと XML の食い違いを、アプリケーションを動かさずに見つける。

    python scripts/mybatis_check.py

起動時や実行時まで分からない次の誤りを報告する：
  - XML の SQL に対応するメソッドがない、メソッドに対応する SQL がない、同じ id が 2 つある
  - <include> の refid、resultMap の参照先がない
  - resultMap の property、#{…}、<if test="…"> の項目名が、渡すクラスや @Param にない（フォームの項目名の書き違いなど）
型がプロジェクトの外にある場合や Map の場合は、項目名を確認できないため対象外とする（件数を最後に表示する）。
終了コード：0 = 食い違いなし（Mapper がない場合を含む）、1 = 食い違いあり、2 = 検査できていない。標準ライブラリのみ（Python 3.9+）。
"""
import argparse
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_index as pi  # noqa: E402

STATEMENTS = {'select', 'insert', 'update', 'delete'}
OGNL_WORDS = {'null', 'true', 'false', 'and', 'or', 'not', 'in', 'eq', 'neq', 'lt', 'lte', 'gt', 'gte', 'new', 'instanceof', 'size',
              'empty', 'bor', 'xor', 'band', 'shl', 'shr', 'ushr'}
IMPLICIT = {'_parameter', '_databaseId', 'list', 'collection', 'array', 'arg0'}


class Checker:
    def __init__(self, root):
        self.index = pi.ProjectIndex(root)
        self.problems, self.unchecked = [], 0

    def report(self, place, text):
        if (place, text) not in self.problems:
            self.problems.append((place, text))

    def interface(self, namespace):
        package, _, name = namespace.rpartition('.')
        types = self.index.types.get(name, [])
        return next((t for t in types if t.package == package), None), types

    def run(self):
        seen = {}
        for (namespace, sql_id), group in self.index.statements.items():
            for statement in group:
                key = (namespace, sql_id, statement.tag == 'sql', statement.attribute('databaseId'))
                if key in seen:
                    self.report(statement.place, f'{statement.label} が 2 回定義されている（もう 1 つは {seen[key].place}）')
                seen.setdefault(key, statement)
                self.references(statement)
        for source, namespace in self.index.mapper_files:
            self.pair(source, namespace)
        for java_type in self.index.all_types():
            if not java_type.source.is_test:
                self.methods(java_type)
        for result_map in self.index.result_maps.values():
            self.result_map(result_map)
        return sorted(self.problems)

    def pair(self, source, namespace):
        found, same_name = self.interface(namespace)
        if found is None and same_name:
            self.report(source.at(source.text.find('<mapper')), f'namespace {namespace} のインターフェースがない'
                        f'（{same_name[0].package}.{same_name[0].name} の間違いではないか）')
        if found is None or found.kind != 'interface':
            return
        for (owner, sql_id), group in self.index.statements.items():
            for statement in group:
                if owner == namespace and statement.tag in STATEMENTS and not hasattr(statement, 'annotated') \
                        and '!' not in sql_id and not self.index.methods_named(found, sql_id):
                    self.report(statement.place, f'{statement.label} に対応するメソッドが {found.name} にない')

    def methods(self, java_type):
        namespace = f'{java_type.package}.{java_type.name}'
        mapped = any(n == namespace for _s, n in self.index.mapper_files)
        annotation = re.search(r'@Mapper\b', java_type.source.structure[java_type.start:java_type.body])
        if java_type.kind != 'interface' or not mapped and not annotation and not any(k[0] == namespace for k in self.index.statements):
            return
        for method in java_type.methods:
            statements = [s for s in self.index.statements.get((namespace, method.name), []) if s.tag in STATEMENTS]
            if method.end != method.body or re.search(r'@\w+Provider\b', method.header):  # default/static method, or SQL built in Java
                continue
            if not statements:
                self.report(method.place, f'{java_type.name}.{method.name} に対応する SQL がない')
            for statement in statements:
                self.parameters(method, statement)

    def references(self, statement):
        for ref in statement.includes:
            if '$' not in ref and not any(s.tag == 'sql' for s in self.index.statements.get(self.index.resolve(statement, ref), [])):
                self.report(statement.place, f'{statement.label} の <include refid="{ref}"> の参照先がない')
        for ref in re.split(r'\s*,\s*', statement.attribute('resultMap') or ''):
            if ref and self.index.resolve(statement, ref) not in self.index.result_maps:
                self.report(statement.place, f'{statement.label} の resultMap="{ref}" の参照先がない')

    # --- names ------------------------------------------------------------

    def properties(self, name, source=None):
        """Property names of a project class, or None when they cannot be known."""
        types = self.index.find_types((name or '').split('.')[-1], source)
        if len(types) != 1 or types[0].kind in ('interface', 'enum'):
            return None
        java_type = types[0]
        if any(not self.index.find_types(p, java_type.source) for p in java_type.parents if p != 'Serializable'
               and java_type.kind == 'class' and re.search(r'\bextends\s+[\w.]*\b' + p + r'\b', java_type.header)):
            return None  # Inherits from a library class.
        names, queue = {}, [java_type]
        while queue:
            current = queue.pop()
            names.update({k: v for k, v in current.fields.items() if k not in names})
            for method in current.methods:
                accessor = re.fullmatch(r'(get|is|set)([A-Z]\w*)', method.name)
                if accessor:
                    prop = accessor.group(2)[0].lower() + accessor.group(2)[1:]
                    names.setdefault(prop, method.returns if accessor.group(1) != 'set' else next(iter(method.params.values()), ''))
            queue += [t for p in current.parents for t in self.index.find_types(p, current.source)]
        return names

    def path_error(self, type_name, path, source):
        """The first segment that does not exist, or None."""
        for segment in path.split('.'):
            segment = re.sub(r'\[.*', '', segment)
            names = self.properties(type_name, source)
            if names is None:
                self.unchecked += 1
                return None
            if segment not in names:
                return f'{type_name.split(".")[-1]} に項目 {segment} がない'
            type_name = names[segment]
        return None

    def parameters(self, method, statement):
        """Names used by the SQL against the method's parameters."""
        named = re.findall(r'@Param\s*\(\s*(?:value\s*=\s*)?"([^"]+)"\s*\)\s*(?:final\s+)?([\w.]+)', method.arguments)
        roots = dict(named)
        params = {n: t for n, t in method.params.items() if t not in ('RowBounds', 'ResultHandler')}
        single = None
        if not named and len(params) == 1:
            single = next(iter(params.values()))
            if self.properties(single, method.owner.source) is None:
                self.unchecked += 1  # A simple value accepts any name; a Map or an outside class cannot be checked.
                return
        elif not named:
            roots = dict(params)
        for part in self.index.expanded(statement):
            if part.tag == 'resultMap':
                continue
            text = part.text
            local = set(re.findall(r'\b(?:item|index)\s*=\s*["\'](\w+)', text)) | set(re.findall(r'<bind\b[^>]*\bname\s*=\s*["\'](\w+)', text))
            used = [m.strip() for m in re.findall(r'[#$]\{\s*([\w.\[\]]+)', text)]
            for test in re.findall(r'<(?:if|when)\b[^>]*?\btest\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', text, re.S):
                expression = re.sub(r"'[^']*'|\"[^\"]*\"|&quot;.*?&quot;|&\w+;|@[\w.$]+@\w+", ' ', test[0] or test[1])
                used += [w for w, call in re.findall(r'(?<![\w.#@$])([A-Za-z_][\w.]*)(\s*\()?', expression)
                         if w.split('.')[0] not in OGNL_WORDS and not (call and '.' not in w)]
            used += re.findall(r'<foreach\b[^>]*\bcollection\s*=\s*["\']([\w.]+)', text)
            for name in used:
                name = re.sub(r'\.(?:size|length|isEmpty|empty|trim|equals|contains|toString|name)$', '', name)
                first, _, rest = name.partition('.')
                if first in local or first in IMPLICIT or re.fullmatch(r'param\d+', first):
                    continue
                if single:
                    error = self.path_error(single, name, method.owner.source)
                elif first not in roots:
                    error = f'引数に {first} がない（{"、".join(roots) or "引数なし"}）'
                else:
                    error = self.path_error(roots[first], rest, method.owner.source) if rest else None
                if error:
                    self.report(part.place, f'{method.owner.name}.{method.name} の SQL が使う「{name}」：{error}')

    def result_map(self, result_map):
        text = re.sub(r'<(association|collection|case)\b.*?</\1\s*>', ' ', result_map.text, flags=re.S)
        for prop in re.findall(r'<(?:id|result)\b[^>]*\bproperty\s*=\s*["\']([\w.]+)', text):
            error = self.path_error(result_map.attribute('type') or '', prop, None)
            if error:
                self.report(result_map.place, f'resultMap {result_map.name} の property="{prop}"：{error}')


def main():
    parser = argparse.ArgumentParser(description='MyBatis の Mapper と XML の食い違いを検出する')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args()
    checker = Checker(args.root.resolve())
    unread = [f for f, _reason in checker.index.unread if f.endswith(('.xml', '.java'))]
    if unread:
        print(f'読めないファイルがあるため検査できません：{"、".join(unread)}', file=sys.stderr)
        return 2
    problems = checker.run()
    for place, text in problems:
        print(f'{place}：{text}')
    count = sum(len(group) for group in checker.index.statements.values())
    note = f'、型が分からず項目名を確認していない箇所 {checker.unchecked}' if checker.unchecked else ''
    print(f'mybatis: {"NG " + str(len(problems)) + " 件" if problems else "OK"}（SQL {count} 件{note}）')
    return 1 if problems else 0


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    sys.exit(main())
