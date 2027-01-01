package com.example.legacy.order;

import java.util.List;

public interface OrderSearchService {
    List<Order> search(OrderSearchForm form);

    int count(OrderSearchForm form);
}
