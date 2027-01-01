from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'templates/project/scripts'))
import mybatis_check  # noqa: E402

FORM = 'package a;\npublic class Form extends Base { private String name; private Item item; public boolean isActive() { return true; } }\n'
BASE = 'package a;\npublic class Base { private int page; }\n'
ITEM = 'package a;\npublic record Item(String code, java.time.LocalDate day) { }\n'


class MybatisCheck(unittest.TestCase):
    def problems(self, xml, methods, name='ItemMapper', namespace='a.ItemMapper', unchecked=False, prefix=''):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            java = root / 'src/main/java/a'
            java.mkdir(parents=True)
            for file, text in (('Form', FORM), ('Base', BASE), ('Item', ITEM), (name, f'package a;\npublic interface {name} {{\n{methods}\n}}\n')):
                (java / f'{file}.java').write_text(text, encoding='utf-8')
            (root / 'mapper.xml').write_text(f'<?xml version="1.0"?>\n<!DOCTYPE mapper PUBLIC "-//x" "y">\n{prefix}<mapper namespace="{namespace}">\n{xml}\n</mapper>\n',
                                             encoding='utf-8')
            checker = mybatis_check.Checker(root)
            found = [text for _place, text in checker.run()]
            return (found, checker.unchecked) if unchecked else found

    def test_matching_mapper_and_xml(self):
        self.assertEqual([], self.problems('''
            <resultMap id="item" type="a.Item"><id column="c" property="code"/><result column="d" property="day"/></resultMap>
            <sql id="where"><where><if test="name != null and name.length() > 0 and active">AND n = #{name}</if>
              <if test="item != null and item.code == 'X'">AND c = #{item.code,jdbcType=VARCHAR}</if></where></sql>
            <select id="find" resultMap="item">SELECT * FROM t <include refid="where"/> LIMIT #{page}</select>
            <select id="byIds" resultMap="item"><bind name="like" value="'%' + key + '%'"/>SELECT * FROM t WHERE n LIKE #{like} AND id IN
              <foreach collection="ids" item="id" index="i">#{id}</foreach></select>
            <update id="touch">UPDATE t SET x = #{anything}</update>''', '''
            java.util.List<Item> find(Form form);
            java.util.List<Item> byIds(@Param("ids") java.util.List<String> ids, @Param("key") String key);
            int touch(String id);
            @Select("SELECT 1 FROM t WHERE c = #{code}") int one(Item item);
            default int twice(String id) { return touch(id) + touch(id); }'''))

    def test_every_kind_of_mismatch(self):
        cases = {
            'に対応するメソッドが': ('<select id="gone">SELECT 1</select>', ''),
            'find に対応する SQL がない': ('', 'int find();'),
            '2 回定義': ('<select id="find">SELECT 1</select><select id="find">SELECT 2</select>', 'int find();'),
            'refid="nothing"': ('<select id="find">SELECT 1 <include refid="nothing"/></select>', 'int find();'),
            'resultMap="nothing"': ('<select id="find" resultMap="nothing">SELECT 1</select>', 'int find();'),
            'property="codes"': ('<resultMap id="m" type="a.Item"><result column="c" property="codes"/></resultMap>', ''),
            'Form に項目 nam がない': ('<select id="find">SELECT 1 WHERE n = #{nam}</select>', 'int find(Form form);'),
            'Form に項目 state がない': ('<select id="find">SELECT 1 <if test="form.state != null">x</if></select>', 'int find(@Param("form") Form form);'),
            'Item に項目 cod がない': ('<select id="find">SELECT #{form.item.cod}</select>', 'int find(@Param("form") Form form);'),
            '引数に size がない': ('<select id="find">SELECT #{size}</select>', 'int find(@Param("page") int page, @Param("limit") int limit);'),
            '2 回定義されている（もう 1 つは mapper.xml': ('<select id="find">SELECT 1</select>', '@Select("SELECT 1") int find();'),
        }
        for wanted, (xml, methods) in cases.items():
            with self.subTest(wanted=wanted):
                found = self.problems(xml, methods)
                self.assertEqual(1, len(found), found)
                self.assertIn(wanted, found[0])

    def test_a_namespace_in_the_wrong_package(self):
        self.assertIn('a.ItemMapper の間違い', ' '.join(self.problems('<select id="find">SELECT 1</select>', '', namespace='b.ItemMapper')))

    def test_types_that_cannot_be_read_are_counted_not_reported(self):
        found, unchecked = self.problems('<select id="find">SELECT #{x}</select>', 'int find(java.util.Map<String, Object> map);', unchecked=True)
        self.assertEqual(([], 1), (found, unchecked))

    def test_the_sample_and_documents_that_quote_a_mapper(self):
        self.assertEqual([], mybatis_check.Checker(ROOT / 'tests/fixtures/legacy-app').run())
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'guide.xml').write_text('<document><mapper namespace="a.B"><select id="x">SELECT 1</select></mapper></document>', encoding='utf-8')
            self.assertEqual({}, mybatis_check.Checker(Path(temp)).index.statements)


if __name__ == '__main__':
    unittest.main()
