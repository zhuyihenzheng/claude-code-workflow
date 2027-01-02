---
paths:
  - "**/src/main/resources/templates/**"
---

# Thymeleaf 編集ルール（テンプレートの編集時のみ読み込む）

- **出力**：`th:text` または `[[...]]` を使う。`th:utext` と `[(...)]` はエスケープしないため使わない。〔guard: thymeleaf-no-utext〕URL は `@{...}` で組み立て、文字列を連結しない。
- **フォーム**：`<form th:object="${form}">` と `th:field="*{項目名}"` を使う。`th:field` は `id`・`name`・`value` と選択状態を出力するため、同じ属性を手で重ねて書かない。項目名は Controller が受け取るフォームクラスのプロパティと一致させる。一致しない場合、`th:field` は表示時にエラーになるが、手書きの `name` は何も起きずに値が失われる。
- **入力チェックの再表示**：エラーは `th:errors="*{項目名}"`（または `#fields.hasErrors`）で項目の近くに出し、入力した値を画面に残す。Controller の引数は `@Valid`（または `@Validated`）のフォーム、直後に `BindingResult` の順にする。順序が違うと 400 になる。
- **メッセージ**：文言をテンプレートに直接書かず `#{メッセージID}` を使う。定義がないと `??E101_ja??` と表示される。
- **共用 fragment**：`th:replace="~{パス :: 名前(引数)}"` で取り込む。変更する前に `python scripts/impact.py <テンプレート名>` で使っている画面を確認し、すべての画面で動作を確かめる。一部の画面だけの変更は引数で分ける。
- **CSRF**：Spring Security を使う場合、`th:action` を付けたフォームにだけトークンが自動で入る。`action` を直接書いたフォームは 403 になる。
- 必要最小限の修正とする。画面全体の並べ替えや記法の一括変更をついでに行わない。
- **検証**：テンプレートの誤りはコンパイルでは見つからない。MockMvc のテストは描画までを確認できるが、JavaScript と実際の送信は確認できない。`config/page-check.json` にケースを追加し、`scripts/page-check.mjs`（`python scripts/verify.py` から実行される）で確認する。期待値は設計書から取る。
