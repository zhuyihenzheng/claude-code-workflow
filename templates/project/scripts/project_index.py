#!/usr/bin/env python3
"""Java・MyBatis・SQL・画面テンプレートを読み、呼び出しと参照の関係を索引にする（impact.py と mybatis_check.py が使う部品）。

単独では実行しない。コンパイラーではなく文字列の解析であり、型が分からない呼び出しは「不明」として返す。
呼び出し側は、不明を「参照なし」と扱ってはいけない。標準ライブラリのみを使用する（Python 3.9+）。
"""
import bisect
from pathlib import Path
import re

SKIP_DIRS = {'target', 'build', 'out', 'node_modules', 'dist', '__pycache__', 'venv'}
TEXT_SUFFIXES = {'.java', '.xml', '.html', '.jsp', '.jspf', '.tag', '.sql', '.md', '.properties', '.yml', '.yaml', '.js', '.mjs',
                 '.ts', '.json', '.sh', '.bat', '.cmd', '.ps1', '.kt', '.groovy', '.csv', '.txt', '.vm', '.ftl', '.py'}
MAX_BYTES = 2_000_000
IDENT = r'[A-Za-z_]\w*'
NOT_METHODS = {'if', 'for', 'while', 'switch', 'catch', 'return', 'new', 'throw', 'else', 'synchronized', 'try', 'assert', 'super', 'this'}
SQL_TAGS = ('select', 'insert', 'update', 'delete', 'sql')
MAPPING = re.compile(r'@(Request|Get|Post|Put|Delete|Patch)Mapping\b')


def read_text(path):
    data = path.read_bytes()
    for encoding in ('utf-8-sig', 'cp932'):
        try:
            return data.decode(encoding).replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeDecodeError:
            continue
    return data.decode('latin-1').replace('\r\n', '\n')


def blank(text):
    """Same length and line breaks, no content, so that offsets and line numbers stay valid."""
    return re.sub(r'[^\n]', ' ', text)


class Source:
    def __init__(self, rel, text):
        self.rel, self.text = rel, text
        self._newlines = [m.start() for m in re.finditer('\n', text)]
        self.is_test = '/src/test/' in '/' + rel

    def line(self, offset):
        return bisect.bisect_left(self._newlines, offset) + 1

    def at(self, offset):
        return f'{self.rel}:{self.line(offset)}'


JAVA_TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"""(?:\\.|[^\\])*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)


def java_views(text):
    """(code without comments, code without comments and string contents, [(offset, end, string value)])."""
    strings = []

    def code(match):
        token = match.group()
        return blank(token) if token[0] == '/' else token

    def structure(match):
        token = match.group()
        if token[0] == '/':
            return blank(token)
        if token[0] == '"':
            size = 3 if token.startswith('"""') else 1
            strings.append((match.start(), match.end(), re.sub(r'\\(["\\])', r'\1', token[size:-size])))
        return token[0] + blank(token[1:-1]) + token[-1]

    return JAVA_TOKEN.sub(code, text), JAVA_TOKEN.sub(structure, text), strings


def closing(text, start, pair):
    """Offset of the bracket that closes text[start], or the end of the text."""
    depth = 0
    for match in re.compile('[' + re.escape(pair) + ']').finditer(text, start):
        depth += 1 if match.group() == pair[0] else -1
        if depth == 0:
            return match.start()
    return len(text) - 1


class Method:
    def __init__(self, owner, name, start, body, end, params, returns, header, arguments=''):
        self.owner, self.name, self.start, self.body, self.end = owner, name, start, body, end
        self.params, self.returns, self.header, self.arguments = params, returns, header, arguments
        self.key = (owner.name, name)

    @property
    def place(self):
        return self.owner.source.at(self.start)


