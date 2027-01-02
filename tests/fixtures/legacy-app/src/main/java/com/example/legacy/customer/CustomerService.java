package com.example.legacy.customer;

import java.time.LocalDate;
import java.util.List;

import com.example.legacy.order.Order;
import com.example.legacy.order.OrderMapper;

import org.springframework.stereotype.Service;

@Service
public class CustomerService {
    private final CustomerMapper customerMapper;
    private final OrderMapper orderMapper;

    public CustomerService(CustomerMapper customerMapper, OrderMapper orderMapper) {
        this.customerMapper = customerMapper;
        this.orderMapper = orderMapper;
    }

    public Customer findCustomer(String customerId) {
        return customerMapper.findById(customerId);
    }

    public LocalDate lastOrderDate(String customerId) {
        return customerMapper.findLastOrderDate(customerId);
    }

    public List<Order> orders(String customerId) {
        return orderMapper.findByCustomer(customerId);
    }
}
