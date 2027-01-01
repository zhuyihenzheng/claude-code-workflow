# GitHub Copilot で使う場合の設定（人向け）

このテンプレートの大半は GitHub Copilot でもそのまま使える。Copilot が読み込むもの、読み込まないもの、人がリポジトリの設定画面で行う作業をまとめる。

## Copilot がそのまま読み込むもの

| ファイル | Copilot の機能 |
|---|---|
| `.github/copilot-instructions.md` | Chat、クラウドエージェント、コードレビュー |
| `.github/instructions/*.instructions.md`（`.claude/rules/` から生成） | クラウドエージェント、GitHub.com のコードレビュー、CLI、VS Code・Visual Studio・JetBrains・Xcode の Chat。Eclipse の Chat は読み込まない |
| `AGENTS.md` | クラウドエージェント、GitHub.com のコードレビュー、CLI、VS Code の Chat。**Visual Studio、JetBrains、Eclipse の Chat は読み込まない**ため、要点を `copilot-instructions.md` にも書いている |
| `CLAUDE.md` | クラウドエージェント、GitHub.com のコードレビュー、CLI。補足は Claude Code 専用と明記している |
| `REVIEW.md` | コードレビュー（人と Claude Code の code-reviewer も同じ基準を使う） |
| `.claude/skills/`（`legacy-change`、`change-flow`、`spring-endpoint`、`correct`、`feature-map`、`knowledge`） | クラウドエージェント、コードレビュー、CLI、IDE のエージェントモード（IDE はバージョンによる） |
| `scripts/verify.py`、`impact.py`、`change_record.py`、`guard.py`、`./mvnw verify`（ArchUnit、PMD）、`specs-ai/` の Markdown | ツールに依存しない。CI の判定は Copilot が作った PR にも同じく適用される |

読み込みの範囲は GitHub の公式の一覧（<https://docs.github.com/en/copilot/reference/custom-instructions-support>、2026-10 時点）による。変わることがあるため、使う IDE の行を確認する。

## Claude Code と Copilot の間で作業を引き継ぐ

どちらで始めてもよい。会話の内容は相手に渡らないため、ファイルで渡す。

1. 渡す側：`docs/changes/<名前>.md`（改修記録）の「次にすること」に、終わったこと、残っていること、分かった注意点を書き、途中のコードと一緒にコミットする。
2. 受け取る側：「`docs/changes/<名前>.md` を読んで、`legacy-change` skill の手順で続きから進めて」と依頼する。
3. 検証はどちらも `python scripts/verify.py`。`--status` で、手元の結果が今のコードに対するものかを確かめられる。

影響調査、テスト、検証のコマンド自体はモデルを呼び出さない。AI が使うのは、結果を読んで判断し、実装する分である。

## 人が設定するもの

1. **コンテンツ除外**（Copilot Business / Enterprise）：`config/copilot/content-exclusion.yml` の内容を、リポジトリの Settings → Copilot → Content exclusion に貼る。`.env`、認証情報、Excel 原本を Copilot の文脈から外す。反映まで最大 30 分かかる。ファイルシステムの安全境界ではないため、機密情報をリポジトリに置かないことが前提である。
2. **クラウドエージェントの環境（任意。クラウドエージェントを使う場合だけ）**：既定では導入しない。使う場合は、インストーラーに `--with-copilot-cloud-agent` を付けて `.github/workflows/copilot-setup-steps.yml.example` を入れ、`copilot-setup-steps.yml` に名前を変えてデフォルトブランチにマージする。Python（`xlsx2ai.py` の依存）、Playwright と Chromium、Maven の依存関係が、エージェントの作業開始前に用意される。IDE の Copilot だけを使う場合は不要。
3. **人の承認が必須の範囲**：`.github/CODEOWNERS.example` を `.github/CODEOWNERS` に名前を変えて `@OWNER` を置き換え、ブランチ保護で「Require review from Code Owners」を有効にする。guard のルール・ベースライン・例外、ArchUnit と PMD のルール、AI へのルールの変更に、人の承認が必要になる。

## Copilot には効かないもの

- `.claude/settings.json` の allow／deny／ask（コマンドの許可、`.env` と Excel 原本の読み取り禁止、ベースライン更新の確認）。読み取りは上記 1、ルールとベースラインの変更は上記 3、合否は CI とブランチ保護で代替する。
- `.claude/agents/code-reviewer.md` のサブエージェント。Copilot はコードレビューが `REVIEW.md` を読む（Copilot CLI は `.claude/agents/` のエージェントも読み込む）。
- `.mcp.json` の MCP サーバー。Copilot で MCP を使う場合は Copilot 側で別に設定する。
