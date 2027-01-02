package com.example.legacy.order;

import java.util.List;

import org.springframework.stereotype.Service;

@Service
public class OrderSearchServiceImpl implements OrderSearchService {
    private final OrderMapper orderMapper;

    public OrderSearchServiceImpl(OrderMapper orderMapper) {
        this.orderMapper = orderMapper;
    }

    @Override
    public List<Order> search(OrderSearchForm form) {
        return orderMapper.search(form);
    }

    @Override
    public int count(OrderSearchForm form) {
        return orderMapper.count(form);
    }
}
