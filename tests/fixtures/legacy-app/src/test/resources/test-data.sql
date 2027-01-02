DELETE FROM t_order;
DELETE FROM m_customer;
INSERT INTO m_customer (customer_id, customer_name) VALUES
  ('C001', '架空商事'), ('C002', 'サンプル工業'), ('C003', '取引なし商店');
INSERT INTO t_order (order_id, customer_id, order_date, status, amount, delete_flg) VALUES
  ('A001', 'C001', '2026-11-30', 'SHIPPED',   1000, '0'),
  ('A002', 'C001', '2026-12-01', 'NEW',       2000, '0'),
  ('A003', 'C002', '2026-12-15', 'NEW',       3000, '0'),
  ('A004', 'C002', '2026-12-31', 'SHIPPED',   4000, '0'),
  ('A005', 'C001', '2027-01-01', 'CANCELLED', 5000, '0'),
  ('A006', 'C001', '2026-12-15', 'NEW',       9999, '1');
