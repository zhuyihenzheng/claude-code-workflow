package com.example.legacy.order;

import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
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
@DisplayName("S01 注文検索")
class OrderSearchControllerTest {
    private final MockMvc mvc;

    @Autowired
    OrderSearchControllerTest(MockMvc mvc) {
        this.mvc = mvc;
    }

    @Test
    @DisplayName("条件に合う注文と件数を表示し、入力した条件を画面に残す")
    void showsMatchingOrders() throws Exception {
        mvc.perform(get("/orders").param("customerName", "架空").param("status", "NEW"))
                .andExpect(status().isOk())
                .andExpect(content().string(containsString("A002")))
                .andExpect(content().string(containsString("2026/12/01")))
                .andExpect(content().string(not(containsString("A003"))))
                .andExpect(content().string(containsString("<span id=\"count\">1</span>")))
                .andExpect(content().string(containsString("value=\"架空\"")));
    }

    @Test
    @DisplayName("該当がないときは I101 を表示する")
    void showsAMessageWhenNothingMatches() throws Exception {
        mvc.perform(get("/orders").param("customerName", "存在しない"))
                .andExpect(content().string(containsString("該当する注文はありません")));
    }

    @Test
    @DisplayName("顧客名が 41 文字のときは E101 を表示し、検索しない")
    void rejectsALongCustomerName() throws Exception {
        mvc.perform(get("/orders").param("customerName", "あ".repeat(41)))
                .andExpect(content().string(containsString("顧客名は 40 文字以内で入力してください")))
                .andExpect(content().string(not(containsString("id=\"result\""))));
    }

    @Test
    @DisplayName("CSV は画面と同じ条件で出力する")
    void csvUsesTheSameConditions() throws Exception {
        mvc.perform(get("/orders/csv").param("status", "NEW"))
                .andExpect(status().isOk())
                .andExpect(content().string("注文番号,注文日,状態,金額\r\nA003,2026-12-15,NEW,3000\r\nA002,2026-12-01,NEW,2000"));
    }
}
