package com.example.legacy.customer;

import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.example.legacy.TestDatabase;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.jdbc.Sql;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest
@AutoConfigureMockMvc
@Import(TestDatabase.class)
@Sql("/test-data.sql")
@DisplayName("S02 顧客詳細・S03 月次売上")
class CustomerControllerTest {
    private final MockMvc mvc;

    @Autowired
    CustomerControllerTest(MockMvc mvc) {
        this.mvc = mvc;
    }

    @Test
    @DisplayName("顧客の注文一覧と最終注文日を表示する")
    void showsOrdersOfTheCustomer() throws Exception {
        mvc.perform(get("/customers/C001"))
                .andExpect(status().isOk())
                .andExpect(content().string(containsString("<span id=\"last-order-date\">2027-01-01</span>")))
                .andExpect(content().string(containsString("A001")));
        mvc.perform(get("/customers/C001/name")).andExpect(content().string(containsString("架空商事")));
        mvc.perform(get("/customers/C999")).andExpect(status().isNotFound());
    }

    @Test
    @DisplayName("月次売上は削除済みを除いて集計する")
    void showsMonthlySales() throws Exception {
        mvc.perform(get("/summary")).andExpect(content().string(containsString("<td>2026-12</td><td>9000</td>")));
    }
}
