package com.example.legacy.batch;

import java.time.LocalDate;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** 日次売上の集計。MyBatis ではなく JdbcTemplate で SQL を発行している。 */
@Component
public class DailySalesBatch {
    private final JdbcTemplate jdbcTemplate;

    public DailySalesBatch(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Scheduled(cron = "0 0 2 * * *")
    public void run() {
        aggregate(LocalDate.now().minusDays(1));
    }

    public long aggregate(LocalDate day) {
        Long total = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(amount), 0) FROM t_order"
                        + " WHERE order_date = ? AND delete_flg = '0'", Long.class, day);
        return total == null ? 0 : total;
    }
}
