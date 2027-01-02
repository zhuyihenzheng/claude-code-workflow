package com.example.legacy.batch;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.LocalDate;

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
@DisplayName("日次売上の集計")
class DailySalesBatchTest {
    private final DailySalesBatch batch;

    @Autowired
    DailySalesBatchTest(DailySalesBatch batch) {
        this.batch = batch;
    }

    @Test
    @DisplayName("指定日の注文だけを、削除済みを除いて合計する")
    void sumsOneDay() {
        assertThat(batch.aggregate(LocalDate.of(2026, 12, 15))).isEqualTo(3000);
        assertThat(batch.aggregate(LocalDate.of(2026, 12, 16))).isZero();
    }
}
