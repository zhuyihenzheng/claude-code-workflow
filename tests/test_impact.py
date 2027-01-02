import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / 'tests/fixtures/legacy-app'
sys.path.insert(0, str(ROOT / 'templates/project/scripts'))
import impact  # noqa: E402

JAVA = 'src/main/java/com/example/legacy/'
TEMPLATES = 'src/main/resources/templates/'


def files(result, section):
    return {row['place'].rsplit(':', 1)[0] for row in result['found'][section]}


def names(result, section):
    return {row['name'] for row in result['found'][section]}


class LegacyApp(unittest.TestCase):
    """Every impact point planted in the sample (see its README) is found, and the untraceable ones are reported."""

    @classmethod
    def setUpClass(cls):
        cls.column = impact.investigate(LEGACY, 't_order.order_date')

    def test_screens_entries_and_shared_fragments(self):
        found = ' '.join(names(self.column, 'screens'))
        for entry in ('/orders（order/search）', '/orders/csv', '/customers/{customerId}（customer/detail）', '/summary（order/summary）',
                      'テンプレート fragments/order-table', 'DailySalesBatch.run（@Scheduled）'):
            self.assertIn(entry, found)
        self.assertNotIn('customer/name', found, 'この画面は注文を使っていない')

    def test_services_mappers_and_sql(self):
        self.assertLessEqual({'OrderSearchServiceImpl.search', 'OrderMapper.search', 'OrderMapper.findByCustomer', 'CustomerService.orders',
                              'CustomerMapper.findLastOrderDate', 'SummaryService.monthlySales', 'DailySalesBatch.aggregate'},
                             names(self.column, 'java'))
        self.assertEqual({'OrderMapper.search', 'OrderMapper.findByCustomer', 'SummaryMapper.monthlySales', 'CustomerMapper.findLastOrderDate'},
                         names(self.column, 'sql'))
        reasons = {row['name']: row['reason'] for row in self.column['found']['sql']}
        self.assertIn('v_monthly_sales を経由', reasons['SummaryMapper.monthlySales'])

    def test_definitions_properties_tests_and_documents(self):
        self.assertEqual({'src/main/resources/db/migration/V1__create_tables.sql', 'src/main/resources/db/migration/V2__create_monthly_sales.sql',
                          'src/test/resources/test-data.sql'}, files(self.column, 'db'))
        self.assertLessEqual({JAVA + 'order/OrderCsvController.java', TEMPLATES + 'fragments/order-table.html',
                              'src/main/resources/mapper/OrderMapper.xml'}, files(self.column, 'items'))
        self.assertEqual(4, len(files(self.column, 'tests')))
        self.assertLessEqual({'docs/design/注文検索.md', 'docs/design/月次売上.md'}, files(self.column, 'docs'))

    def test_every_place_points_at_a_real_line(self):
        for rows in self.column['found'].values():
            for row in rows:
                path, line = row['place'].rsplit(':', 1)
                self.assertLessEqual(int(line), len((LEGACY / path).read_text(encoding='utf-8').splitlines()), row)
        line = next(r['place'] for r in self.column['found']['sql'] if r['name'] == 'OrderMapper.search').rsplit(':', 1)[1]
        self.assertIn('<select id="search"', (LEGACY / 'src/main/resources/mapper/OrderMapper.xml').read_text(encoding='utf-8').splitlines()[int(line) - 1])

    def test_untraceable_places_are_reported_and_nothing_else(self):
        found = {(u['place'].rsplit('/', 1)[1].split(':')[0], u['reason'].split('：')[0][:8]) for u in self.column['unresolved']}
        self.assertEqual({('SummaryMapper.xml', 'SummaryM'), ('TableMaintenance.java', '表名を連結して '), ('TableMaintenance.java', 'getBean(')},
                         {(f, r if not r.startswith('表名を連結') else '表名を連結して ') for f, r in found})
        text = impact.markdown(self.column)
        self.assertIn('調べきれなかった箇所（影響なしとは判断しない）（3）', text)

    def test_a_shared_sql_fragment_reaches_every_statement_that_includes_it(self):
        result = impact.investigate(LEGACY, 'OrderMapper.searchFrom')
        self.assertEqual({'OrderMapper.searchFrom', 'OrderMapper.search', 'OrderMapper.count'}, names(result, 'sql'))
        self.assertIn(JAVA + 'order/OrderCsvController.java', files(result, 'screens'))

    def test_a_class_reaches_its_users(self):
        result = impact.investigate(LEGACY, 'OrderSearchForm')
        self.assertLessEqual({JAVA + 'order/OrderSearchController.java', JAVA + 'order/OrderCsvController.java'}, files(result, 'screens'))
        self.assertIn('OrderMapper.count', names(result, 'java'))

    def test_a_screen_lists_what_it_uses_and_who_shares_its_fragment(self):
        for name in ('order/search', TEMPLATES + 'order/search.html', '/orders'):
            with self.subTest(name=name):
                result = impact.investigate(LEGACY, name)
                self.assertEqual('screen', result['kind'])
                self.assertLessEqual({'OrderMapper.search', 'OrderMapper.count', 't_order', 'm_customer'}, names(result, 'uses'))
                self.assertIn(TEMPLATES + 'customer/detail.html', files(result, 'screens'))

    def test_a_table_and_a_bare_column(self):
        self.assertEqual('table', impact.investigate(LEGACY, 't_order')['kind'])
        self.assertIn('OrderMapper.count', names(impact.investigate(LEGACY, 'T_ORDER'), 'sql'))
        self.assertEqual('column', impact.investigate(LEGACY, 'order_date')['kind'])


