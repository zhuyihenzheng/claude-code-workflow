---
paths:
  - "**/src/main/resources/**/*Mapper.xml"
  - "**/src/main/resources/mapper/**"
  - "**/src/main/java/**/*Mapper.java"
---

# MyBatis 編集ルール（Mapper の編集時のみ読み込む）

- **値の受け渡し**：`#{...}` を使う。`${...}` は文字列をそのまま SQL に埋め込むため使わない。〔guard: mybatis-no-string-substitution〕並び順は `<choose>` で固定の候補から選ぶ。
- **変更前の確認**：`python scripts/impact.py <Mapper>.<SQL ID>`（または `表.列`）で、同じ SQL 断片（`<sql>`）を使う SQL と画面を確認する。一覧、件数、CSV が同じ断片を共用していることが多く、条件は全部に効く。
- **対応関係**：XML の `id` とメソッド名、`#{...}`・`<if test>` の項目名と引数のクラスを一致させる。変更後に `python scripts/mybatis_check.py` を実行する。引数が 2 つ以上の場合は `@Param` を付ける。
- **動的 SQL**：任意の条件は「null と空文字」の両方を考える。`<if test="status != null and status != ''">` のように書く。比較演算子は `&lt;`、`&lt;=` または CDATA で書く。XML の中の `test` では、1 文字の文字列の比較（`flag == '1'`）は文字として扱われ一致しないことがあるため、`'1'.toString()` または二重引用符を使う。
- **期間の条件**：終了日を含むかどうかを設計書で確認する。列が日時型の場合、終了日を含むには「翌日より前」（`&lt;`）とする。`<=` では当日の 0 時以降が漏れる。
- **列の追加・変更**：`resultMap`、`INSERT` の列、`SELECT *` を使っている箇所、ビューも確認する。
- **テスト**：動的 SQL は mock では確認できない。本番と同じ種類のデータベース（Testcontainers または埋め込みの PostgreSQL）で実行し、条件なし・各条件だけ・組み合わせ・境界値・0 件を確かめる。一覧と件数の結果が一致することも確認する。
