# legacy-app

CI で `impact.py` と `verify.py` を試すための、合成データだけの小さな旧システム（Spring Boot + MyBatis + Thymeleaf + PostgreSQL）。

影響調査で見落としやすい箇所を、わざと入れてある：

| 種類 | 場所 |
|---|---|
| 一覧・件数・CSV が共用する SQL 断片 | `OrderMapper.xml` の `searchFrom` |
| 別の画面からの同じ Mapper の利用 | `CustomerService` → `OrderMapper.findByCustomer` |
| 2 つの画面が共用する Thymeleaf の断片 | `fragments/order-table.html` |
| アノテーションに書いた SQL | `CustomerMapper.findLastOrderDate` |
| MyBatis を通らない SQL | `DailySalesBatch`（JdbcTemplate） |
| ビュー経由の参照 | `v_monthly_sales` → `SummaryMapper.monthlySales` |
| 静的には追えない箇所 | `SummaryMapper.dump` の `${table}`、`TableMaintenance` の SQL の組み立てと `getBean` |

`impact.py t_order.order_date` が上の全部を挙げることを `tests/test_impact.py` で確認している。