class Cases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, text, encoding='utf-8'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode(encoding))

    def java(self, name, body, head=''):
        self.write(f'src/main/java/a/{name}.java', f'package a;\n{head}public class {name} {{\n{body}\n}}\n')

    def mapper(self, body, name='ItemMapper'):
        self.write(f'src/main/resources/{name}.xml', f'<mapper namespace="a.{name}">\n{body}\n</mapper>\n')

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', ['impact.py', '--root', str(self.root), *args]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return impact.main(), out.getvalue(), err.getvalue()

    def reasons(self, name, kind=None):
        return [f'{u["place"]} {u["reason"]}' for u in impact.investigate(self.root, name, kind)['unresolved']]

    def test_not_found_is_not_no_impact(self):
        self.mapper('<select id="find">SELECT a FROM t_item</select>')
        code, out, err = self.run_cli('t_itme')
        self.assertEqual((2, ''), (code, out))
        self.assertIn('「影響なし」という意味ではありません', err)
        self.assertIn('t_item', err)
        self.assertEqual(2, self.run_cli('--table', 't_missing')[0])
        self.assertEqual(2, self.run_cli('--column', 't_item.nothing')[0])

    def test_an_ambiguous_name_asks_for_the_kind(self):
        self.mapper('<select id="find">SELECT a FROM item</select>')
        self.java('item', '')
        code, _out, err = self.run_cli('item')
        self.assertEqual(2, code)
        self.assertIn('--class', err)
        self.assertEqual(0, self.run_cli('--class', 'item')[0])

    def test_comments_are_ignored(self):
        self.mapper('<!-- <select id="old">SELECT a FROM t_item</select> --><select id="other">SELECT b FROM t_b -- t_item\n</select>'
                    '<select id="find">SELECT a FROM t_item</select>')
        self.java('Old', '// SELECT a FROM t_item\n/* "t_item" */ String s = "http://t/x"; void run() { }')
        result = impact.investigate(self.root, 't_item')
        self.assertEqual({'ItemMapper.find'}, names(result, 'sql'))
        self.assertEqual(set(), names(result, 'java'))

    def test_sql_without_the_column_name_still_counts(self):
        self.write('db/schema.sql', 'CREATE TABLE t_item (item_id int, price int);')
        self.mapper('<select id="all">SELECT * FROM t_item</select><insert id="add">INSERT INTO t_item VALUES (1, 2)</insert>'
                    '<select id="ids">SELECT item_id FROM t_item</select><select id="size">SELECT COUNT(*) FROM t_item</select>'
                    '<select id="sorted">SELECT item_id FROM t_item ORDER BY ${sort}</select>')
        result = impact.investigate(self.root, 't_item.price')
        self.assertEqual({'ItemMapper.all', 'ItemMapper.add'}, names(result, 'sql'))
        self.assertTrue(any('ItemMapper.sorted' in u['reason'] for u in result['unresolved']))

    def test_sql_in_constants_and_statement_ids_in_strings(self):
        self.mapper('<select id="find">SELECT a FROM t_item</select>')
        self.java('ItemDao', 'private static final String SQL = "SELECT a "\n + "FROM t_item";\n'
                             'Object direct() { return jdbc.query(SQL); }\nObject other() { return 1; }\n'
                             'Object byId() { return session.selectList("a.ItemMapper.find"); }')
        found = names(impact.investigate(self.root, 't_item'), 'java')
        self.assertLessEqual({'ItemDao.direct', 'ItemDao.byId'}, found)
        self.assertNotIn('ItemDao.other', found)

    def test_calls_whose_receiver_is_unknown_are_reported(self):
        self.write('src/main/java/a/ItemMapper.java', 'package a;\npublic interface ItemMapper { String find(); }\n')
        self.mapper('<select id="find">SELECT a FROM t_item</select>')
        self.java('Chained', 'Object run() { return factory.create().find(); }')
        self.java('Streams', 'long run(java.util.List<String> names) { return names.stream().find(); }')
        reasons = self.reasons('t_item')
        self.assertTrue(any('Chained.java' in r and 'find()' in r for r in reasons), reasons)
        self.assertFalse(any('Streams.java' in r for r in reasons), reasons)

    def test_reflection_bean_copy_and_providers_are_reported(self):
        self.mapper('<select id="find" resultType="a.Item">SELECT price FROM t_item</select>')
        self.java('Item', 'private int price; public int getPrice() { return price; }')
        self.java('Copy', 'void run(Item from, Object to) { BeanUtils.copyProperties(from, to); Class.forName(name); }')
        self.write('src/main/java/a/P.java', 'package a;\npublic interface P { @SelectProvider(type = B.class) String s(); }\n')
        reasons = ' '.join(self.reasons('t_item.price'))
        for text in ('copyProperties', 'Class.forName', '@…Provider'):
            self.assertIn(text, reasons)

    def test_a_view_name_that_cannot_be_read_is_reported(self):
        self.mapper('<select id="find">SELECT a FROM t_item</select>')
        self.java('C', 'private final ItemMapper itemMapper = null;\n@GetMapping("/x") public String x() { itemMapper.find(); return prefix + "x"; }\n'
                       '@GetMapping("/y") @ResponseBody public String y() { return itemMapper.find(); }', '@Controller\n')
        self.write('src/main/java/a/ItemMapper.java', 'package a;\npublic interface ItemMapper { String find(); }\n')
        reasons = ' '.join(self.reasons('t_item'))
        self.assertIn('C.x が返す画面名', reasons)
        self.assertNotIn('C.y', reasons)

    def test_view_names_with_a_prefix_field(self):
        self.java('C', 'private String prefix = "item";\n@GetMapping("/edit") public String edit() { return prefix + "/edit"; }', '@Controller\n')
        self.write('src/main/resources/templates/item/edit.html', 'x')
        result = impact.investigate(self.root, 'item/edit')
        self.assertIn('/edit（item/edit）', names(result, 'screens'))
        self.assertEqual([], result['unresolved'])

    def test_many_rows_of_one_kind_are_folded(self):
        self.write('db/data.sql', 'INSERT INTO t_item VALUES (1);\n' * 30)
        rows = impact.investigate(self.root, 't_item')['found']['db']
        self.assertEqual(['db/data.sql:1'], [r['place'] for r in rows])
        self.assertIn('30 か所', rows[0]['reason'])
        for i in range(12):
            self.write(f'src/main/resources/templates/p{i}.html', '<div th:replace="~{head :: x}"></div>')
        self.write('src/main/resources/templates/head.html', 'x')
        self.assertIn('共用部品 head を使うほかの 11 画面', names(impact.investigate(self.root, 'p0'), 'screens'))
        self.assertEqual(13, len(impact.investigate(self.root, 'head')['found']['screens']))

    def test_jsp_includes_and_shift_jis_sources(self):
        self.write('src/main/webapp/WEB-INF/jsp/item/list.jsp', '<%@ include file="../common/header.jsp" %>\n<jsp:include page="${menu}"/>\n')
        self.write('src/main/webapp/WEB-INF/jsp/common/header.jsp', 'x')
        self.write('src/main/webapp/WEB-INF/jsp/other.jsp', '<jsp:include page="/WEB-INF/jsp/common/header.jsp"/>')
        self.write('src/main/java/a/C.java', 'package a;\n/** 一覧 */\n@Controller public class C {\n@GetMapping("/items") String list() { return "item/list"; }\n}\n', 'cp932')
        result = impact.investigate(self.root, '/items')
        self.assertLessEqual({'テンプレート item/list', 'テンプレート common/header', 'テンプレート other'}, names(result, 'screens'))
        self.assertTrue(any('取り込む部品' in u['reason'] for u in result['unresolved']))

    def test_implementations_below_an_abstract_class_are_followed(self):
        self.write('src/main/java/a/Finder.java', 'package a;\npublic interface Finder { String find(); }\n')
        self.write('src/main/java/a/Base.java', 'package a;\nabstract class Base implements Finder { }\n')
        self.java('Impl', '', '')
        self.write('src/main/java/a/Impl.java', 'package a;\nclass Impl extends Base { public String find() { return "SELECT a FROM t_item"; } }\n')
        self.java('User', 'private final Finder finder = null; String use() { return finder.find(); }')
        self.assertIn('User.use', names(impact.investigate(self.root, 't_item'), 'java'))

    def test_save_writes_only_below_target(self):
        self.mapper('<select id="find">SELECT a FROM t_item</select>')
        code, out, _err = self.run_cli('t_item', '--save')
        self.assertEqual(0, code)
        self.assertIn('target/impact/t_item.md', out)
        self.assertIn('# 影響調査：t_item（表）', (self.root / 'target/impact/t_item.md').read_text(encoding='utf-8'))
        code, out, _err = self.run_cli('t_item', '--json')
        self.assertEqual('t_item', json.loads(out)['target'])


class SampleCopy(unittest.TestCase):
    def test_the_report_does_not_read_its_own_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'app'
            shutil.copytree(LEGACY, root)
            first = impact.investigate(root, 't_order')
            (root / 'target/impact').mkdir(parents=True)
            (root / 'target/impact/t_order.md').write_text(impact.markdown(first), encoding='utf-8')
            self.assertEqual(first['found'], impact.investigate(root, 't_order')['found'])


if __name__ == '__main__':
    unittest.main()
