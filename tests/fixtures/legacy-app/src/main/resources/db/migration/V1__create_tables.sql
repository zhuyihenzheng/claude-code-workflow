CREATE TABLE m_customer (
  customer_id   varchar(8)  PRIMARY KEY,
  customer_name varchar(40) NOT NULL
);

CREATE TABLE t_order (
  order_id    varchar(10) PRIMARY KEY,
  customer_id varchar(8)  NOT NULL REFERENCES m_customer (customer_id),
  order_date  date        NOT NULL,
  status      varchar(10) NOT NULL,
  amount      bigint      NOT NULL,
  delete_flg  char(1)     NOT NULL DEFAULT '0'
);

CREATE INDEX ix_order_date ON t_order (order_date);
