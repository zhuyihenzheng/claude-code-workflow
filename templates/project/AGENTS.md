# プロジェクトルール

## チーム共通ルール

このセクションは各システムにそのままコピーし、チームでレビューしたうえで一括して反映する。システムごとの差異は次のセクションに記載し、このセクションをシステムごとに書き換えない。両セクションを合わせて、プロジェクトルールの唯一の正本とする。

### コーディング規約

- レイヤー間の依存は Controller → Service → Mapper/Repository の一方向とする。Controller から永続化層を直接呼び出したり、永続化層のオブジェクトをそのまま公開したりしない。〔guard: controller-no-persistence〕〔ArchUnit: controllers_do_not_use_persistence, services_do_not_depend_on_controllers〕
- DI はコンストラクタインジェクションに統一し、フィールドインジェクションは使用しない。永続化層はプロジェクトで採用している方式を踏襲し、テンプレートに合わせるために JPA を導入しない。〔guard: java-no-field-injection〕〔ArchUnit: no_field_injection〕
- REST の例外はプロジェクトの規約に従って JSON で返す（例：`@RestControllerAdvice`）。画面の例外はビューで処理し（例：`@ControllerAdvice` + ModelAndView）、画面に JSON のエラーレスポンスを返さない。例外を握りつぶさない。〔guard: java-no-empty-catch, java-no-print-stack-trace〕
- テストには JUnit 5 + Mockito を使用する。新規コードには必ずテストを追加し、失敗するテストを先に作成してから実装する。結合テストには Testcontainers を使用する。テストには `@DisplayName` で確認する観点を日本語で書く（単体テスト成績書の「観点」になる）。テストを無効化して通さない。待ち合わせに固定時間の sleep を使わない（テストも本番コードも）。〔guard: test-no-disabled, java-no-thread-sleep, e2e-no-fixed-wait〕
- ビルドにはプロジェクトの Maven Wrapper を使用し、システムにインストールされた mvn は使用しない。

### 進め方（人と AI ツールで共通）

| 場面 | 使うもの |
|---|---|
| 作業の最初 | `docs/knowledge/`（用語集 `glossary.md`、コードマップ `codemap.md`）で、依頼の言葉と修正箇所を引く。続きの作業なら `docs/changes/` の改修記録から始める |
| 既存の表・列・SQL・クラス・画面を変更する前 | `python scripts/impact.py <対象>`（例：`t_order.order_date`、`order/search`）。手順は `legacy-change` skill |
| 設計書と試験書まで含む改修／エンドポイントの追加 | `change-flow` skill／`spring-endpoint` skill |
| 途中の確認 | `python scripts/verify.py --quick`、テスト 1 つは `--test クラス#メソッド` |
| 完了の報告とコミットの前 | `python scripts/verify.py`（結果は `target/verify/summary.md`）。確かめた事実を書き戻す（`knowledge` skill） |
| 人から修正を指示されたとき | `correct` skill |

- 影響調査の「調べきれなかった箇所」は影響なしと扱わず、別の方法で確かめるか人に示す。終了コード 2 は「見つからない」であり「影響なし」ではない。
- 検証の結果は「合格・失敗・未実行・不適用」の 4 つであり、未実行を合格と報告しない。終了コード 0 以外は完了ではない。コードを変えたら実行し直す。
- 完了の報告では、主張ではなく証跡（コマンドと結果、スクリーンショットの保存先、`docs/feature-map/` の機能 ID）を示す。未検証のものは理由とともに示す。
- 期待値は設計書から取る。設計書とコードで同じ値を持つ表（メッセージ一覧など）は `config/spec-sync.json` に登録する。不一致は、正しい側に合わせて直す。

### 画面

ファイルごとの詳しい規約は `.claude/rules/`（Copilot では同じ内容の `.github/instructions/`）にある。自動で読み込まれない場合は、編集する前に該当するファイルを読む。

- JSP は描画だけを担当し、scriptlet を新しく追加しない。出力はコンテキストに応じてエスケープする。〔guard: jsp-no-scriptlet〕〔PMD: NoUnsanitizedJSPExpression〕
- Thymeleaf はエスケープして出力し、フォームは `th:object` + `th:field` で結び付ける。〔guard: thymeleaf-no-utext〕
- HTMX はフラグメントと画面全体を別々のビューにし、共通の CSRF ヘッダーを付ける。`HX-Request` を認証・認可の判断根拠にしない。
- 画面を変更したら、`config/page-check.json`（HTMX は `scripts/htmx-check.mjs`）で実際のブラウザーの描画と操作を確認する。コンパイル、MockMvc、curl の成功だけでは画面を検証したことにならない。

### 決定的チェック

