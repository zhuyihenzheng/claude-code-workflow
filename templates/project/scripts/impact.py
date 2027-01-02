#!/usr/bin/env python3
"""影響調査：表・列・SQL ID・クラス・画面から、関係する画面、Controller、Service、Mapper、SQL、テスト、設計書を挙げる。

使い方：
  python scripts/impact.py t_order.order_date          表.列（t_order だけなら表、order_date だけなら列）
  python scripts/impact.py OrderMapper.search          SQL ID
  python scripts/impact.py OrderSearchForm             クラス（クラス.メソッドも可）
  python scripts/impact.py order/search                画面（テンプレート名、ファイル、/orders のような URL）
  --table / --column / --sql / --class / --screen で種類を指定、--save で target/impact/ に保存、--json で機械用の出力。

文字列の解析なので、実行時に決まる SQL や呼び出しは追えない。追えなかった箇所は「調べきれなかった箇所」に挙げる。
終了コード：0 = 調査結果を出した、2 = 対象が見つからない・指定が曖昧（「影響なし」ではない）。標準ライブラリのみ（Python 3.9+）。
"""
import argparse
import difflib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_index as pi  # noqa: E402

KINDS = ('table', 'column', 'sql', 'class', 'screen')
LABELS = {'table': '表', 'column': '列', 'sql': 'SQL', 'class': 'クラス', 'screen': '画面'}
MANY_SCREENS = 10
OWN_FILES = {'scripts/impact.py', 'scripts/change_record.py', 'config/guard/rules.json'}  # They contain example names.
TABLE_POSITION = r'\b(?:from|join|into|update|table)\s+'
SECTIONS = (('screens', '画面・入口', ('画面・入口', '場所', '経路・理由')), ('java', 'Java の処理', ('クラス・メソッド', '場所', '経路・理由')),
            ('sql', 'SQL', ('SQL ID', '場所', '理由')), ('db', 'データベース定義・SQL ファイル', ('対象', '場所', '理由')),
            ('items', '項目を使っている箇所', ('項目', '場所', '種類')), ('tests', 'テスト', ('テスト', '場所', '理由')),
            ('docs', '設計書・資料', ('ファイル', '場所', '一致した語')), ('uses', '対象が使っているもの（参照先）', ('対象', '場所', '種類')),
            ('others', '上記以外で名前が出てくる箇所', ('名前', '場所', '種類')))


class NotFound(Exception):
    pass


def camel(name):
    parts = name.lower().split('_')
    return parts[0] + ''.join(p.capitalize() for p in parts[1:])


def tables_in(text):
    return {m.group(1).split('.')[-1].strip('"`[]') for m in re.finditer(
        r'\b(?:from|join|into|update)\s+([A-Za-z_"`\[][\w."`\]]*)', text, re.I)} - {'set', 'select'}


