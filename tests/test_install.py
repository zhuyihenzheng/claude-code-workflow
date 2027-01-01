import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('install', ROOT / 'scripts/install.py')
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)
PROJECT = ROOT / 'templates/project'


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = install.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='target project ')
        self.addCleanup(temp.cleanup)
        self.target = Path(temp.name)
        (self.target / 'pom.xml').write_text('<project/>', encoding='utf-8')
        (self.target / 'mvnw').write_text('#!/bin/sh\n', encoding='utf-8')

    def kinds(self, **options):
        return {a.rel: a.kind for a in install.plan_project(self.target, **options)}

    def test_dry_run_writes_nothing(self):
        code, out, _ = run('project', self.target)
        self.assertEqual(code, 0)
        self.assertIn('Dry run only', out)
        self.assertFalse((self.target / 'CLAUDE.md').exists())
        self.assertFalse((self.target / '.claude').exists())

    def test_apply_into_empty_project_copies_every_template_byte_for_byte(self):
        run('project', self.target, '--apply', '--with-workflows', '--with-screen-tests', '--with-archunit',
            '--with-copilot-cloud-agent')
        for rel, source in install.template_files(PROJECT):
            with self.subTest(rel=rel):
                self.assertEqual((self.target / rel).read_bytes(), source.read_bytes())
        self.assertNotIn('hooks', json.loads((self.target / '.claude/settings.json').read_text(encoding='utf-8')))
        self.assertEqual(set(self.kinds().values()), {'skip'})

    def test_workflows_are_installed_only_on_request(self):
        workflows = self.target / '.github/workflows'
        code, out, _ = run('project', self.target, '--apply')
        self.assertEqual(code, 0)
        self.assertFalse(workflows.exists())
        self.assertRegex(out, r'optional\s+\.github/workflows/claude\.yml\s+\(.*--with-workflows')
        self.assertEqual(len([line for line in out.splitlines() if line.startswith('optional') and '--with-workflows' in line]), 3)
        self.assertEqual({k for rel, k in self.kinds().items() if rel.startswith('.github/workflows/')}, {'optional'})
        self.assertEqual(set(self.kinds().values()), {'skip', 'optional'})
        run('project', self.target, '--apply', '--with-workflows')
        self.assertTrue((workflows / 'claude.yml').is_file())
        # Once present, a workflow is compared like any other file, with or without the flag.
        self.assertEqual(self.kinds()['.github/workflows/claude.yml'], 'skip')
        (workflows / 'claude.yml').write_text('name: mine\n', encoding='utf-8')
        self.assertEqual(self.kinds()['.github/workflows/claude.yml'], 'conflict')

    def test_archunit_test_is_installed_only_on_request_and_needs_the_pom_dependency(self):
        code, out, _ = run('project', self.target, '--apply')
        self.assertEqual(code, 0)
        self.assertFalse((self.target / 'src/test/java').exists())
        self.assertRegex(out, r'optional\s+src/test/java/ArchitectureTest\.java\s+\(.*--with-archunit')
        code, out, _ = run('project', self.target, '--with-archunit')
        self.assertRegex(out, r'create\s+src/test/java/ArchitectureTest\.java\s+\(add the archunit-junit5 dependency')
        (self.target / 'pom.xml').write_text('<project><artifactId>archunit-junit5</artifactId></project>', encoding='utf-8')
        code, out, _ = run('project', self.target, '--with-archunit', '--apply')
        self.assertRegex(out, r'create\s+src/test/java/ArchitectureTest\.java\n')
        self.assertTrue((self.target / 'src/test/java/ArchitectureTest.java').is_file())

    def test_archunit_in_an_aggregator_root_is_flagged(self):
        pom = ('<project><parent><packaging>jar</packaging></parent><packaging>pom</packaging>'
               '<modules><module>order-web</module></modules><artifactId>archunit-junit5</artifactId></project>')
        (self.target / 'pom.xml').write_text(pom, encoding='utf-8')
        code, out, _ = run('project', self.target, '--with-archunit', '--apply')
        self.assertRegex(out, r'create\s+src/test/java/ArchitectureTest\.java\s+\(the root pom\.xml has packaging pom')
        found = self.doctor()
        self.assertTrue(any(m.startswith('src/test/java/ArchitectureTest.java is in the root module, whose packaging is pom')
                            and lv == 'fail' for m, lv in found.items()), found)
        (self.target / 'pom.xml').write_text(pom.replace('<packaging>pom</packaging>', ''), encoding='utf-8')
        self.assertFalse(any(m.startswith('src/test/java/ArchitectureTest.java is in the root module') for m in self.doctor()))

    def test_copilot_cloud_agent_setup_is_a_separate_opt_in(self):
        setup = self.target / '.github/workflows/copilot-setup-steps.yml.example'
        code, out, _ = run('project', self.target, '--apply', '--with-workflows')
        self.assertEqual(code, 0)
        self.assertFalse(setup.exists(), '--with-workflows alone does not set up the Copilot cloud agent')
        self.assertRegex(out, r'optional\s+\.github/workflows/copilot-setup-steps\.yml\.example\s+\(.*--with-copilot-cloud-agent')
        self.assertTrue((self.target / '.github/workflows/ci.yml.example').is_file())
        run('project', self.target, '--apply', '--with-copilot-cloud-agent')
        self.assertTrue(setup.is_file())
        self.assertEqual(self.kinds()['.github/workflows/copilot-setup-steps.yml.example'], 'skip')

    def test_installed_sync_rules_reports_target_in_sync(self):
        run('project', self.target, '--apply')
        result = subprocess.run([sys.executable, 'scripts/sync_rules.py', '--check'],
                                cwd=self.target, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_screen_tests_are_installed_only_on_request(self):
        code, out, _ = run('project', self.target, '--apply')
        self.assertEqual(code, 0)
        self.assertFalse((self.target / 'screen-tests').exists())
        self.assertRegex(out, r'optional\s+screen-tests/package\.json\s+\(.*--with-screen-tests')
        run('project', self.target, '--apply', '--with-screen-tests')
        package = json.loads((self.target / 'screen-tests/package.json').read_text(encoding='utf-8'))
        # The framework is pinned to a full commit SHA, never to a branch or a version range.
        self.assertRegex(package['devDependencies']['midscene-poc'], r'^github:zhuyihenzheng/midscene-poc#[0-9a-f]{40}$')
        self.assertTrue((self.target / 'screen-tests/.gitignore').is_file())
        self.assertFalse((self.target / '.github/workflows').exists(), 'the two options are independent')

    def test_existing_settings_are_merged_not_overwritten(self):
        settings = self.target / '.claude/settings.json'
        settings.parent.mkdir()
        settings.write_text(json.dumps({
            'model': 'sonnet',
            'hooks': {'Stop': []},
            'permissions': {'allow': ['Bash(npm test)', 'Bash(./mvnw *)'], 'defaultMode': 'default'},
        }), encoding='utf-8')
        action = {a.rel: a for a in install.plan_project(self.target)}['.claude/settings.json']
        self.assertEqual(action.kind, 'merge')
        self.assertIn('broad rule', action.note)
        run('project', self.target, '--apply')
        merged = json.loads(settings.read_text(encoding='utf-8'))
        template = json.loads((PROJECT / '.claude/settings.json').read_text(encoding='utf-8'))
        self.assertEqual(merged['model'], 'sonnet')
        self.assertEqual(merged['hooks'], {'Stop': []})
        self.assertEqual(merged['permissions']['defaultMode'], 'default')
        self.assertEqual(merged['permissions']['disableBypassPermissionsMode'], 'disable')
        self.assertIs(merged['disableClaudeAiConnectors'], True)
        self.assertIs(merged['enableArtifact'], False)
        self.assertEqual(merged['permissions']['allow'][:2], ['Bash(npm test)', 'Bash(./mvnw *)'])
        for key in ('allow', 'deny', 'ask'):
            for rule in template['permissions'][key]:
                self.assertEqual(merged['permissions'][key].count(rule), 1)
        self.assertEqual(self.kinds()['.claude/settings.json'], 'skip')

    def test_existing_hardening_values_win_and_are_reported(self):
        settings = self.target / '.claude/settings.json'
        settings.parent.mkdir()
        settings.write_text(json.dumps({'enableArtifact': True, 'permissions': {'disableBypassPermissionsMode': 'allow'}}),
                            encoding='utf-8')
        action = {a.rel: a for a in install.plan_project(self.target)}['.claude/settings.json']
        merged = json.loads(action.content)
        self.assertIs(merged['enableArtifact'], True)
        self.assertEqual(merged['permissions']['disableBypassPermissionsMode'], 'allow')
        self.assertIs(merged['disableClaudeAiConnectors'], True)
        self.assertIn("'enableArtifact' differs from template; kept existing", action.note)
        self.assertIn('"permissions.disableBypassPermissionsMode" differs', action.note)

    def test_existing_mcp_server_wins(self):
        mcp = self.target / '.mcp.json'
        mcp.write_text(json.dumps({'mcpServers': {
            'playwright': {'command': 'npx', 'args': ['-y', '@playwright/mcp@0.0.1']},
            'other': {'type': 'http', 'url': 'https://example.invalid/mcp'},
        }}), encoding='utf-8')
        action = {a.rel: a for a in install.plan_project(self.target)}['.mcp.json']
        # Nothing to add: the only template server already exists, in the project's own version.
        self.assertEqual(action.kind, 'skip')
        self.assertIn("'playwright' differs", action.note)
        mcp.write_text(json.dumps({'mcpServers': {'other': {'type': 'http', 'url': 'https://example.invalid/mcp'}}}),
                       encoding='utf-8')
        action = {a.rel: a for a in install.plan_project(self.target)}['.mcp.json']
        self.assertEqual(action.kind, 'merge')
        self.assertEqual(set(json.loads(action.content)['mcpServers']), {'other', 'playwright'})

    def test_invalid_json_is_a_conflict_and_left_untouched(self):
        (self.target / '.mcp.json').write_text('{ broken', encoding='utf-8')
        run('project', self.target, '--apply')
        self.assertEqual((self.target / '.mcp.json').read_text(encoding='utf-8'), '{ broken')
        self.assertEqual(self.kinds()['.mcp.json'], 'conflict')

    def test_gitignore_adds_only_missing_rules_before_existing_ones_and_keeps_crlf(self):
        (self.target / '.gitignore').write_bytes(b'target/\r\n.env\r\n')
        run('project', self.target, '--apply')
        text = (self.target / '.gitignore').read_bytes().decode('utf-8')
        self.assertTrue(text.endswith('target/\r\n.env\r\n'))
        self.assertEqual(text.count('.env\r\n'), 1)
        self.assertIn('!.env.example\r\n', text)
        self.assertNotIn('\n', text.replace('\r\n', ''))
        self.assertEqual(self.kinds()['.gitignore'], 'skip')

    def test_gitignore_merge_keeps_existing_negations_effective(self):
        # Appending the template's ".env.*" after "!.env.example" would ignore the file again.
        (self.target / '.gitignore').write_text('.env*\n!.env.example\n', encoding='utf-8')
        (self.target / '.env.example').write_text('KEY=\n', encoding='utf-8')
        run('project', self.target, '--apply')
        lines = (self.target / '.gitignore').read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[-2:], ['.env*', '!.env.example'])
        self.assertLess(lines.index('.env.*'), lines.index('.env*'))
        git = shutil.which('git')
        if git:
            subprocess.run([git, 'init', '-q', str(self.target)], check=True, capture_output=True)
            ignored = subprocess.run([git, 'check-ignore', '-q', '.env.example'], cwd=self.target)
            self.assertEqual(ignored.returncode, 1, '.env.example must stay tracked')
            ignored = subprocess.run([git, 'check-ignore', '-q', '.env.local'], cwd=self.target)
            self.assertEqual(ignored.returncode, 0)

    def test_gitignore_merge_keeps_a_leading_bom_first(self):
        (self.target / '.gitignore').write_bytes(b'\xef\xbb\xbftarget/\n')
        run('project', self.target, '--apply')
        data = (self.target / '.gitignore').read_bytes()
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(data.count(b'\xef\xbb\xbf'), 1)

    def test_gitattributes_appends_so_specific_rules_override_a_generic_one(self):
        (self.target / '.gitattributes').write_text('* text=auto eol=crlf\n', encoding='utf-8')
        run('project', self.target, '--apply')
        lines = (self.target / '.gitattributes').read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[0], '* text=auto eol=crlf')
        self.assertIn('mvnw text eol=lf', lines[1:])

    def test_differing_plain_file_is_conflict_and_preserved(self):
        (self.target / 'CLAUDE.md').write_text('# mine\n', encoding='utf-8')
        code, out, _ = run('project', self.target, '--apply')
        self.assertEqual(code, 0)
        self.assertEqual((self.target / 'CLAUDE.md').read_text(encoding='utf-8'), '# mine\n')
        self.assertRegex(out, r'conflict\s+CLAUDE\.md')

    def test_claude_md_without_agents_import_is_flagged(self):
        (self.target / 'CLAUDE.md').write_text('# mine\n', encoding='utf-8')
        note = {a.rel: a for a in install.plan_project(self.target)}['CLAUDE.md'].note
        self.assertIn('@AGENTS.md', note)
        (self.target / 'CLAUDE.md').write_text('@AGENTS.md\n# mine\n', encoding='utf-8')
        note = {a.rel: a for a in install.plan_project(self.target)}['CLAUDE.md'].note
        self.assertNotIn('lacks', note)

    def test_gitattributes_same_pattern_override_is_noted(self):
        (self.target / '.gitattributes').write_text('mvnw text eol=crlf\n', encoding='utf-8')
        action = {a.rel: a for a in install.plan_project(self.target)}['.gitattributes']
        self.assertEqual(action.kind, 'merge')
        self.assertIn("'mvnw' is overridden", action.note)

    def test_non_string_rules_and_legacy_broad_syntax(self):
        settings = self.target / '.claude/settings.json'
        settings.parent.mkdir()
        settings.write_text(json.dumps({'permissions': {'allow': [{'tool': 'Bash'}]}}), encoding='utf-8')
        self.assertEqual(self.kinds()['.claude/settings.json'], 'conflict')
        settings.write_text(json.dumps({'permissions': {'allow': ['Bash(./mvnw:*)']}}), encoding='utf-8')
        note = {a.rel: a for a in install.plan_project(self.target)}['.claude/settings.json'].note
        self.assertIn('broad rule', note)

    @unittest.skipIf(os.name == 'nt', 'symlinks need privileges on Windows')
    def test_symlinked_destination_is_not_written_through(self):
        shared = self.target / 'shared-ignore'
        shared.write_text('x\n', encoding='utf-8')
        (self.target / '.gitignore').symlink_to(shared)
        run('project', self.target, '--apply')
        self.assertEqual(shared.read_text(encoding='utf-8'), 'x\n')
        self.assertEqual(self.kinds()['.gitignore'], 'conflict')

    @unittest.skipIf(os.name == 'nt', 'symlinks need privileges on Windows')
    def test_dangling_symlink_is_a_conflict_and_nothing_is_created_behind_it(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        # One link whose parent exists (a file could be created there) and one whose parent does not.
        (self.target / 'AGENTS.md').symlink_to(Path(outside.name) / 'leak.md')
        (self.target / 'CLAUDE.md').symlink_to(Path(outside.name) / 'missing-dir/CLAUDE.md')
        code, out, _ = run('project', self.target, '--apply')
        self.assertEqual(code, 0)
        self.assertEqual(os.listdir(outside.name), [])
        self.assertRegex(out, r'conflict\s+AGENTS\.md\s+\(destination is a symlink')
        self.assertRegex(out, r'conflict\s+CLAUDE\.md\s+\(destination is a symlink')
        # The rest of the plan is still applied.
        self.assertTrue((self.target / 'scripts/sync_rules.py').is_file())

    def test_unwritable_destination_is_reported_and_the_rest_is_applied(self):
        # ".claude" is a file, so nothing can be created below it.
        (self.target / '.claude').write_text('not a directory\n', encoding='utf-8')
        code, out, _ = run('project', self.target, '--apply')
        self.assertEqual(code, 1)
        self.assertRegex(out, r'error\s+\.claude/settings\.json\s+\(not written: ')
        self.assertIn('could not be written', out)
        self.assertEqual((self.target / '.claude').read_text(encoding='utf-8'), 'not a directory\n')
        self.assertTrue((self.target / 'AGENTS.md').is_file())
        self.assertTrue((self.target / 'scripts/sync_rules.py').is_file())

    def test_diff_option_prints_conflict_differences(self):
        (self.target / 'CLAUDE.md').write_text('# mine\n', encoding='utf-8')
        _, out, _ = run('project', self.target)
        self.assertIn('--diff prints the differences', out)
        self.assertNotIn('--- CLAUDE.md (existing)', out)
        _, out, _ = run('project', self.target, '--diff')
        self.assertIn('--- CLAUDE.md (existing)', out)
        self.assertIn('+++ CLAUDE.md (template)', out)
        self.assertIn('-# mine', out)
        self.assertIn('+@AGENTS.md', out)
        self.assertEqual((self.target / 'CLAUDE.md').read_text(encoding='utf-8'), '# mine\n')

    def test_warns_without_maven_and_refuses_template_repo(self):
        (self.target / 'pom.xml').unlink()
        (self.target / 'mvnw').unlink()
        _, _, err = run('project', self.target)
        self.assertIn('no pom.xml', err)
        self.assertIn('no Maven Wrapper', err)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            install.main(['project', str(ROOT)])

    def doctor(self, run_checks=True, policy=None):
        return {message: level for level, message in install.doctor(self.target, run_checks, policy)}

    def test_doctor_fails_on_a_fresh_install_until_placeholders_are_filled(self):
        run('project', self.target, '--apply')
        code, out, _ = run('doctor', self.target, '--run-checks')
        self.assertEqual(code, 1)
        self.assertRegex(out, r'fail\s+AGENTS\.md: \d+ TODO placeholder')
        self.assertRegex(out, r'warn\s+\.claude/skills/spring-endpoint/SKILL\.md')
        self.assertRegex(out, r'ok\s+CLAUDE\.md imports @AGENTS\.md')
        self.assertRegex(out, r'ok\s+\.github/instructions/ matches')
        for path in (self.target / 'AGENTS.md', self.target / '.claude/skills/spring-endpoint/SKILL.md'):
            path.write_text(path.read_text(encoding='utf-8').replace('<!-- TODO', '<!-- done'), encoding='utf-8')
        code, out, _ = run('doctor', self.target, '--run-checks')
        self.assertEqual(code, 0, out)
        self.assertIn('fail: 0', out)
        self.assertRegex(out, r'warn\s+docs/feature-map/ has no feature files')
        self.assertRegex(out, r'warn\s+AGENTS\.md says ArchUnit checks the layers')
        (self.target / 'docs/feature-map/S01-order-new.md').write_text('# S01 注文登録\n', encoding='utf-8')
        (self.target / 'pom.xml').write_text('<project><artifactId>archunit-junit5</artifactId></project>', encoding='utf-8')
        run('project', self.target, '--apply', '--with-archunit')
        self.assertRegex(out, r'warn\s+no CODEOWNERS')
        (self.target / '.github/CODEOWNERS').write_text('/config/guard/ @org/leads\n', encoding='utf-8')
        (self.target / 'docs/knowledge/glossary.md').write_text('| 用語 | 意味 |\n|---|---|\n| 注文 | 登録するもの |\n',
                                                                encoding='utf-8')
        (self.target / 'docs/msg.md').write_text('| ID | 文言 |\n|---|---|\n| E1 | a |\n', encoding='utf-8')
        (self.target / 'messages.properties').write_text('E1=a\n', encoding='utf-8')
        (self.target / 'config/spec-sync.json').write_text(json.dumps({'checks': [
            {'id': 'm', 'design': {'file': 'docs/msg.md', 'key': 'ID', 'value': '文言'},
             'code': {'files': ['messages.properties'], 'pattern': '^(?P<key>\\w+)=(?P<value>.*)$'}}]}), encoding='utf-8')
        code, out, _ = run('doctor', self.target, '--run-checks')
        self.assertRegex(out, r'ok\s+knowledge: OK')
        self.assertRegex(out, r'ok\s+spec_sync: OK')
        self.assertRegex(out, r'ok\s+ArchitectureTest\.java defines the 3 ArchUnit rule\(s\)')
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r'ok\s+guard passes')
        self.assertRegex(out, r'ok\s+AGENTS\.md tags \d+ guard rule\(s\), all defined')
        # The only warnings left are the remote MCP services the template enables by default, if any.
        remote = {name for name, server in json.loads((PROJECT / '.mcp.json').read_text(encoding='utf-8'))['mcpServers'].items()
                  if server.get('url')}
        warnings = [line for line in out.splitlines() if line.startswith('warn ')]
        self.assertEqual(len(warnings), len(remote), warnings)
        for name in remote:
            self.assertTrue(any(f"'{name}' is a remote service" in line for line in warnings), warnings)

    def test_doctor_reports_missing_claude_entry_and_malformed_settings(self):
        run('project', self.target, '--apply')
        (self.target / 'CLAUDE.md').unlink()
        (self.target / '.mcp.json').write_text('{"mcpServers": ["example"]}', encoding='utf-8')
        (self.target / '.claude/settings.json').write_text('{"permissions": {"allow": 3}}', encoding='utf-8')
        code, out, _ = run('doctor', self.target, '--run-checks')
        self.assertEqual(code, 1)
        for filename in ('CLAUDE.md', '.mcp.json', '.claude/settings.json'):
            self.assertRegex(out, r'fail\s+' + re.escape(filename))
        self.assertIn('guard passes', out)

    def test_doctor_reports_drift_and_risky_configuration(self):
        run('project', self.target, '--apply')
        (self.target / 'CLAUDE.md').write_text('# mine\n', encoding='utf-8')
        rule = self.target / '.claude/rules/jsp.md'
        rule.write_text(rule.read_text(encoding='utf-8') + '\n- 追加ルール\n', encoding='utf-8')
        (self.target / '.claude/settings.json').write_text(json.dumps(
            {'permissions': {'allow': ['Bash(./mvnw *)']}, 'hooks': {'Stop': [{'hooks': []}]}}), encoding='utf-8')
        (self.target / '.mcp.json').write_text(json.dumps({'mcpServers': {
            'docs': {'type': 'http', 'url': 'https://example.invalid/mcp'},
            'loose': {'command': 'npx', 'args': ['-y', 'some-mcp@latest']},
            'pinned': {'command': 'npx', 'args': ['-y', '@scope/some-mcp@1.2.3']}}}), encoding='utf-8')
        found = self.doctor()
        levels = {level: [m for m, lv in found.items() if lv == level] for level in ('warn', 'fail')}
        self.assertTrue(any('without @AGENTS.md' in m for m in levels['fail']))
        self.assertTrue(any('out of sync' in m for m in levels['fail']))
        self.assertTrue(any('broad Maven allow' in m for m in levels['warn']))
        self.assertTrue(any('no Read deny rule for .env' in m for m in levels['warn']))
        self.assertTrue(any('hooks are registered' in m for m in levels['warn']))
        self.assertTrue(any("'docs' is a remote service" in m for m in levels['warn']))
        self.assertTrue(any("'loose' is started with npx without a pinned version" in m for m in levels['warn']))
        self.assertFalse(any("'pinned'" in m for m in found))

    def test_doctor_runs_guard_and_checks_the_rule_ledger(self):
        run('project', self.target, '--apply')
        controller = self.target / 'src/main/java/com/example/OrderController.java'
        controller.parent.mkdir(parents=True)
        controller.write_text('class OrderController {\n    @Autowired\n    private OrderService s;\n}\n', encoding='utf-8')
        agents = self.target / 'AGENTS.md'
        agents.write_text(agents.read_text(encoding='utf-8') + '- 架空の規約。〔guard: no-such-rule, jsp-no-scriptlet〕\n',
                          encoding='utf-8')
        found = self.doctor()
        self.assertEqual(found['guard reports violations (run python3 scripts/guard.py); a person accepts existing '
                               'violations with scripts/guard.py --init-baseline'], 'fail')
        self.assertEqual(found["AGENTS.md tags guard rules that do not exist: ['no-such-rule']"], 'fail')
        rules = self.target / 'config/guard/rules.json'
        rules.write_text('{"rules": [{"id": "x"}]}', encoding='utf-8')
        self.assertTrue(any(m.startswith('guard could not run its rules') and lv == 'fail' for m, lv in self.doctor().items()))
        rules.unlink()
        self.assertEqual(self.doctor()['scripts/guard.py or config/guard/rules.json is missing: corrections stay prose '
                                       'that nothing enforces'], 'warn')

    def test_doctor_checks_archunit_and_pmd_setup_against_agents_md(self):
        run('project', self.target, '--apply', '--with-archunit')
        found = self.doctor()
        self.assertEqual(found['src/test/java/ArchitectureTest.java exists but no pom.xml has the archunit-junit5 dependency '
                               '(config/quality/pom-snippet.xml): test compilation fails'], 'fail')
        snippet = (PROJECT / 'config/quality/pom-snippet.xml').read_text(encoding='utf-8')
        module = self.target / 'order-web'
        (module / 'src/main/webapp').mkdir(parents=True)
        (module / 'src/main/webapp/a.jsp').write_text('<p>${x}</p>\n', encoding='utf-8')
        (module / 'pom.xml').write_text('<project><dependencies/></project>', encoding='utf-8')
        found = self.doctor()
        self.assertTrue(any(m.startswith('AGENTS.md says PMD checks JSP output escaping') and lv == 'warn' for m, lv in found.items()))
        (module / 'pom.xml').write_text(snippet, encoding='utf-8')
        found = self.doctor()
        self.assertEqual(found['ArchitectureTest.java defines the 3 ArchUnit rule(s) AGENTS.md tags'], 'ok')
        self.assertEqual(found['PMD runs the 1 JSP rule(s) AGENTS.md tags'], 'ok')
        test = self.target / 'src/test/java/ArchitectureTest.java'
        test.write_text(test.read_text(encoding='utf-8').replace('no_field_injection', 'renamed'), encoding='utf-8')
        ruleset = self.target / 'config/pmd/jsp-ruleset.xml'
        ruleset.write_text(ruleset.read_text(encoding='utf-8').replace('NoUnsanitizedJSPExpression', 'NoScriptlets'),
                           encoding='utf-8')
        found = self.doctor()
        self.assertEqual(found["AGENTS.md tags ArchUnit rules missing from ArchitectureTest.java: ['no_field_injection']"], 'fail')
        self.assertEqual(found["AGENTS.md tags PMD rules missing from config/pmd/jsp-ruleset.xml: ['NoUnsanitizedJSPExpression']"],
                         'fail')

    def test_doctor_checks_project_knowledge_and_design_to_code_checks(self):
        run('project', self.target, '--apply')
        found = self.doctor()
        self.assertTrue(any(m.startswith('docs/knowledge/ has no glossary or code map yet') and lv == 'warn' for m, lv in found.items()))
        self.assertTrue(any(m.startswith('config/spec-sync.json registers no design-to-code checks') and lv == 'warn'
                            for m, lv in found.items()))
        knowledge = self.target / 'docs/knowledge/codemap.md'
        knowledge.write_text('# コードマップ\n\n- 画面：`src/main/webapp/gone.jsp`\n', encoding='utf-8')
        found = self.doctor()
        self.assertTrue(any(m.startswith('docs/knowledge/ is out of date') and lv == 'fail' for m, lv in found.items()), found)
        knowledge.write_text('# コードマップ\n\n- 設定：`config/spec-sync.json`\n', encoding='utf-8')
        self.assertEqual(self.doctor()['knowledge: OK（1 ファイル）'], 'ok')
        (self.target / 'docs/msg.md').write_text('| ID | 文言 |\n|---|---|\n| E1 | a |\n', encoding='utf-8')
        (self.target / 'messages.properties').write_text('E1=b\n', encoding='utf-8')
        check = {'id': 'm', 'design': {'file': 'docs/msg.md', 'key': 'ID', 'value': '文言'},
                 'code': {'files': ['messages.properties'], 'pattern': '^(?P<key>\\w+)=(?P<value>.*)$'}}
        (self.target / 'config/spec-sync.json').write_text(json.dumps({'checks': [check]}), encoding='utf-8')
        self.assertTrue(any(m.startswith('design documents and code disagree') and lv == 'fail' for m, lv in self.doctor().items()))
        (self.target / 'messages.properties').write_text('E1=a\n', encoding='utf-8')
        self.assertEqual(self.doctor()['spec_sync: OK（1 チェック、1 項目が一致）'], 'ok')

    def test_doctor_checks_that_a_person_owns_the_guard_rules(self):
        run('project', self.target, '--apply')
        example = (self.target / '.github/CODEOWNERS.example').read_text(encoding='utf-8')
        owners = self.target / '.github/CODEOWNERS'
        owners.write_text(example, encoding='utf-8')
        self.assertEqual(self.doctor()['.github/CODEOWNERS still has the @OWNER placeholder'], 'fail')
        owners.write_text(example.replace('@OWNER', '@org/leads'), encoding='utf-8')
        self.assertEqual(self.doctor()['.github/CODEOWNERS covers config/guard/'], 'ok')
        for text, level in (('/config/guard/\n', 'fail'), ('/config/guard/ # @org/leads\n', 'fail'), ('/config/guard/ leads\n', 'fail'),
                            ('* @org/leads\n/config/\n', 'fail'), ('/config/guard/ @org/leads\n/config/guard/allow.json\n', 'fail'),
                            ('*\n/config/guard/ lead@example.com\n', 'ok'), ('* @org/leads # everyone\n', 'ok')):
            with self.subTest(text=text):
                owners.write_text(text, encoding='utf-8')
                found = [lv for m, lv in self.doctor().items() if m.startswith('.github/CODEOWNERS')]
                self.assertEqual(found, [level])
        owners.write_text('/src/ @org/devs\n', encoding='utf-8')
        self.assertTrue(any(m.startswith('.github/CODEOWNERS has no owner for /config/guard/') and lv == 'warn'
                            for m, lv in self.doctor().items()))

    def test_doctor_runs_nothing_from_the_project_unless_asked(self):
        run('project', self.target, '--apply')
        for path in (self.target / 'AGENTS.md', self.target / '.claude/skills/spring-endpoint/SKILL.md'):
            path.write_text(path.read_text(encoding='utf-8').replace('<!-- TODO', '<!-- done'), encoding='utf-8')
        (self.target / 'docs/knowledge/glossary.md').write_text('| 用語 | 意味 |\n|---|---|\n| 注文 | 登録 |\n', encoding='utf-8')
        (self.target / 'config/spec-sync.json').write_text('{"checks": [{"id": "m"}]}', encoding='utf-8')
        names = ('sync_rules', 'guard', 'knowledge_check', 'spec_sync')
        for name in names:
            (self.target / f'scripts/{name}.py').write_text(
                f"import pathlib\npathlib.Path(__file__).with_name('{name}.ran').touch()\n", encoding='utf-8')
        code, out, _ = run('doctor', self.target)
        self.assertEqual(code, 0, out)
        self.assertEqual(list(self.target.rglob('*.ran')), [])
        for name in names:
            self.assertRegex(out, rf'skip\s+not checked: .*scripts/{name}\.py')
        self.assertNotIn('guard passes', out)
        self.assertIn('skip: 4', out)
        self.assertIn('not a full pass', out)
        _, out, _ = run('doctor', self.target, '--run-checks')
        self.assertEqual({p.stem for p in self.target.rglob('*.ran')}, set(names))
        self.assertIn('skip: 0', out)

    def company(self):
        return {m.removeprefix('company policy: '): lv for lv, m in install.doctor(self.target, policy='company')
                if m.startswith('company policy: ')}

    def test_company_policy_requires_the_security_switches(self):
        self.assertEqual(sum(lv == 'fail' for lv in self.company().values()), 3, 'no settings at all')
        settings = self.target / '.claude/settings.json'
        settings.parent.mkdir(exist_ok=True)
        good = {'permissions': {'disableBypassPermissionsMode': 'disable'}, 'disableClaudeAiConnectors': True, 'enableArtifact': False}
        settings.write_text(json.dumps(good), encoding='utf-8')
        self.assertEqual(set(self.company().values()), {'ok'})
        self.assertFalse(any(m.startswith('company policy') for m in self.doctor()), 'only on request')
        for bad, name in (({**good, 'permissions': {}}, 'permissions.disableBypassPermissionsMode'),
                          ({**good, 'disableClaudeAiConnectors': False}, 'disableClaudeAiConnectors'),
                          ({**good, 'enableArtifact': 0}, 'enableArtifact')):
            with self.subTest(name=name):
                settings.write_text(json.dumps(bad), encoding='utf-8')
                failed = [m for m, lv in self.company().items() if lv == 'fail']
                self.assertEqual(len(failed), 1, failed)
                self.assertIn(f'must set {name} to', failed[0])
        settings.write_text(json.dumps(good), encoding='utf-8')
        local = self.target / '.claude/settings.local.json'
        local.write_text('{"enableArtifact": true}', encoding='utf-8')
        self.assertEqual(self.company()['.claude/settings.local.json overrides enableArtifact with true'], 'fail')
        local.write_text('{broken', encoding='utf-8')
        self.assertIn('fail', self.company().values())

    def test_company_policy_rejects_remote_mcp_servers(self):
        path = self.target / '.mcp.json'
        for config, remote in (({'type': 'http', 'url': 'https://mcp.example.com/mcp'}, True),
                               ({'type': 'http', 'url': '${MCP_URL}'}, True),
                               ({'command': 'npx', 'args': ['-y', 'mcp-remote@1.0.0', 'https://mcp.example.com/sse']}, True),
                               ({'type': 'http', 'url': 'http://localhost:3000/mcp'}, False),
                               ({'command': 'npx', 'args': ['-y', '@playwright/mcp@0.0.85', '--isolated']}, False)):
            with self.subTest(config=config):
                path.write_text(json.dumps({'mcpServers': {'x': config}}), encoding='utf-8')
                found = [m for m, lv in self.company().items() if 'MCP' in m and lv == 'fail']
                self.assertEqual(bool(found), remote, found)
                if remote:
                    self.assertIn("'x' is a remote service", found[0])

    def test_doctor_flags_tracked_local_files_and_writes_nothing(self):
        git = shutil.which('git')
        if not git:
            self.skipTest('git not available')
        run('project', self.target, '--apply')
        (self.target / '.env').write_text('SECRET=x\n', encoding='utf-8')
        (self.target / '.env.example').write_text('SECRET=\n', encoding='utf-8')
        (self.target / 'web module').mkdir()
        (self.target / 'web module/.env.local').touch()
        (self.target / 'web module/.env.example').touch()
        subprocess.run([git, 'init', '-q', str(self.target)], check=True, capture_output=True)
        subprocess.run([git, '-C', str(self.target), 'add', '-f', '.env', '.env.example', 'web module'], check=True, capture_output=True)
        before = {p: p.read_bytes() for p in self.target.rglob('*') if p.is_file() and '.git' not in p.parts}
        found = self.doctor()
        self.assertEqual(found["tracked by git but must stay local: ['.env', 'web module/.env.local']"], 'fail')
        self.assertEqual(before, {p: p.read_bytes() for p in self.target.rglob('*') if p.is_file() and '.git' not in p.parts})
        self.assertEqual(install.doctor(self.target / 'scripts')[0][0], 'fail', 'a directory without AGENTS.md')

    def test_user_skills_install_into_claude_dir(self):
        claude = self.target / 'home/.claude'
        run('user', '--claude-dir', claude, '--apply')
        for skill in ('diagnosing-bugs', 'grilling', 'writing-for-agents'):
            self.assertTrue((claude / 'skills' / skill / 'SKILL.md').is_file())
            self.assertTrue((claude / 'skills' / skill / 'LICENSE').is_file())
        self.assertFalse((claude / 'skills/LICENSE-mattpocock-skills').exists())
        self.assertEqual({a.kind for a in install.plan_user(claude)}, {'skip'})


if __name__ == '__main__':
    unittest.main()
