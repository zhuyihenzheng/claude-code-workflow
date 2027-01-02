package com.example.legacy.customer;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface CustomerMapper {
    @Select("SELECT customer_id, customer_name FROM m_customer WHERE customer_id = #{customerId}")
    Customer findById(@Param("customerId") String customerId);

    @Select("""
            SELECT MAX(order_date)
            FROM t_order
            WHERE customer_id = #{customerId} AND delete_flg = '0'
            """)
    java.time.LocalDate findLastOrderDate(@Param("customerId") String customerId);
}
