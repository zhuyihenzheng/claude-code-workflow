# コードマップ

## S01 注文検索

- 画面：`src/main/resources/templates/order/search.html`、共通の一覧 `src/main/resources/templates/fragments/order-table.html`
- Controller：`src/main/java/com/example/legacy/order/OrderSearchController.java`、CSV は `src/main/java/com/example/legacy/order/OrderCsvController.java`
- SQL：`src/main/resources/mapper/OrderMapper.xml`
- 設計書：`docs/design/注文検索.md`
- テスト：`src/test/java/com/example/legacy/order/OrderMapperTest.java`、`src/test/java/com/example/legacy/order/OrderSearchControllerTest.java`
- 注意：検索条件は一覧・件数・CSV で共用している。
