# Copilot リポジトリ指示

プロジェクトルールの唯一の正本はルートの `AGENTS.md` であるため、必ず全文を読むこと。IDE の Chat など、利用機能によっては本ファイルだけが読み込まれるため、以下に遵守事項の要約を記載する。ルールの変更時は正本を先に更新し、要約にも反映する。ここで独自のプロジェクトルールを定義しない。

- セキュリティとデータ：`.env*` や認証情報を含むファイルは読み取らず、本番データベースには接続しない。顧客情報、本番データ、API キー・秘密鍵などの認証情報や機密情報を AI ツールに渡さない（ログ、スクリーンショット、添付ファイルも対象）。合成データを使用し、必要なコンテキストは事前にマスキング・匿名化したうえで、人の目で確認する。
- レイヤー構成：Controller → Service → Mapper/Repository とし、コンストラクタインジェクションを使用する。Controller から永続化層を直接呼び出さず、そのオブジェクトをそのまま公開しない。採用済みの永続化方式を踏襲する。
- 検証：完了報告とコミットの前に `python scripts/verify.py` を実行する（途中は `--quick`、テスト 1 つは `--test クラス#メソッド`）。結果は `target/verify/summary.md` に残る。終了コード 0 以外は完了ではなく、「未実行」を合格と報告しない。画面は `config/page-check.json` に確認内容を書き、実際のブラウザーで確認する。HTMX はフラグメントの置換成功とコンソールエラーがないことも確認する。未完了の検証はそのまま報告する。
- JSP：scriptlet の新規追加は禁止する。EL + JSTL を使用し、出力はコンテキストに応じてエスケープする。業務ロジックは Controller/Service に配置し、既存画面の修正は必要最小限とする。
- Thymeleaf：`th:text` でエスケープして出力し、`th:utext` を使わない。フォームは `th:object` + `th:field` を使い、エラー時は入力値を残す。
- MyBatis：値は `#{...}` で渡し、`${...}` を使わない。変更後は `python scripts/mybatis_check.py` で XML とメソッド・項目名の対応を確認する。
- HTMX：画面全体と部分テンプレート（フラグメント）は別々のビューとし、JSP では `:: fragment` を使用しない。`hx-target` の対象が存在することを確認する。422 で再表示する場合は swap 設定を事前に確認し、共通の CSRF ヘッダーを付与する。入力チェックエラー時とセッション失効時も確認し、フラグメントにログイン画面全体を表示しない。`HX-Request` を認証・認可の判断根拠にしない。
- Excel 設計書は直接読まず、`specs-ai/index.md` から必要なシートの Markdown（`sheets/<シート>.md`）だけを参照する。修正は変更指示（JSON）を書いて `scripts/xlsx_patch.py` で適用し、直接編集しない。画面試験の期待値は設計書から取り、`baseline.json` は人だけが更新する。
- 決定的チェック：guard（`verify.py` から実行される）の違反は表示された直し方で直す。`./mvnw verify` の ArchUnit（レイヤー）と PMD（JSP のエスケープ）の失敗も、表示された理由に従って直す。ルールを弱めず、例外（`config/guard/allow.json`）とベースラインを追加しない（人だけが行う）。回避策を正当化するコメントやコメントアウトしたコードを残さない。
- 手順：エンドポイントの追加、改修、人からの修正指示、機能マップ、プロジェクト知識の書き戻しは `.claude/skills/` の skill（`legacy-change`、`change-flow`、`spring-endpoint`、`correct`、`feature-map`、`knowledge`）に従う。Copilot もこのディレクトリの skill を読み込む。
- 改修：既存の表・列・SQL・クラス・画面を変更する前に `python scripts/impact.py <対象>` を実行し（例：`t_order.order_date`）、挙がった箇所を読む。「調べきれなかった箇所」を影響なしと扱わない。リスクに応じた手順は `legacy-change` skill、影響箇所への判断は `docs/changes/` の改修記録（`python scripts/change_record.py`）に残す。続きの作業は、その記録を読んで始める。
- プロジェクト知識：作業の最初に `docs/knowledge/`（用語集・コードマップ）を読み、最後に確かめた事実を書き戻して `python scripts/knowledge_check.py` を実行する。設計書とコードの対応は `python scripts/spec_sync.py` で確認する。単体テスト成績書は `./mvnw test` の後に `python scripts/junit_report.py` で作成し、手で編集しない。
- レビュー：`REVIEW.md` の順序と観点で確認する。証跡から始め、例外（`config/guard/allow.json`）の追加、ベースラインの件数の増加、ルールの削除や緩和はマージ不可として指摘する。
- マージ済みマイグレーションは変更せず、タスクの範囲外のコードをついでにリファクタリングしない。バージョン、画面構成、具体的なコマンドは `AGENTS.md` の「本システム固有情報」を参照し、「チーム共通ルール」を緩和しない。

パス別の詳細ルールは `.claude/rules/` から `.github/instructions/` へ一方向に生成する。生成ファイルを直接編集しない。Copilot の各機能（code review を含む）で `AGENTS.md` も読み込まれるか、どのパス別指示がサポートされるかは、バージョンと利用機能によって異なる。GitHub の公式ドキュメントを確認すること。