class Impact:
    def __init__(self, index):
        self.index = index
        self.rows = {key: [] for key, _title, _head in SECTIONS}
        self.unresolved, self._seen = [], set()
        self.reached = {}          # (type, method) -> (Method, earlier key, reason)
        self.names = []            # names to look for in documents and in the rest of the project
        self.props = []            # Java/画面 property names of a column
        self.templates = {}        # template name -> reason
        self.hit_statements = []

    def add(self, section, name, place, reason):
        if (section, name, place) not in self._seen:
            self._seen.add((section, name, place))
            self.rows[section].append({'name': name, 'place': place, 'reason': reason})

    def fold(self, section):
        """One row per name and file: dozens of INSERT lines or uses in one file must not hide the other files."""
        groups = {}
        for row in self.rows[section]:
            groups.setdefault((row['name'], row['place'].rpartition(':')[0]), []).append(row)
        self.rows[section] = []
        for rows in groups.values():
            lines = [r['place'].rpartition(':')[2] for r in rows]
            more = f'（{len(lines)} か所：{"、".join(lines[:10])}{" …" if len(lines) > 10 else ""} 行目）' if len(lines) > 1 else ''
            self.rows[section].append({**rows[0], 'reason': rows[0]['reason'] + more})

    def doubt(self, place, reason):
        if (place, reason) not in self._seen:
            self._seen.add((place, reason))
            self.unresolved.append({'place': place, 'reason': reason})

    # --- finding the target ---------------------------------------------

    def known_tables(self):
        found = {}
        for obj in self.index.db:
            made = re.match(r'create\s+(?:\w+\s+)*?table\s+(?:if\s+not\s+exists\s+)?([\w."`]+)', obj.text, re.I)
            for name in ([made.group(1)] if made else []) + ([obj.name] if obj.kind == 'view' else []) + list(tables_in(obj.text)):
                found[name.split('.')[-1].strip('"`').lower()] = name
        for statements in self.index.statements.values():
            for statement in statements:
                found.update({t.lower(): t for t in tables_in(statement.text)})
        for source in self.index.java:
            for _start, _end, value in source.strings:
                if re.search(r'\b(?:select|insert|update|delete)\b', value, re.I):
                    found.update({t.lower(): t for t in tables_in(value)})
        return found

    def find_statements(self, name):
        owner, _, sql_id = name.rpartition('.')
        return [s for (namespace, key), statements in self.index.statements.items() for s in statements
                if key == sql_id and (not owner or namespace == owner or namespace.split('.')[-1] == owner)]

    def find_methods(self, name):
        """(types, methods) for Class, package.Class, Class.method or Class#method."""
        name = name.replace('#', '.')
        for type_name, method in ((name, None), name.rpartition('.')[::2]):
            package, _, simple = type_name.rpartition('.')
            types = [t for t in self.index.types.get(simple, []) if not package or t.package == package]
            if types and method is None:
                return types, []
            methods = [m for t in types for m in t.methods if m.name == method]
            if methods:
                return types, methods
        return [], []

    def find_screen(self, name):
        """Template names for a template, a file path or a URL."""
        if name in self.index.templates:
            return [name]
        by_path = pi.template_name(name.replace('\\', '/'))
        if by_path in self.index.templates:
            return [by_path]
        if name.startswith('/'):
            return sorted({t for m, _t, _u in self.controllers() for t in self.views(m)
                           if any(re.fullmatch(self._url_pattern(u), name) for u in self.urls(m))})
        return [t for t in self.index.templates if t.split('/')[-1] == name]

    def detect(self, name):
        plain = name.replace('\\', '/')
        if plain in self.index.files:
            source = self.index.files[plain]
            for mapper, namespace in self.index.mapper_files:
                if mapper is source:
                    return 'class', namespace
            if isinstance(source, pi.JavaFile) and source.types:
                return 'class', f'{source.package}.{source.types[0].name}'.lstrip('.')
        tables = self.known_tables()
        owner, _, last = name.rpartition('.')
        found = []
        if '/' in name or name in self.index.templates:
            return 'screen', name
        if last.lower() in tables:
            found.append(('table', name))
        if owner and owner.split('.')[-1].lower() in tables:
            found.append(('column', name))
        if self.find_statements(name):
            found.append(('sql', name))
        elif self.find_methods(name)[0]:
            found.append(('class', name))
        if not found and self.find_screen(name):
            found.append(('screen', name))
        if not found and not owner and any(pi.word(name).search(o.text) for o in self.index.db):
            found.append(('column', name))
        if not found:
            raise NotFound(name)
        if len(found) > 1:
            options = '、'.join(f'--{kind}（{LABELS[kind]}）' for kind, _ in found)
            raise ValueError(f'「{name}」は複数の種類に当てはまります。{options} のどれかを付けてください。')
        return found[0]

    def suggestions(self, name):
        known = set(self.known_tables()) | set(self.index.types) | set(self.index.templates)
        known |= {s.label for statements in self.index.statements.values() for s in statements}
        return difflib.get_close_matches(name, sorted(known), 5, 0.5)

    # --- walking the project --------------------------------------------

    def reach(self, method, reason, earlier=None):
        """Mark a method and everything that calls it, directly or through an interface."""
        queue = [(method, reason, earlier)]
        while queue:
            current, why, before = queue.pop(0)
            if current.key in self.reached:
                continue
            self.reached[current.key] = (current, before, why)
            for parent in current.owner.parents:
                for parent_type in self.index.find_types(parent, current.owner.source):
                    queue += [(m, '実装しているインターフェース', current.key) for m in parent_type.methods if m.name == current.name]
            queue += [(caller, f'{at} で呼び出し', current.key) for caller, at in self.index.callers.get(current.key, [])]

    def hit_statement(self, statement, reason):
        if any(s is statement for s in self.hit_statements):
            return
        self.hit_statements.append(statement)
        self.add('sql', statement.label, statement.place, reason)
        namespace, sql_id = statement.namespace, statement.name
        for other_statements in self.index.statements.values():
            for other in other_statements:
                if other is statement:
                    continue
                if statement.key in {self.index.resolve(other, r) for r in other.includes}:
                    self.hit_statement(other, f'{statement.label} を include')
                for part in self.index.expanded(other):
                    for nested in re.findall(r'\bselect\s*=\s*["\']([\w.]+)["\']', part.text):
                        if self.index.resolve(part, nested) == statement.key:
                            self.hit_statement(other, f'{statement.label} を入れ子で実行')
        for java_type in self.index.find_types(namespace.split('.')[-1]):
            methods = [m for m in java_type.methods if m.name == sql_id]
            for method in methods:
                self.reach(method, f'SQL {statement.label}')
            if not methods and statement.tag != 'sql':
                self.doubt(statement.place, f'{java_type.name} に対応するメソッド {sql_id} がない')
        named = re.compile(r'(?:^|\.)' + re.escape(f'{namespace.split(".")[-1]}.{sql_id}') + r'$')
        for source in self.index.java:
            for start, _end, value in source.strings:
                if named.search(value):
                    self._java_string(source, start, f'SQL ID「{value}」を文字列で指定')

    def _java_string(self, source, offset, reason):
        """A Java string with the target's name: start from its method, or from the methods that use its constant."""
        method, owner = source.method_at(offset), source.owner(offset)
        if method and offset > method.body:
            return self.reach(method, reason)
        if not owner:
            return None
        constant = re.search(r'(\w+)\s*=[^;={}]*$', source.structure[owner.body:offset])
        users = [m for m in owner.methods if constant and re.search(r'\b' + constant.group(1) + r'\b', source.structure[m.body:m.end])]
        for user in users or owner.methods:
            self.reach(user, reason)
        self.add('java', owner.name, source.at(offset), reason)
        return None

    # --- targets ---------------------------------------------------------

    def table(self, name, column=None):
        """Everything that names the table (or the column together with the table), also through views."""
        name = name.split('.')[-1] if name else None
        own = [pi.word(n) for n in (name, column) if n]
        derived = []
        self.names = [column] if column else [name]
        for obj in self.index.db:
            if all(p.search(obj.text) for p in own):
                self.add('db', obj.name or ' '.join(obj.text.split()[:3]), obj.place, '定義・SQL に名前がある')
                if obj.kind and obj.kind != 'trigger':
                    derived.append(obj.name)
        for view in derived:  # Grows while views of views are found.
            for obj in self.index.db:
                if pi.word(view).search(obj.text) and obj.name != view:
                    self.add('db', obj.name or ' '.join(obj.text.split()[:3]), obj.place, f'{view} を経由')
                    if obj.kind and obj.kind != 'trigger' and obj.name not in derived:
                        derived.append(obj.name)
        statements = [s for group in self.index.statements.values() for s in group]
        for statement in statements:
            reason = self._sql_reason(self.index.expanded(statement), name, column, derived)
            if reason:
                self.hit_statement(statement, reason)
        for statement in statements:
            self._dynamic_sql(statement, name, column)
        self._java_sql(name, column, derived)
        if column:
            self._properties(column)

    def _sql_reason(self, parts, name, column, derived):
        text = '\n'.join(p.text for p in parts)
        for view in derived:
            if pi.word(view).search(text):
                return f'{view} を経由して参照'
        if name and not pi.word(name).search(text):
            return None
        wanted = pi.word(column or name)
        for part in parts:
            if wanted.search(part.text):
                extra = '' if part is parts[0] else f'（{part.label}、{part.place}）'
                return f'{column or name} を使用{extra}'
        if name and re.search(r'\bselect\s+(?:distinct\s+)?\*|\w\.\*', text, re.I):
            return f'SELECT * で {name} の全列を取得（列名は書かれていない）'
        if name and re.search(r'\binsert\s+into\s+[\w."`]+\s*(?:values|select)\b', text, re.I):
            return f'列を指定しない INSERT で {name} に登録'
        return None

    def _dynamic_sql(self, statement, name, column):
        if any(s is statement for s in self.hit_statements) or '${' not in statement.text:
            return
        if re.search(TABLE_POSITION + r'[\w."`]*\$\{', statement.text, re.I):
            self.doubt(statement.place, f'{statement.label}：表名が ${{}} で実行時に決まる')
        elif column and (not name or pi.word(name).search(statement.text)):
            self.doubt(statement.place, f'{statement.label}：列や条件が ${{}} で実行時に決まる')

    def _java_sql(self, name, column, derived):
        annotated = {(s.source.rel, s.key[1]) for group in self.index.statements.values() for s in group if hasattr(s, 'annotated')}
        patterns = [pi.word(n) for n in (name, column) if n]
        for source in self.index.java:
            groups = {}
            for start, end, value in source.strings:
                method, owner = source.method_at(start), source.owner(start)
                groups.setdefault(method or owner, []).append((start, end, value))
            for scope, strings in groups.items():
                if isinstance(scope, pi.Method) and (source.rel, scope.name) in annotated:
                    continue
                text = '\n'.join(v for _s, _e, v in strings)
                views = [v for v in derived if pi.word(v).search(text)]
                star = column and name and re.search(r'\bselect\s+\*|\w\.\*', text, re.I) and patterns[0].search(text)
                if all(p.search(text) for p in patterns) and (name or pi.word('select|insert|update|delete|where').search(text) or
                                                              re.search(r'\b(?:select|insert|update|delete|where)\b', text, re.I)):
                    hit = next(s for s, _e, v in strings if patterns[-1].search(v))
                    self._java_string(source, hit, f'Java の中の SQL・文字列で {column or name} を使用（{source.at(hit)}）')
                elif views or star:
                    hit = next(s for s, _e, v in strings if views and pi.word(views[0]).search(v) or star and patterns[0].search(v))
                    self._java_string(source, hit, f'Java の中の SQL で {views[0] if views else "SELECT *"} を使用（{source.at(hit)}）')
                for start, end, value in strings:
                    joined = re.search(TABLE_POSITION + r'(?:[\w"`]+\.)?([\w"`]*)$', value, re.I)
                    if joined and re.match(r'\s*(?:\+\s*[^\s"]|\.formatted\b|\)\s*\.append\b)', source.structure[end:]) and (
                            not name or name.lower().startswith(joined.group(1).strip('"`').lower())):
                        self.doubt(source.at(start), f'表名を連結して SQL を組み立てている（"…{" ".join(value.split())[-30:]}" + …）')
                    elif re.search(TABLE_POSITION + r'%s', value, re.I):
                        self.doubt(source.at(start), '表名を書式（%s）で埋め込んで SQL を組み立てている')

    def _properties(self, column):
        """The Java and screen names of a column: resultMap, alias, then the camelCase convention."""
        names = {camel(column)}
        for statement in self.hit_statements:
            for part in self.index.expanded(statement):
                for tag in re.findall(r'<(?:id|result|idArg|arg)\b[^>]*>', part.text):
                    if re.search(r'\bcolumn\s*=\s*["\']' + re.escape(column) + r'["\']', tag, re.I):
                        names |= set(re.findall(r'\bproperty\s*=\s*["\'](\w+)', tag))
                names |= set(re.findall(r'(?<![\w$])' + re.escape(column) + r'\s+as\s+"?(\w+)', part.text, re.I))
        self.props = sorted(n for n in names if n.lower() != column.lower() or '_' not in column)
        for prop in self.props:
            accessor = re.compile(r'\b(?:(?:get|set|is)' + re.escape(prop[0].upper() + prop[1:]) + r'|' + re.escape(prop) + r')\b')
            for source in self.index.java:
                lines = {source.line(m.start()) for m in accessor.finditer(source.structure)}
                for line in sorted(lines):
                    self.add('items', prop, f'{source.rel}:{line}', 'テスト' if source.is_test else 'Java')
            for rel, source in self.index.files.items():
                if isinstance(source, pi.Template) or rel.endswith(('.js', '.mjs', '.ts', '.xml')):
                    text = source.code if isinstance(source, pi.Template) else source.text
                    for match in pi.word(prop).finditer(text):
                        kind = '画面' if isinstance(source, pi.Template) else 'Mapper XML など' if rel.endswith('.xml') else 'JavaScript'
                        self.add('items', prop, source.at(match.start()), kind)

    def java_class(self, name):
        types, methods = self.find_methods(name)
        if not types:
            raise NotFound(name)
        self.names = [t.name for t in types] if not methods else [f'{types[0].name}.{methods[0].name}', f'{types[0].name}#{methods[0].name}']
        for method in methods or [m for t in types for m in t.methods]:
            self.reach(method, '調査対象')
            for child in self.index.descendants(method.owner):
                for override in (m for m in child.methods if m.name == method.name):
                    self.reach(override, f'{method.owner.name} の実装', method.key)
        for java_type in types if not methods else []:
            self.add('java', java_type.name, java_type.place, '調査対象')
            for child in self.index.descendants(java_type):
                self.add('java', child.name, child.place, f'{java_type.name} を継承・実装')
            used = re.compile(r'(?<![\w.])' + java_type.name + r'\b(?!\s*\()|\bnew\s+' + java_type.name + r'\b')
            for source in self.index.java:
                for match in used.finditer(source.structure):
                    method, owner = source.method_at(match.start()), source.owner(match.start())
                    if method and owner and owner.name != java_type.name:
                        self.reach(method, f'{source.at(match.start())} で {java_type.name} を使用')
                    elif owner and owner.name != java_type.name and not source.is_test:
                        self.add('java', owner.name, source.at(match.start()), f'{java_type.name} を使用')
            for group in self.index.statements.values():
                for statement in group:
                    for part in self.index.expanded(statement):
                        if re.search(r'\b(?:parameterType|resultType|ofType|type)\s*=\s*["\'](?:[\w.]+\.)?' + java_type.name + r'["\']',
                                     part.attributes + part.text, re.I):
                            self.hit_statement(statement, f'{java_type.name} を受け取る・返す')
        self._uses([(m.owner.name, m.name) for m in methods or [m for t in types for m in t.methods]])

    def sql(self, name):
        statements = self.find_statements(name)
        if not statements:
            raise NotFound(name)
        self.names = sorted({s.label for s in statements})
        for statement in statements:
            self.hit_statement(statement, '調査対象')
            for part in self.index.expanded(statement)[1:]:
                self.add('uses', part.label, part.place, 'SQL 断片・resultMap')
            self._statement_tables(statement)

    def screen(self, name):
        found = self.find_screen(name)
        methods = [m for m, _t, _u in self.controllers() if any(t in found for t in self.views(m))]
        if name.startswith('/'):
            methods = [m for m, _t, _u in self.controllers() if any(re.fullmatch(self._url_pattern(u), name) for u in self.urls(m))]
        if not found and not methods:
            raise NotFound(name)
        self.names = found or [name]
        targets = set(found) | {t for f in found for t in self.fragments(f)}
        for template in found:
            self.templates.setdefault(template, '調査対象')
            for other in self.index.templates:
                if other not in found and template in self.fragments(other):
                    self.templates.setdefault(other, f'{template} を取り込んでいる')
        for template in targets - set(found):
            self.templates.setdefault(template, '対象の画面が取り込んでいる部品')
            shared = [t for t in self.index.templates if t not in targets and template in self.fragments(t)]
            if len(shared) > MANY_SCREENS:
                self.add('screens', f'共用部品 {template} を使うほかの {len(shared)} 画面', self.index.templates[template].at(0),
                         f'この部品を変える場合に影響（一覧は --screen {template}）')
            for other in shared if len(shared) <= MANY_SCREENS else []:
                self.templates.setdefault(other, f'共用部品 {template} を変える場合に影響')
        for template in found:
            source = self.index.templates[template]
            for match in re.finditer(r'(?:action|href|hx-(?:get|post|put|delete|patch))\s*=\s*"@?\{?([^"]*)"', source.code):
                url = re.sub(r'\(.*|[}?].*', '', match.group(1).replace('${', '{')).strip()
                for method, _type, urls in self.controllers():
                    if url.startswith('/') and url in urls and method not in methods:
                        self.add('uses', f'{method.owner.name}.{method.name}', method.place, f'画面から {url} を呼び出す')
            for match in re.finditer(r'<script\b[^>]*src\s*=\s*"[^"]*?([\w.-]+\.m?js)\b', source.code):
                for rel, script in self.index.files.items():
                    if rel.endswith('/' + match.group(1)):
                        self.add('uses', match.group(1), script.at(0), 'JavaScript')
        for method in methods:
            self.reach(method, '対象の画面を表示')
            for name in re.findall(r'\w+', ' '.join(str(t) for t in method.params.values())):
                for java_type in self.index.types.get(name, []):
                    self.add('items', name, java_type.place, f'{method.owner.name}.{method.name} が受け取る画面の入力')
        self._uses([m.key for m in methods])

    def _uses(self, keys):
        """Downstream: called methods, their SQL and tables."""
        queue, seen = list(keys), set(keys)
        for key in queue:
            for target, _at in self.index.calls.get(key, []):
                if target.key not in seen:
                    seen.add(target.key)
                    queue.append(target.key)
                    self.add('uses', '.'.join(target.key), target.place, 'Java')
            for java_type in self.index.types.get(key[0], []):
                for method in (m for m in java_type.methods if m.name == key[1]):
                    for start, _end, value in java_type.source.strings:
                        if method.body < start < method.end and re.search(r'\b(?:select|insert|update|delete)\b', value, re.I):
                            for table in sorted(tables_in(value)):
                                self.add('uses', table, java_type.source.at(start), '表・ビュー（Java の中の SQL）')
            for (namespace, sql_id), group in self.index.statements.items():
                if (namespace.split('.')[-1], sql_id) == key:
                    for statement in group:
                        self.add('uses', statement.label, statement.place, 'SQL')
                        self._statement_tables(statement)

    def _statement_tables(self, statement):
        for part in self.index.expanded(statement):
            for table in sorted(tables_in(part.text)):
                self.add('uses', table, part.place, '表・ビュー')
            if '${' in part.text:
                self.doubt(part.place, f'{part.label}：SQL の一部が ${{}} で実行時に決まる')

    # --- screens ---------------------------------------------------------

    def controllers(self):
        """[(method, type, urls)] for handler methods."""
        if not hasattr(self, '_controllers'):
            self._controllers = [(m, t, self.urls(m)) for t in self.index.all_types() if not t.source.is_test
                                 for m in t.methods if pi.MAPPING.search(m.header)]
        return self._controllers

    def urls(self, method):
        def paths(source, start, end):
            found = []
            for match in re.finditer(r'@\w+Mapping\b\s*(\()?', source.code[start:end]):
                if match.group(1):
                    opening = start + match.end() - 1
                    text = source.code[opening:pi.closing(source.structure, opening, '()')]
                    text = re.sub(r'\b(?:produces|consumes|params|headers|name)\s*=\s*(?:\{[^}]*\}|"[^"]*"|[\w.]+)', '', text)
                    found += re.findall(r'"([^"]*)"', text) or ([] if not re.search(r'[A-Z]\w+', re.sub(r'RequestMethod\.\w+', '', text))
                                                               else ['（定数で指定）'])
            return found or ['']
        java_type = method.owner
        return [('/' + '/'.join(p.strip('/') for p in (base, own) if p)) for base in paths(java_type.source, java_type.start, java_type.body)
                for own in paths(java_type.source, method.start, method.body)]

    def _url_pattern(self, url):
        return ''.join('[^/]+' if part.startswith('{') else re.escape(part) for part in re.split(r'(\{[^}]*\})', url)) + r'/?(?:\?.*)?'

    def views(self, method, deep=True):
        """Template names that a handler method can return: literals and constants, also from helpers in the same class."""
        source, found = method.owner.source, []
        values = [v for s, _e, v in source.strings if method.body < s < method.end]
        body = source.structure[method.body:method.end]
        for name in re.findall(r'\b[A-Z][A-Z0-9_]*\b', body):
            values += [t.constants[name] for t in self.index.all_types() if name in t.constants and (
                t is method.owner or re.search(r'\b' + t.name + r'\.' + name + r'\b', body))]
        for prefix, at in ((m.group(1), m.end()) for m in re.finditer(r'\b([A-Za-z_]\w*)\s*\+\s*(?=")', body)):  # prefix + "/edit"
            literal = next(v for s, _e, v in source.strings if s == method.body + at)
            values += [t.constants[prefix] + literal for t in self.index.all_types() if prefix in t.constants and (
                t is method.owner or t.name in method.owner.parents)]
        for value in values:
            name = re.sub(r'^/|\.html$', '', value.split('::')[0].strip())
            if name in self.index.templates:
                found.append(name)
            elif re.fullmatch(r'[\w-]+(?:/[\w-]+)+', name):  # A view resolver may add a prefix.
                found += [t for t in self.index.templates if t.endswith('/' + name)]
        if deep:
            for target, _at in self.index.calls.get(method.key, []):
                if target.owner is method.owner:
                    found += self.views(target, False)
        return list(dict.fromkeys(found))

    def fragments(self, template, seen=()):
        """Templates that this one pulls in, at any depth."""
        found = []
        for part, _offset in self.index.templates[template].parts:
            name = re.sub(r'^[./]*(?:WEB-INF/(?:(?:jsps?|views?|pages)/)?)?|\.(?:html|jspf?|tag)$', '', part)
            matches = [t for t in self.index.templates if t == name or t.endswith('/' + name)]
            for match in matches[:1]:
                if match != template and match not in seen:
                    found += [match, *self.fragments(match, (*seen, template))]
        return found

    def finish(self, kind):
        for method, _java_type, urls in self.controllers():
            if method.key not in self.reached:
                continue
            views = self.views(method)
            for view in views:
                self.templates.setdefault(view, f'{method.owner.name}.{method.name} が表示')
            data = re.search(r'@ResponseBody', method.header) or re.search(r'@RestController', method.owner.source.code[
                method.owner.start:method.owner.body]) or method.returns in ('ResponseEntity', 'StreamingResponseBody', 'Resource')
            redirect = any(v.startswith(('redirect:', 'forward:')) for s, _e, v in method.owner.source.strings if method.body < s < method.end)
            shown = '、'.join(views) or ('画面以外の応答' if data else '別の URL へ移動' if redirect else '画面名は不明')
            self.add('screens', f'{"、".join(urls)}（{shown}）', method.place, self.path(method.key))
            if not views and not data and not redirect:
                self.doubt(method.place, f'{method.owner.name}.{method.name} が返す画面名を特定できない')
        for template in list(self.templates):
            for part in self.fragments(template):
                self.templates.setdefault(part, f'{template} が取り込んでいる部品')
        for template, reason in self.templates.items():
            source = self.index.templates[template]
            self.add('screens', f'テンプレート {template}', source.at(0), reason)
            for offset in source.dynamic:
                self.doubt(source.at(offset), '取り込む部品が実行時に決まる')
        self._methods()
        self._tests()
        self._unknown(kind)
        self._documents()
        self.fold('db')
        self.fold('items')
        self._others()

    def path(self, key):
        steps = []
        while key:
            _method, before, why = self.reached[key]
            steps.append('.'.join(key) if before else f'{".".join(key)}（{why}）')
            key = before
        return ' → '.join(steps)

    def _methods(self):
        handlers = {m.key for m, _t, _u in self.controllers()}
        for key, (method, _before, _why) in self.reached.items():
            if method.owner.source.is_test:
                continue
            if key in handlers:
                continue
            entry = re.search(r'@(Scheduled|EventListener|JmsListener|KafkaListener|RabbitListener|PostConstruct)\b', method.header)
            if entry or key[1] == 'main':
                self.add('screens', f'バッチ・自動起動 {".".join(key)}（{"@" + entry.group(1) if entry else "main"}）', method.place, self.path(key))
            else:
                self.add('java', '.'.join(key), method.place, self.path(key))

    def _tests(self):
        for key, (method, _before, _why) in self.reached.items():
            if method.owner.source.is_test:
                self.add('tests', '.'.join(key), method.place, self.path(key))
        urls = [(u, m) for m, _t, all_urls in self.controllers() if m.key in self.reached for u in all_urls if len(u) > 1]
        for source in self.index.java:
            if source.is_test:
                for start, _end, value in source.strings:
                    for url, handler in urls:
                        if re.fullmatch(self._url_pattern(url), value):
                            method, owner = source.method_at(start), source.owner(start)
                            name = '.'.join(method.key) if method else owner.name if owner else source.rel
                            self.add('tests', name, source.at(start), f'{value} を呼び出す（{handler.owner.name}.{handler.name}）')

    def _unknown(self, kind):
        types = {k[0] for k in self.reached} | {t for n in self.names for t in [n.split('.')[0]] if t in self.index.types}
        names = {}
        for (owner, name), (method, _before, _why) in self.reached.items():
            if not method.owner.source.is_test and name not in ('<init>', 'main') and not re.match(r'(?:get|set|is)[A-Z]', name):
                names.setdefault(name, owner)
        for name, owner in names.items():
            for caller, at in self.index.unknown.get(name, []):
                if caller.key not in self.reached and not caller.owner.source.is_test:
                    self.doubt(at, f'{name}() の呼び出し先の型が分からない（{owner}.{name} かもしれない）')
        for source in self.index.java:
            if source.is_test:
                continue
            text = source.structure
            for match in re.finditer(r'\b(?:getBean|Class\s*\.\s*forName|loadClass|getMethod|getDeclaredMethod)\s*\(', text):
                argument = source.code[match.end():pi.closing(text, match.end() - 1, '()')]
                literal = re.fullmatch(r'\s*(?:"([^"]*)"|([\w.]+)\.class)(?:\s*,.*)?\s*', argument, re.S)
                if argument.strip() and not literal or literal and any(re.search(r'\b' + t + r'\b', (literal.group(1) or literal.group(2)), re.I) for t in types):
                    self.doubt(source.at(match.start()), f'{" ".join(match.group().split())}…) で実行時に呼び出し先が決まる')
            for match in re.finditer(r'\b\w*(?:copyProperties|getProperty|setProperty)\s*\(|\b\w*[mM]apper\s*\.\s*map\s*\(', text):
                if (kind in ('column', 'class')) and any(re.search(r'\b' + t + r'\b', text) for t in types | self._owners()):
                    self.doubt(source.at(match.start()), f'{match.group().strip()}…) で項目名を使わずに値を移している')
            for match in re.finditer(r'@(?:Select|Insert|Update|Delete)Provider\b', text):
                self.doubt(source.at(match.start()), 'SQL を Java のコードで組み立てている（@…Provider）')
        if kind in ('table', 'column'):
            for group in self.index.statements.values():
                for statement in group:
                    if statement.attribute('statementType') == 'CALLABLE' and not any(s is statement for s in self.hit_statements):
                        self.doubt(statement.place, f'{statement.label}：ストアドプロシージャの中は調べていない')
        for rel, reason in self.index.unread:
            self.doubt(rel, f'読めなかったファイル（{reason}）')

    def _owners(self):
        return {t.name for t in self.index.all_types() if any(p in t.fields for p in self.props)}

    def _documents(self):
        terms = {n: n for n in [*self.names, *self.props]}
        for rel, source in self.index.files.items():
            if rel.endswith('glossary.md'):
                for line in source.text.splitlines():
                    cells = [c.strip() for c in line.strip().strip('|').split('|')]
                    if len(cells) > 1 and any(re.search(r'(?<![\w$])' + re.escape(n) + r'(?![\w$.])', line, re.I) for n in self.names):
                        if cells[0] and not set(cells[0]) <= set('-: '):
                            terms[cells[0]] = f'{cells[0]}（用語集）'
        reached = {m.owner.name for m, _b, _w in self.reached.values() if not m.owner.source.is_test}
        reached_files = [f'{t}.html' for t in self.templates]
        for rel, source in self.index.files.items():
            if not rel.endswith('.md') or rel.split('/')[-1] in ('CLAUDE.md', 'AGENTS.md'):
                continue
            for term, shown in [*terms.items(), *((n, f'{n}（影響するクラス）') for n in sorted(reached)),
                                *((n, f'{n}（影響する画面）') for n in reached_files)]:
                pattern = pi.word(term) if term.isascii() else re.compile(re.escape(term))
                match = pattern.search(source.text)
                if match:
                    self.add('docs', rel, source.at(match.start()), shown)
                    break

    def _others(self):
        """A safety net: the names in files that no section above lists, such as scripts and settings."""
        listed = {row['place'].split(':')[0] for rows in self.rows.values() for row in rows}
        for name in self.names:
            for rel, source in self.index.files.items():
                if rel in listed or rel.endswith('.md') or rel in OWN_FILES:
                    continue
                match = pi.word(name).search(source.text)
                if match:
                    self.add('others', name, source.at(match.start()), '文字列の一致のみ')


