package com.example.legacy.order;

import java.util.List;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface OrderMapper {
    List<Order> search(@Param("form") OrderSearchForm form);

    int count(@Param("form") OrderSearchForm form);

    List<Order> findByCustomer(@Param("customerId") String customerId);
}
