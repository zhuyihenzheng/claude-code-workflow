package com.example.legacy.order;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;

import com.example.legacy.TestDatabase;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.jdbc.Sql;

@SpringBootTest
@Import(TestDatabase.class)
@Sql("/test-data.sql")
@DisplayName("注文検索の SQL")
class OrderMapperTest {
    private final OrderMapper mapper;

    @Autowired
    OrderMapperTest(OrderMapper mapper) {
        this.mapper = mapper;
    }

    private List<String> ids(OrderSearchForm form) {
        assertThat(mapper.count(form)).as("件数は一覧と一致する").isEqualTo(mapper.search(form).size());
        return mapper.search(form).stream().map(Order::getOrderId).toList();
    }

    private static OrderSearchForm form(String customerName, String status) {
        OrderSearchForm form = new OrderSearchForm();
        form.setCustomerName(customerName);
        form.setStatus(status);
        return form;
    }

    @Test
    @DisplayName("条件なしは削除済みを除く全件を注文日の降順で返す")
    void withoutConditions() {
        assertThat(ids(form(null, null))).containsExactly("A005", "A004", "A003", "A002", "A001");
        assertThat(ids(form("", ""))).hasSize(5);
    }

    @Test
    @DisplayName("顧客名は部分一致、状態は完全一致で、両方の条件を満たすものを返す")
    void byCustomerNameAndStatus() {
        assertThat(ids(form("架空", null))).containsExactly("A005", "A002", "A001");
        assertThat(ids(form(null, "NEW"))).containsExactly("A003", "A002");
        assertThat(ids(form("架空", "NEW"))).containsExactly("A002");
    }
}
