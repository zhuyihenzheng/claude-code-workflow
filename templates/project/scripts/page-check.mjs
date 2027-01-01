#!/usr/bin/env node
// 画面の動作確認（Playwright）。通常の画面遷移（Thymeleaf／JSP のフォーム送信）を実際のブラウザーで確認する。
// HTMX のフラグメント置換は scripts/htmx-check.mjs を使用する。
//
//   node scripts/page-check.mjs [config/page-check.json] [--only S01-1]
//
// 確認内容は JSON に書く。期待値は設計書から取り、画面に表示された値を写さない。
//   {"base": "http://localhost:8080",
//    "cases": [{
//      "id": "S01-1", "name": "状態で絞り込む", "source": "docs/design/注文検索.md 1. 検索条件",
//      "open": "/orders",
//      "fill": {"#customerName": "架空"}, "select": {"#status": "NEW"}, "check": ["#agree"],   （任意）
//      "click": "#search",                                        （任意。クリック後に画面遷移が起きることも確認する）
//      "navigation": false,                                       （遷移しない操作の場合だけ書く）
//      "expect": {
//        "path": "/orders", "status": 200,
//        "texts": {"#result tbody td:first-child": ["A003", "A002"]},   一致する要素の文字（件数と順序も一致）
//        "contains": {"#count": "2"}, "absent": {"body": "エラー"},
//        "value": {"#status": "NEW"}                               入力欄に残っている値
//      }}]}
// 次は書かなくても確認する：HTTP 4xx／5xx（status で指定した場合を除く）、コンソールエラー、未定義のメッセージ（??E101_ja??）。
// 証跡は target/page-check/ に置く（ケースごとのスクリーンショットと、verify.py が件数を数える JUnit XML）。
// 終了コード：0 = すべて合格、1 = 不合格がある、2 = 確認できていない（設定の誤り、画面を開けない、ブラウザーがない、ケースがない）。
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parseArgs } from 'node:util';

const OUT = 'target/page-check';
const CASE_KEYS = ['id', 'name', 'source', 'open', 'fill', 'select', 'check', 'click', 'navigation', 'expect'];
const EXPECT_KEYS = ['path', 'status', 'texts', 'contains', 'absent', 'value'];
const HTTP_STATUS_LOG = /^Failed to load resource: the server responded with a status of \d+/;
const MISSING_MESSAGE = /\?\?[\w.-]+\?\?/;

class Incomplete extends Error {}
class Mismatch extends Error {}

function load(path, only) {
  let config;
  try {
    config = JSON.parse(readFileSync(path, 'utf8'));
  } catch (error) {
    throw new Incomplete(`${path} を読めません：${error.message}`);
  }
  const cases = (config.cases ?? []).filter((item) => !only || item.id === only);
  if (!cases.length) throw new Incomplete(only ? `ケース ${only} がありません` : `${path} にケースがありません`);
  const ids = new Set();
  for (const item of config.cases) {
    const unknown = [...Object.keys(item).filter((key) => !CASE_KEYS.includes(key)),
      ...Object.keys(item.expect ?? {}).filter((key) => !EXPECT_KEYS.includes(key))];
    if (unknown.length) throw new Incomplete(`ケース ${item.id}：未知の項目 ${unknown.join('、')}`);
    if (!/^[\w-]+$/.test(item.id ?? '') || ids.has(item.id)) throw new Incomplete(`ケースの id が正しくないか重複しています：${item.id}`);
    ids.add(item.id);
    for (const key of ['name', 'source', 'open']) if (!item[key]) throw new Incomplete(`ケース ${item.id}：${key} がありません`);
    if (!['texts', 'contains', 'absent', 'value'].some((key) => Object.keys(item.expect?.[key] ?? {}).length)) {
      throw new Incomplete(`ケース ${item.id}：expect に画面の内容（texts、contains、absent、value）がありません`);
    }
  }
  return { base: config.base ?? 'http://localhost:8080', cases, timeout: config.timeout ?? 10000 };
}

const clean = (text) => (text ?? '').replace(/\s+/g, ' ').trim();