class JavaType:
    def __init__(self, source, package, name, kind, start, body, end, header):
        self.source, self.package, self.name, self.kind = source, package, name, kind
        self.start, self.body, self.end, self.header = start, body, end, header
        self.methods, self.fields, self.constants = [], {}, {}
        relations = re.search(r'\bextends\s+(.*?)(?=\bimplements\b|\bpermits\b|$)', header, re.S)
        implemented = re.search(r'\bimplements\s+(.*?)(?=\bpermits\b|$)', header, re.S)
        plain = [re.sub(r'<.*>', '', m.group(1), flags=re.S) if m else '' for m in (relations, implemented)]
        self.parents = [n.split('.')[-1] for part in plain for n in re.findall(r'[\w.]+', part)]

    @property
    def place(self):
        return self.source.at(self.start)


def split_params(text):
    """{name: type} from a parameter list whose annotations may have arguments."""
    text = re.sub(r'@[\w.]+(?:\s*\([^()]*(?:\([^()]*\)[^()]*)*\))?', ' ', text)
    found, depth, current = {}, 0, ''
    for char in text + ',':
        depth += (char in '<(') - (char in '>)')
        if char == ',' and depth == 0:
            match = re.fullmatch(r'\s*(?:final\s+)?([\w.]+)[^=]*?[\s>\].]([A-Za-z_]\w*)\s*', current, re.S)
            if match:
                found[match.group(2)] = match.group(1).split('.')[-1]
            current = ''
        else:
            current += char
    return found


class JavaFile(Source):
    def __init__(self, rel, text):
        super().__init__(rel, text)
        self.code, self.structure, self.strings = java_views(text)
        package = re.search(r'^\s*package\s+([\w.]+)', self.structure, re.M)
        self.package = package.group(1) if package else ''
        self.types = []
        for match in re.finditer(r'\b(class|interface|enum|record)\s+(' + IDENT + r')([^{;]*)\{', self.structure):
            if self.structure[:match.start()].rstrip().endswith('.'):  # Foo.class
                continue
            body = match.end() - 1
            self.types.append(JavaType(self, self.package, match.group(2), match.group(1), self._header_start(match.start()),
                                       body, closing(self.structure, body, '{}'), match.group(3)))
        self._members()

    def _header_start(self, offset):
        """Start of a declaration including its annotations."""
        depth = 0
        for i in range(offset - 1, -1, -1):
            char = self.structure[i]
            depth += (char == ')') - (char == '(')
            if depth == 0 and char in ';{}':
                offset = i + 1
                break
        else:
            offset = 0
        return offset + len(self.structure[offset:]) - len(self.structure[offset:].lstrip())

    def owner(self, offset):
        inside = [t for t in self.types if t.body < offset < t.end]
        return max(inside, key=lambda t: t.body) if inside else None

    def _members(self):
        depth, depths = 0, []
        for match in re.finditer(r'[{}]', self.structure):
            depth += 1 if match.group() == '{' else -1
            depths.append((match.start(), depth))
        offsets = [o for o, _ in depths]

        def depth_at(offset):
            i = bisect.bisect_left(offsets, offset)
            return depths[i - 1][1] if i else 0

        for match in re.finditer(r'(' + IDENT + r')\s*\(', self.structure):
            owner = self.owner(match.start())
            if owner is None or depth_at(match.start()) != depth_at(owner.body + 1) or match.group(1) in NOT_METHODS:
                continue
            before = self.structure[owner.body + 1:match.start()].rstrip()
            if not re.search(r'[\w>\]]$', before) or re.search(r'\bnew$|@[\w.]*$', before):
                continue
            close = closing(self.structure, match.end() - 1, '()')
            tail = re.match(r'\s*(?:throws\s+[\w.,\s]+|default\s+[^;]*)?([{;])', self.structure[close + 1:])
            start = self._header_start(match.start())
            header = self.code[start:match.start()]
            if not tail or '=' in re.sub(r'\([^()]*(?:\([^()]*\)[^()]*)*\)', '', self.structure[start:match.start()]):
                continue
            body = close + tail.end()
            end = closing(self.structure, body, '{}') if tail.group(1) == '{' else body
            returns = re.search(r'([\w.]+)(?:\s*<.*>)?(?:\s*\[\])*\s*$', self.structure[start:match.start()], re.S)
            owner.methods.append(Method(owner, match.group(1), start, body, end, split_params(self.code[match.end():close]),
                                        returns.group(1).split('.')[-1] if returns else '', header,
                                        self.code[match.end():close]))
        for owner in self.types:
            if owner.kind == 'record':
                inner = re.search(r'\((.*)\)', owner.header, re.S)
                owner.fields.update(split_params(inner.group(1)) if inner else {})
        for match in re.finditer(r'([\w.]+)(?:\s*<[^;=(){}]*>)?(?:\s*\[\])*\s+(' + IDENT + r')\s*(?=[;=])', self.structure):
            owner = self.owner(match.start())
            if owner and depth_at(match.start()) == depth_at(owner.body + 1) and match.group(1) not in ('return', 'package', 'import'):
                owner.fields[match.group(2)] = match.group(1).split('.')[-1]
                value = re.match(r'\s*=\s*"((?:\\.|[^"\\\n])*)"\s*;', self.code[match.end():])
                if value:
                    owner.constants[match.group(2)] = value.group(1)

    def method_at(self, offset):
        return next((m for t in self.types for m in t.methods if m.start <= offset <= m.end), None)