def investigate(root, name, kind=None):
    impact = Impact(pi.ProjectIndex(root))
    try:
        if kind is None:
            kind, name = impact.detect(name)
        if kind == 'table':
            impact.table(name)
        elif kind == 'column':
            impact.table(*([name.rpartition('.')[0], name.rpartition('.')[2]] if '.' in name else [None, name]))
        else:
            {'sql': impact.sql, 'class': impact.java_class, 'screen': impact.screen}[kind](name)
    except NotFound:
        hints = impact.suggestions(name)
        raise NotFound(name + (f'（近い名前：{"、".join(hints)}）' if hints else '')) from None
    if kind in ('table', 'column') and not any(impact.rows[s] for s in ('sql', 'db', 'java')) and not impact.reached:
        raise NotFound(name)
    impact.finish(kind)
    return {'target': name, 'kind': kind, 'commit': head(root), 'found': impact.rows, 'unresolved': impact.unresolved}


def head(root):
    try:
        run = subprocess.run(['git', '-C', str(root), 'describe', '--always', '--dirty', '--exclude', '*'], capture_output=True, text=True)
    except OSError:
        return None
    return run.stdout.strip() or None


def markdown(result):
    def cell(text):
        return str(text).replace('|', r'\|').replace('\n', ' ')

    lines = [f'# 影響調査：{result["target"]}（{LABELS[result["kind"]]}）', '', f'- 調査時のコミット：{result["commit"] or "git 管理外"}']
    counts = '、'.join(f'{title} {len(result["found"][key])}' for key, title, _ in SECTIONS if result['found'][key])
    lines += [f'- 見つかった件数：{counts or "なし"}', f'- **調べきれなかった箇所：{len(result["unresolved"])} 件**（末尾の一覧を必ず確認する）', '']
    for key, title, columns in SECTIONS:
        rows = result['found'][key]
        if rows:
            lines += [f'## {title}（{len(rows)}）', '', '| ' + ' | '.join(columns) + ' |', '|---|---|---|']
            lines += [f'| {cell(r["name"])} | `{r["place"]}` | {cell(r["reason"])} |' for r in rows] + ['']
    missing = [title for key, title, _ in SECTIONS if key in ('tests', 'docs') and not result['found'][key]]
    lines += [f'## 調べきれなかった箇所（影響なしとは判断しない）（{len(result["unresolved"])}）', '']
    lines += [f'- `{r["place"]}`：{r["reason"]}' for r in result['unresolved']] or ['- 検出なし。']
    lines += [f'- {title}が見つからない。名前が違うだけの可能性があるため、別の語でも探す。' for title in missing]
    lines += ['', '文字列の解析による結果であり、DB 側だけにある処理、別リポジトリ、実行時の設定は含まない。'
              '一覧の箇所を実際に読んで、変更が必要かどうかを判断する。', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description='表・列・SQL ID・クラス・画面の影響範囲を調べる')
    parser.add_argument('name', nargs='?', help='調べる対象（種類は自動で判断する）')
    for kind in KINDS:
        parser.add_argument(f'--{kind}', metavar='NAME', help=f'{LABELS[kind]}として調べる')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent, help='プロジェクトのルート')
    parser.add_argument('--save', action='store_true', help='target/impact/ に保存する（画面には保存先だけを出す）')
    parser.add_argument('--json', action='store_true', help='JSON で出力する')
    args = parser.parse_args()
    given = [(kind, getattr(args, kind)) for kind in KINDS if getattr(args, kind)]
    if len(given) + bool(args.name) != 1:
        parser.error('調べる対象を 1 つ指定してください')
    kind, name = given[0] if given else (None, args.name)
    try:
        result = investigate(args.root.resolve(), name, kind)
    except NotFound as error:
        print(f'見つかりません：{error}\n「影響なし」という意味ではありません。名前と種類（--table など）を確認してください。', file=sys.stderr)
        return 2
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    text = json.dumps(result, ensure_ascii=False, indent=2) if args.json else markdown(result)
    if args.save:
        out = args.root / 'target/impact' / (re.sub(r'[^\w.-]+', '-', result['target']).strip('-.') + ('.json' if args.json else '.md'))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding='utf-8')
        print(f'保存しました：{out.relative_to(args.root).as_posix()}（調べきれなかった箇所 {len(result["unresolved"])} 件）')
    else:
        print(text)
    return 0


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    sys.exit(main())
