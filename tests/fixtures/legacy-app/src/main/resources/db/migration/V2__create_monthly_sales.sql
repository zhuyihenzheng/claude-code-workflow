CREATE VIEW v_monthly_sales AS
SELECT to_char(order_date, 'YYYY-MM') AS sales_month, SUM(amount) AS total_amount
FROM t_order
WHERE delete_flg = '0'
GROUP BY to_char(order_date, 'YYYY-MM');