class Statement:
    """One MyBatis statement or <sql> fragment, or the SQL of an annotated mapper method."""
    def __init__(self, source, namespace, name, tag, start, text, attributes='', place=None):
        self.source, self.namespace, self.name, self.tag, self.start = source, namespace, name, tag, start
        self.text, self.attributes = text, attributes
        self.key = (namespace, name)
        self.place = place or source.at(start)
        self.includes = re.findall(r'<include\b[^>]*\brefid\s*=\s*["\']([^"\']+)', text)

    @property
    def label(self):
        return f'{self.namespace.split(".")[-1]}.{self.name}'

    def attribute(self, name):
        match = re.search(r'\b' + name + r'\s*=\s*["\']([^"\']*)', self.attributes)
        return match.group(1) if match else None


class DbObject:
    """One statement of a .sql file; name is set for views, functions, procedures and triggers."""
    def __init__(self, source, start, text):
        self.source, self.start, self.text, self.place = source, start, text, source.at(start)
        made = re.match(r'create\s+(?:or\s+replace\s+)?(?:(?:temp|temporary|materialized|force|editionable)\s+)*'
                        r'(view|function|procedure|trigger)\s+(?:if\s+not\s+exists\s+)?([\w."`]+)', text, re.I)
        self.kind, self.name = (made.group(1).lower(), made.group(2).split('.')[-1].strip('"`')) if made else (None, None)


class Template(Source):
    def __init__(self, rel, text, name):
        super().__init__(rel, text)
        self.name = name
        self.code = re.sub(r'<!--(?!\[if|/\*/).*?-->|<%--.*?--%>', lambda m: blank(m.group()), text, flags=re.S)
        self.parts, self.dynamic = [], []
        for match in re.finditer(r'(?:th|data-th|layout|data-layout):?-?(?:replace|insert|include|substituteby|decorate)\s*=\s*"([^"]*)"'
                                 r"|(?:th|layout):(?:replace|insert|include|decorate)\s*=\s*'([^']*)'", self.code):
            value = match.group(1) or match.group(2) or ''
            names = re.findall(r'~\{\s*([^:}$]*?)\s*(?:::|\})', value) if '~{' in value else [value.split('::')[0].strip()]
            for name in names:
                if name and '$' not in name and '(' not in name:
                    self.parts.append((name.strip("' /"), match.start()))
            if re.search(r'~\{\s*(?:\$|__)|^\s*(?:\$|__)', value):
                self.dynamic.append(match.start())
        for match in re.finditer(r'<%@\s*include\s+file\s*=\s*["\']([^"\']+)|<(?:jsp:include\s+[^>]*page|c:import\s+[^>]*url)\s*=\s*["\']([^"\']+)',
                                 self.code):
            target = match.group(1) or match.group(2)
            if '$' in target or '<%' in target:
                self.dynamic.append(match.start())
            else:
                self.parts.append((target, match.start()))


