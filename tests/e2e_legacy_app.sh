#!/usr/bin/env bash
# End-to-end check of the common verification command against the Spring Boot + MyBatis + Thymeleaf sample.
# Needs JDK 21, Maven and Node with playwright installed in the repo root. PostgreSQL is embedded (no Docker).
# Steps: install templates -> configure the screen check -> verify.py passes and its result goes stale after an edit
#        -> a mapper/field mismatch, a broken query and a wrongly bound form field are each caught by a different check.
set -euo pipefail
export LC_ALL=C.UTF-8 LANG=C.UTF-8

REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/workflow-legacy.XXXXXXXX")/legacy-app"
OUT="${E2E_OUTPUT:-$REPO/e2e-output}/legacy"
export NODE_PATH="$REPO/node_modules${NODE_PATH:+:$NODE_PATH}"
step() { printf '\n=== %s\n' "$*"; }
expect() { # expect EXIT_CODE LOG_NAME COMMAND...
  local wanted="$1" log="$OUT/$2" code=0
  shift 2
  "$@" > "$log" 2>&1 || code=$?
  if [ "$code" -ne "$wanted" ]; then cat "$log"; echo "exit $code, expected $wanted: $*"; exit 1; fi
}
mutate() { # mutate FILE OLD NEW: fails when OLD is not there exactly once
  python - "$@" <<'PY'
import sys
from pathlib import Path
path, old, new = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
text = path.read_text(encoding='utf-8')
assert text.count(old) == 1, f'{old} occurs {text.count(old)} times in {path}'
path.write_text(text.replace(old, new), encoding='utf-8')
PY
}
commit() { git add -A && git -c user.name=e2e -c user.email=e2e@example.com commit -qm "$1"; }

mkdir -p "$OUT" && cp -R "$REPO/tests/fixtures/legacy-app" "$WORK"
cd "$WORK"
rm -rf target
git init -q -b main

step "Install the templates; the existing \${table} goes into the guard baseline once, as a person would do"
mvn -B -q -N wrapper:wrapper -Dmaven=3.9.9
python "$REPO/scripts/install.py" project "$WORK" --apply > "$OUT/install.txt"
expect 1 guard-before.txt python scripts/guard.py
grep -q 'SummaryMapper.xml:.*mybatis-no-string-substitution' "$OUT/guard-before.txt"
python scripts/guard.py --init-baseline > /dev/null
commit base

step "Before the screen check is configured it is reported as not run, never as passed (exit 2)"
expect 2 unconfigured.txt python scripts/verify.py --all --quick
grep -q '未実行：画面の動作確認' "$OUT/unconfigured.txt"
python - <<'PY'
import json
from pathlib import Path
path = Path('config/verify.json')
config = json.loads(path.read_text(encoding='utf-8'))
screen = next(c for c in config['checks'] if c['id'] == 'screen')
screen.update(run=['node', 'scripts/page-check.mjs'], junit=['target/page-check/TEST-*.xml'], incomplete_codes=[2],
              app={'run': ['{mvnw}', '-B', '-q', 'spring-boot:test-run'], 'ready': 'http://localhost:8080/orders'})
path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
PY
commit config

step "verify.py --all: every check passes, with evidence"
expect 0 verify-pass.txt python scripts/verify.py --all
cat "$OUT/verify-pass.txt"
cp -R target/verify target/page-check "$OUT/"
grep -q '画面の動作確認（screen） | ✅ 合格 | テスト 4 件を実行' target/verify/summary.md
test -s target/page-check/S01-1.png
expect 0 status.txt python scripts/verify.py --status

step "The result no longer counts after an edit, and counts again when the edit is undone"
SERVICE=src/main/java/com/example/legacy/order/OrderSearchServiceImpl.java
cp "$SERVICE" /tmp/service.orig && echo '// 変更' >> "$SERVICE"
expect 2 stale.txt python scripts/verify.py --status
grep -q '今のコードに対するものではありません' "$OUT/stale.txt"
cp /tmp/service.orig "$SERVICE"
expect 0 status.txt python scripts/verify.py --status

step "One test, without allowing arbitrary Maven commands"
expect 0 single.txt python scripts/verify.py --test 'OrderMapperTest#byCustomerNameAndStatus'
grep -q 'テスト 1 件を実行' "$OUT/single.txt"
expect 2 single-none.txt python scripts/verify.py --test 'OrderMapperTest#noSuchTest'
expect 2 single-bad.txt python scripts/verify.py --test 'OrderMapperTest -DskipTests'

git switch -qc change
step "A field name in the mapper XML that the form class does not have: found without running the application"
mutate src/main/resources/mapper/OrderMapper.xml 'form.status != null' 'form.state != null'
expect 1 mapper.txt python scripts/verify.py --only mybatis
grep -q 'OrderSearchForm に項目 state がない' "$OUT/mapper.txt"
git checkout -q .

step "A broken existing condition: found by the tests on the real database"
mutate src/main/resources/mapper/OrderMapper.xml 'o.status = #{form.status}' 'o.status != #{form.status}'
expect 1 condition.txt python scripts/verify.py --except screen
grep -q '失敗：ビルドとテスト.*失敗' "$OUT/condition.txt"
grep -q '失敗：単体テスト成績書' "$OUT/condition.txt"
grep -q '| 判定 | 不合格 |' target/test-report/単体テスト成績書.md
git checkout -q .

step "A form field bound to another name: the build passes, the browser check finds it"
mutate src/main/resources/templates/order/search.html '<select th:field="*{status}">' '<select id="status" name="state">'
expect 1 field.txt python scripts/verify.py
grep -q '合格：ビルドとテスト' "$OUT/field.txt"
grep -q '失敗：画面の動作確認' "$OUT/field.txt"
git checkout -q .

printf '\nOK: the common verification command on the legacy sample\n'