async function run(page, item, { base, timeout }) {
  const problems = [];
  page.on('console', (message) => {
    if (message.type() === 'error' && !HTTP_STATUS_LOG.test(message.text())) problems.push(`コンソールエラー：${message.text()}`);
  });
  page.on('pageerror', (error) => problems.push(`スクリプトのエラー：${error.message}`));
  let response;
  try {
    response = await page.goto(new URL(item.open, base).href);
  } catch (error) {
    throw new Incomplete(`画面を開けません（アプリケーションは起動していますか）：${error.message.split('\n')[0]}`);
  }
  const one = async (selector) => {
    const count = await page.locator(selector).count();
    if (count !== 1) throw new Mismatch(`操作する要素 ${selector} が ${count} 件ある（1 件であること）`);
    return page.locator(selector);
  };
  for (const [selector, value] of Object.entries(item.fill ?? {})) {
    const field = await one(selector);
    await field.fill(value);
    const kept = await field.inputValue();
    if (kept !== value) throw new Mismatch(`${selector} に入力した値が変わった（入力「${value}」、実際「${kept}」）`);
  }
  for (const [selector, value] of Object.entries(item.select ?? {})) await (await one(selector)).selectOption(value);
  for (const selector of item.check ?? []) await (await one(selector)).check();
  if (item.click) {
    const button = await one(item.click);
    if (item.navigation === false) {
      await button.click();
    } else {
      // Without this, text that was on the page before the click could make a dead button pass.
      const moved = page.waitForResponse((r) => r.request().isNavigationRequest() && r.frame() === page.mainFrame()
        && !(r.status() >= 300 && r.status() < 400), { timeout }).catch(() => null);
      await button.click();
      response = await moved;
      if (!response) throw new Mismatch(`${item.click} をクリックしても画面が遷移しなかった`);
      await page.waitForLoadState('load');
    }
  }
  const expect = item.expect;
  const status = response?.status();
  if (expect.status ? status !== expect.status : status >= 400) problems.push(`HTTP ${status}（期待：${expect.status ?? '正常'}）`);
  if (expect.path && new URL(page.url()).pathname !== expect.path) problems.push(`URL が ${new URL(page.url()).pathname}（期待：${expect.path}）`);

  const mismatches = async () => {
    const found = [];
    for (const [selector, wanted] of Object.entries(expect.texts ?? {})) {
      const actual = (await page.locator(selector).allTextContents()).map(clean);
      if (JSON.stringify(actual) !== JSON.stringify(wanted)) found.push(`${selector} が ${JSON.stringify(actual)}（期待：${JSON.stringify(wanted)}）`);
    }
    for (const [selector, wanted] of Object.entries(expect.contains ?? {})) {
      const actual = (await page.locator(selector).allTextContents()).map(clean);
      for (const text of [wanted].flat()) {
        if (!actual.some((value) => value.includes(text))) found.push(`${selector} に「${text}」がない（実際：${actual.join(' / ').slice(0, 120) || '要素なし'}）`);
      }
    }
    for (const [selector, unwanted] of Object.entries(expect.absent ?? {})) {
      const actual = (await page.locator(selector).allTextContents()).map(clean);
      for (const text of [unwanted].flat()) if (actual.some((value) => value.includes(text))) found.push(`${selector} に表示されてはいけない「${text}」がある`);
    }
    for (const [selector, wanted] of Object.entries(expect.value ?? {})) {
      const fields = page.locator(selector);
      const actual = (await fields.count()) === 1 ? await fields.inputValue() : undefined;
      if (actual !== wanted) found.push(`${selector} の値が「${actual ?? '要素なし'}」（期待：「${wanted}」）`);
    }
    return found;
  };
  let found = await mismatches();
  for (const until = Date.now() + (item.navigation === false ? timeout : 0); found.length && Date.now() < until; found = await mismatches()) {
    await new Promise((resolve) => { setTimeout(resolve, 100); });
  }
  problems.push(...found);
  const missing = MISSING_MESSAGE.exec(await page.locator('body').textContent());
  if (missing) problems.push(`未定義のメッセージが表示されている：${missing[0]}`);
  return problems;
}

const xml = (text) => text.replace(/[<>&"]/g, (c) => `&#${c.charCodeAt(0)};`).replace(/[^\P{Cc}\n]/gu, ' ');

async function main() {
  const { values, positionals } = parseArgs({ allowPositionals: true, options: { only: { type: 'string' } } });
  const config = load(positionals[0] ?? 'config/page-check.json', values.only);
  let chromium;
  try {
    ({ chromium } = createRequire(import.meta.url)('playwright'));
  } catch {
    throw new Incomplete('playwright がありません。`npm install --no-save playwright` と `npx playwright install chromium` を実行してください');
  }
  let browser;
  try {
    browser = await chromium.launch(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } : {});
  } catch (error) {
    throw new Incomplete(`ブラウザーを起動できません：${error.message.split('\n')[0]}`);
  }
  rmSync(OUT, { recursive: true, force: true });
  mkdirSync(OUT, { recursive: true });
  const results = [];
  try {
    for (const item of config.cases) {
      const context = await browser.newContext({ locale: 'ja-JP' });
      const page = await context.newPage();
      page.setDefaultTimeout(config.timeout);
      let problems;
      try {
        problems = await run(page, item, config);
      } catch (error) {
        if (error instanceof Incomplete) throw error;
        problems = [error instanceof Mismatch ? error.message : `操作できない：${error.message.split('\n')[0]}`];
      }
      await page.screenshot({ path: `${OUT}/${item.id}.png`, fullPage: true });
      await context.close();
      results.push({ item, problems });
      console.log(`${problems.length ? 'NG' : 'OK'} ${item.id} ${item.name}（${item.source}）`);
      for (const problem of problems) console.log(`   - ${problem}`);
    }
  } finally {
    await browser.close();
  }
  const failed = results.filter((result) => result.problems.length);
  writeFileSync(`${OUT}/TEST-page-check.xml`, `<testsuite name="page-check" tests="${results.length}" failures="${failed.length}">\n${
    results.map(({ item, problems }) => `<testcase classname="page-check" name="${xml(`${item.id} ${item.name}`)}">${
      problems.length ? `<failure message="${xml(problems.join(' / '))}"/>` : ''}</testcase>`).join('\n')}\n</testsuite>\n`);
  console.log(`${results.length} ケース中 ${failed.length} 件が不合格。スクリーンショット：${OUT}/`);
  return failed.length ? 1 : 0;
}

main().then((code) => process.exit(code), (error) => {
  console.error(error instanceof Incomplete ? `確認未完了：${error.message}` : `確認未完了：${error.stack || error}`);
  process.exit(2);
});