def template_name(rel):
    match = re.search(r'(?:^|/)(?:resources/templates|webapp(?:/WEB-INF)?(?:/(?:jsps?|views?|pages))?)/(.+)\.(?:html|jspf?|tag)$', rel)
    return match.group(1) if match else None


def xml_code(text):
    return re.sub(r'<!--.*?-->', lambda m: blank(m.group()), text, flags=re.S)


def sql_code(text):
    """SQL without -- and /* */ comments; string literals stay (they can hold dynamic SQL)."""
    return re.sub(r"'(?:''|[^'])*'|--[^\n]*|/\*.*?\*/", lambda m: m.group() if m.group()[0] == "'" else blank(m.group()), text, flags=re.S)


def split_sql(text):
    """(offset, statement) pairs; semicolons inside quotes and $$ bodies do not end a statement."""
    start = 0
    for match in re.finditer(r"'(?:''|[^'])*'|\$(\w*)\$.*?\$\1\$|;", text, re.S):
        if match.group() == ';':
            yield start, text[start:match.start()]
            start = match.end()
    yield start, text[start:]


def word(name):
    return re.compile(r'(?<![\w$])' + re.escape(name) + r'(?![\w$])', re.I)


class ProjectIndex:
    def __init__(self, root):
        self.root = Path(root)
        self.files, self.java, self.statements, self.result_maps = {}, [], {}, {}
        self.templates, self.db, self.mapper_files, self.unread = {}, [], [], []
        for path in self._walk(self.root):
            rel = path.relative_to(self.root).as_posix()
            try:
                if path.stat().st_size > MAX_BYTES:
                    self.unread.append((rel, 'サイズが大きい'))
                    continue
                text = read_text(path)
            except OSError as error:
                self.unread.append((rel, str(error)))
                continue
            if path.suffix == '.java':
                source = JavaFile(rel, text)
                self.java.append(source)
            elif template_name(rel):
                source = Template(rel, text, template_name(rel))
                self.templates[source.name] = source
            else:
                source = Source(rel, text)
                if path.suffix == '.sql':
                    self._sql_file(source)
                elif path.suffix == '.xml' and re.match(r'\ufeff?\s*(?:<\?xml.*?\?>\s*|<!--.*?-->\s*|<!DOCTYPE[^>]*>\s*)*<mapper\b', text, re.S):
                    self._mapper_file(source)
            self.files[rel] = source
        self.types = {}
        for source in self.java:
            for java_type in source.types:
                self.types.setdefault(java_type.name, []).append(java_type)
                self._annotated_sql(source, java_type)
        self.children = {}
        for java_type in self.all_types():
            for parent in java_type.parents:
                self.children.setdefault(parent, []).append(java_type)
        self._call_graph()

    def _walk(self, directory):
        for path in sorted(directory.iterdir()):
            if path.is_symlink() or path.name.startswith('.'):
                continue
            if path.is_dir():
                if path.name not in SKIP_DIRS:
                    yield from self._walk(path)
            elif path.suffix.lower() in TEXT_SUFFIXES:
                yield path

    def all_types(self):
        return [t for types in self.types.values() for t in types]

    # --- SQL -------------------------------------------------------------

    def _sql_file(self, source):
        code = sql_code(source.text)
        for offset, statement in split_sql(code):
            stripped = statement.lstrip()
            if stripped:
                self.db.append(DbObject(source, offset + len(statement) - len(stripped), stripped))

    def _mapper_file(self, source):
        code = xml_code(source.text)
        namespace = re.search(r'<mapper\b[^>]*\bnamespace\s*=\s*["\']([^"\']+)', code)
        if not namespace:
            return
        namespace = namespace.group(1)
        self.mapper_files.append((source, namespace))
        for match in re.finditer(r'<(' + '|'.join(SQL_TAGS) + r')\b([^>]*)>(.*?)</\1\s*>', code, re.S):
            name = re.search(r'\bid\s*=\s*["\']([^"\']+)', match.group(2))
            if name:
                statement = Statement(source, namespace, name.group(1), match.group(1), match.start(),
                                      sql_code(match.group(3)), match.group(2))
                statement.body_start = match.start(3)
                self.statements.setdefault(statement.key, []).append(statement)
        for match in re.finditer(r'<resultMap\b([^>]*)>(.*?)</resultMap\s*>', code, re.S):
            name = re.search(r'\bid\s*=\s*["\']([^"\']+)', match.group(1))
            if name:
                self.result_maps[(namespace, name.group(1))] = Statement(
                    source, namespace, name.group(1), 'resultMap', match.start(), match.group(2), match.group(1))

    def _annotated_sql(self, source, java_type):
        for method in java_type.methods:
            head = source.code[method.start:method.body]
            found = re.search(r'@(Select|Insert|Update|Delete)\s*\(', head)
            if not found:
                continue
            end = closing(source.structure, method.start + found.end() - 1, '()')
            parts = [s for s in source.strings if method.start + found.start() < s[0] < end]
            namespace = f'{java_type.package}.{java_type.name}'
            statement = Statement(source, namespace, method.name, found.group(1).lower(), method.start + found.start(),
                                  sql_code(' '.join(value for _s, _e, value in parts)))
            statement.annotated = True
            self.statements.setdefault(statement.key, []).append(statement)

    def resolve(self, statement, ref):
        """Key of another statement or resultMap named from this one."""
        return (statement.namespace, ref) if '.' not in ref else tuple(ref.rsplit('.', 1))

    def expanded(self, statement, seen=()):
        """[(fragment, text)]: the statement, the <sql> fragments it includes and its resultMap."""
        parts = [statement]
        for ref in statement.includes:
            key = self.resolve(statement, ref)
            if key not in seen:
                for fragment in self.statements.get(key, []):
                    parts += self.expanded(fragment, (*seen, key))
        result_map = statement.attribute('resultMap')
        for ref in re.split(r'\s*,\s*', result_map or ''):
            found = self.result_maps.get(self.resolve(statement, ref)) if ref else None
            if found:
                parts.append(found)
        return parts

    # --- Java ------------------------------------------------------------

    def find_types(self, name, source=None):
        """Project types with this simple name; imports and the package decide between several."""
        types = self.types.get(name, [])
        if source is None or len(types) < 2:
            return types
        imported = [t for t in types if re.search(r'^\s*import\s+' + re.escape(f'{t.package}.{t.name}') + r'\s*;', source.structure, re.M)]
        return imported or [t for t in types if t.package == source.package] or types

    def methods_named(self, java_type, name, seen=()):
        """The methods a call may reach: declared here or inherited, plus the implementations below."""
        found = [m for m in java_type.methods if m.name == name]
        if java_type.name in seen:
            return found
        seen = (*seen, java_type.name)
        if not found:
            for parent in java_type.parents:
                for parent_type in self.find_types(parent, java_type.source):
                    found += self.methods_named(parent_type, name, seen)
        for child in self.descendants(java_type):
            found += [m for m in child.methods if m.name == name and m not in found]
        return found

    def descendants(self, java_type):
        found, queue = [], [java_type]
        while queue:
            for child in self.children.get(queue.pop().name, []):
                if child not in found:
                    found.append(child)
                    queue.append(child)
        return found

    def inherited_fields(self, java_type, seen=()):
        fields = {}
        for parent in java_type.parents:
            if parent not in seen:
                for parent_type in self.find_types(parent, java_type.source):
                    fields.update(self.inherited_fields(parent_type, (*seen, java_type.name)))
        outer = [t for t in java_type.source.types if t.body < java_type.start < t.end]
        for outer_type in outer:
            fields.update(outer_type.fields)
        fields.update(java_type.fields)
        return fields

    def _call_graph(self):
        """callers[(type, method)] = [(calling method, place)]; unknown[method name] = [(calling method, place)]."""
        self.callers, self.calls, self.unknown = {}, {}, {}
        for source in self.java:
            for java_type in source.types:
                fields = self.inherited_fields(java_type)
                blocks = [(m, m.body, m.end) for m in java_type.methods]
                for method, start, end in blocks:
                    self._scan_calls(source, java_type, method, start, end, fields)
                self._scan_initializers(source, java_type, fields)

    def _scan_initializers(self, source, java_type, fields):
        """Field initializers and lambdas in them belong to no method: attribute them to the type itself."""
        pseudo = Method(java_type, '<init>', java_type.start, java_type.body, java_type.end, {}, '', '')
        text = list(source.structure[java_type.body:java_type.end])
        inner = [(m.start, m.end) for m in java_type.methods] + [(t.start, t.end) for t in source.types if t.start > java_type.body]
        for start, end in inner:
            for i in range(max(start, java_type.body), min(end, java_type.end)):
                if text[i - java_type.body] != '\n':
                    text[i - java_type.body] = ' '
        self._scan_calls(source, java_type, pseudo, java_type.body, java_type.end, fields, ''.join(text))

    def _scan_calls(self, source, java_type, method, start, end, fields, body=None):
        body = source.structure[start:end] if body is None else body
        local = {}
        for match in re.finditer(r'(?<![\w.])([A-Z][\w.]*)(?:\s*<[^;(){}=]*>)?(?:\s*\[\])*\s+(' + IDENT + r')\s*(?=[=;:,)])', body):
            local[match.group(2)] = match.group(1).split('.')[-1]
        for match in re.finditer(r'(?<![\w.])var\s+(' + IDENT + r')', body):
            made = re.match(r'\s*=\s*new\s+([\w.]+)', body[match.end():])
            local[match.group(1)] = made.group(1).split('.')[-1] if made else None
        scope = {**fields, **method.params, **local}
        for match in re.finditer(r'(?:(\bthis\s*\.\s*)?(?<![\w.])(' + IDENT + r')|([)\]]))\s*(?:\.\s*|::\s*)(?:<[^<>]*>\s*)?(' + IDENT + r')', body):
            receiver, name = match.group(2), match.group(4)
            rest = body[match.end():].lstrip()
            reference = '::' in match.group()
            if not reference and not rest.startswith('('):
                continue
            at = source.at(start + match.start(4))
            if match.group(3):
                chain = re.split(r'[;{}]', body[:match.start()])[-1]
                if not re.search(r'\b(?:stream|Stream|Optional)\b', chain):
                    self.unknown.setdefault(name, []).append((method, at))
                continue
            if receiver in ('this', 'super'):
                types = [java_type]
            elif scope.get(receiver, '' if receiver[0].islower() else receiver) in (None, ''):
                self.unknown.setdefault(name, []).append((method, at))
                continue
            else:
                types = self.find_types(scope.get(receiver, receiver), source)
            targets = [m for t in types for m in self.methods_named(t, name)]
            if types and not targets:  # Generated or inherited from a library, such as Lombok accessors.
                self.callers.setdefault((types[0].name, name), []).append((method, at))
            for target in targets:
                self._edge(method, target, at)
        for match in re.finditer(r'(?<![\w.@])(' + IDENT + r')\s*\(', body):
            if match.group(1) not in NOT_METHODS and not re.search(r'\bnew\s+$', body[:match.start()]):
                for target in self.methods_named(java_type, match.group(1)):
                    self._edge(method, target, source.at(start + match.start()))

    def _edge(self, caller, target, at):
        if caller is target:
            return
        self.callers.setdefault(target.key, []).append((caller, at))
        self.calls.setdefault(caller.key, []).append((target, at))