- 規約末尾の〔guard: …〕は `python scripts/guard.py`（ルールは `config/guard/rules.json`。`verify.py` からも実行される）、〔ArchUnit: …〕（`src/test/java/ArchitectureTest.java`）と〔PMD: …〕（`config/pmd/jsp-ruleset.xml`）は `./mvnw verify` が検査する。タグのない規約と、検査できない部分はレビューで確認する。
- 違反は表示された直し方で直し、ルールを弱めない。例外（`config/guard/allow.json`）とベースライン（`config/guard/baseline.json`）は人だけが追加・更新する。件数を縮小する `--update-baseline` は実行してよい。
- 回避策を正当化するコメントやコメントアウトしたコードを残さない。直せない外部の制約は、テストかルールで表し、課題番号を記載する。〔guard: comment-workaround, java-no-commented-out-code〕

### 制約・セキュリティ・データの取り扱い

- SQL に入力値や列名を文字列として埋め込まない。MyBatis は `#{...}` を使い、`${...}` を使わない。〔guard: mybatis-no-string-substitution〕
- `.env*` および認証情報を含むファイルは読み取らず、本番データベースには接続しない。
- 顧客情報、本番データ、API キー・秘密鍵などの認証情報や機密情報を AI ツールに渡さない。貼り付け、アップロード、添付ファイル、ログ、スクリーンショット、外部サービス経由の受け渡しも禁止する。サンプルには合成データを使用し、必要なコンテキストは事前にマスキング・匿名化したうえで、人の目で確認する。
- `src/main/resources/db/migration/` 配下のマージ済みマイグレーションファイルは変更しない。追加するマイグレーションはプロジェクトの手順に従ってレビューし、マージ済みファイルはマイグレーションツールと CI で検証する。
- Excel 設計書（`specs/` の .xlsx/.xlsm）は直接読まず、直接編集しない。`specs-ai/index.md` から必要なシートの Markdown（`sheets/<シート>.md`）だけを読む。再生成と、変更指示（JSON）による修正の手順は `change-flow` skill にある。
- タスクの範囲外のコードを、ついでにリファクタリングしない。既存 JSP の修正は必要最小限とし、独断でテンプレートエンジンを移行しない。

## 本システム固有情報

本システムの事実と TODO のみを記載し、チーム共通ルールを緩和しない。コードからは読み取れない情報を残し、古くなった記載は速やかに更新・削除する。

### 技術スタックと画面構成（バージョンを明記し、該当バージョンのドキュメントを参照する）

- システム名／用途：<!-- TODO -->
- 画面構成：<!-- TODO：Thymeleaf / JSP / HTMX のどれを使用するか。HTMX のサーバー側のビュー技術も明記する -->
- JDK：<!-- TODO：例 21 -->、Spring Boot：<!-- TODO：例 3.5.x -->
- HTMX：<!-- TODO：バージョン（例 2.0.x）。未使用の場合は対象外と記載する -->
- 画面／CSS のパス：<!-- TODO：例 src/main/webapp/、src/main/webapp/static/css/ -->
- データベース／永続化層：<!-- TODO：例 PostgreSQL 16 / MyBatis Mapper。テスト用コンテナのバージョンも記載する -->

### よく使うコマンド（動作を個別に確認してから記載する）

<!-- TODO：テストクラス／メソッド、profile、ポートを置き換える。マルチモジュールの場合はモジュール指定の引数を追加する。 -->

macOS / Linux / WSL：

```bash
./mvnw -q compile
./mvnw test
python3 scripts/verify.py --test OrderServiceTest#createOrder
python3 scripts/verify.py
./mvnw verify
./mvnw spring-boot:run -Dspring-boot.run.profiles=local
```

Windows CMD（Git Bash では `./mvnw.cmd`、PowerShell では `.\mvnw.cmd` を使用。引数は共通）：

```bat
mvnw.cmd -q compile
mvnw.cmd test
py scripts/verify.py --test OrderServiceTest#createOrder
py scripts/verify.py
mvnw.cmd verify
mvnw.cmd spring-boot:run -Dspring-boot.run.profiles=local
```

### 本システムの注意点と動作確認の手順

- 起動／デプロイとポート：<!-- TODO：ローカル起動コマンドが使用できるか。外部 Tomcat/WAR のデプロイコマンド -->
- 参考となる Controller／画面：<!-- TODO：実際のパス。既存画面で踏襲してはいけない実装も記載する -->
- ビューの解決とフラグメントのルーティング：<!-- TODO：ViewResolver のプレフィックス／サフィックス、画面全体／フラグメントのビュー名 -->
- HTMX の入力チェックエラー／セッションに関する仕様：<!-- TODO：200 のエラーフラグメント、または設定済みの 422 swap。未使用の場合は対象外と記載する -->
- 統一検証：<!-- TODO：`config/verify.json` の `screen`（画面の確認）の起動コマンドと `config/page-check.json`。使わない検査は人が削除する -->
- 画面試験：<!-- TODO：`screen-tests/` の有無、アプリケーションの起動方法、データの初期化方法。未導入の場合は対象外と記載する -->
- 画面の動作確認：<!-- TODO：ローカル URL、合成データによるテストアカウントの入手先、主要操作、スクリーンショットの保存先。実際の認証情報は記載しない。HTMX 画面は `scripts/htmx-check.mjs` の実行例をここに記載する -->
