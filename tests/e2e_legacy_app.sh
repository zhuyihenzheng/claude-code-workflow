#!/usr/bin/env bash
# End-to-end check of the common verification command against the Spring Boot + MyBatis + Thymeleaf sample.
# Needs JDK 21, Maven and Node with playwright installed in the repo root. PostgreSQL is embedded (no Docker).
# Steps: install templates -> configure the screen check -> verify.py passes and its result goes stale after an edit
#        -> a mapper/field mismatch, a broken query and a wrongly bound form field are each caught by a different check
#        -> the full change case (tests/fixtures/legacy-case) from the request to the test report, with four planted mistakes.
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

# --- The full case: add an order date range to the order search -------------------------------------------------
CASE="$REPO/tests/fixtures/legacy-case"
RECORD=docs/changes/注文日範囲.md
git switch -q main && git switch -qc order-date-range

step "Case 1: the record lists every affected file as undecided, and that does not pass"
python scripts/change_record.py new 注文日範囲 --target t_order.order_date --target order/search --target OrderMapper.searchFrom
cp "$RECORD" "$OUT/record-new.md"
expect 1 record-undecided.txt python scripts/change_record.py check
grep -q 'OrderCsvController.java：未判断' "$OUT/record-undecided.txt"
grep -q 'TableMaintenance.java：.*確認結果がない' "$OUT/record-undecided.txt"

step "Case 2: the tests that fix the current behaviour pass on the code before the change"
git apply "$CASE/01-現状を固定するテスト.patch"
expect 0 current.txt python scripts/verify.py --test OrderSearchControllerTest
expect 0 current-sql.txt python scripts/verify.py --test OrderMapperTest

step "Case 3: design documents first; the code does not match them yet"
git apply "$CASE/02-設計書.patch"
expect 1 design-first.txt python scripts/verify.py --only spec
grep -q 'E103' "$OUT/design-first.txt"

step "Case 4: implementation and decisions; a place left out of the record is found"
git apply "$CASE/03-実装.patch"
grep -v 'OrderCsvController.java' "$CASE/改修記録.md" > "$RECORD"
expect 1 record-missing.txt python scripts/change_record.py close 注文日範囲
grep -q 'OrderCsvController.java：記録にない影響箇所' "$OUT/record-missing.txt"
cp "$CASE/改修記録.md" "$RECORD"
expect 0 record-closed.txt python scripts/change_record.py close 注文日範囲

step "Case 5: verify.py passes, and the test report shows the boundary test"
expect 0 case-verify.txt python scripts/verify.py
cat "$OUT/case-verify.txt"
grep -q '画面の動作確認（screen） | ✅ 合格 | テスト 6 件を実行' target/verify/summary.md
grep -q '注文日の範囲は開始日と終了日の当日を含み' target/test-report/単体テスト成績書.md
mkdir -p "$OUT/case" && cp -R target/verify target/page-check target/test-report "$RECORD" "$OUT/case/"
commit case

step "Planted mistake 1: the end date itself is left out"
mutate src/main/resources/mapper/OrderMapper.xml '&lt;= #{form.orderDateTo}' '&lt; #{form.orderDateTo}'
expect 1 mistake-boundary.txt python scripts/verify.py --test OrderMapperTest
grep -q 'byOrderDateIncludingBothEnds' "$OUT/mistake-boundary.txt"
git checkout -q .

step "Planted mistake 2: an existing condition breaks"
mutate src/main/resources/mapper/OrderMapper.xml "LIKE '%' || #{form.customerName} || '%'" "LIKE #{form.customerName} || '%'"
expect 1 mistake-condition.txt python scripts/verify.py --test OrderMapperTest
grep -q 'byTheMiddleOfTheCustomerName' "$OUT/mistake-condition.txt"
git checkout -q .

step "Planted mistake 3: the message differs from the design document"
mutate src/main/resources/messages.properties 'E103=注文日の終了日は開始日以降の' 'E103=注文日の終了日は開始日より後の'
expect 1 mistake-message.txt python scripts/verify.py --only spec
grep -q 'E103' "$OUT/mistake-message.txt"
git checkout -q .

step "Planted mistake 4: the end date field is bound to the start date; only the browser shows it"
mutate src/main/resources/templates/order/search.html '<input type="date" th:field="*{orderDateTo}">' '<input type="date" id="orderDateTo" name="orderDateFrom" th:value="*{orderDateFrom}">'
expect 1 mistake-field.txt python scripts/verify.py
grep -q '合格：ビルドとテスト' "$OUT/mistake-field.txt"
grep -q '失敗：画面の動作確認' "$OUT/mistake-field.txt"
git checkout -q .

printf '\nOK: the common verification command and the full change case on the legacy sample\n'
