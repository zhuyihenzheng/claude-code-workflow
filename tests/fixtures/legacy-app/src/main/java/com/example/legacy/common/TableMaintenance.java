package com.example.legacy.common;

import org.springframework.context.ApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/** 保守用。テーブル名と処理クラスを実行時に組み立てるため、静的な検索では利用先が分からない。 */
@Component
public class TableMaintenance {
    private final JdbcTemplate jdbcTemplate;
    private final ApplicationContext context;

    public TableMaintenance(JdbcTemplate jdbcTemplate, ApplicationContext context) {
        this.jdbcTemplate = jdbcTemplate;
        this.context = context;
    }

    public Integer countRows(String name) {
        return jdbcTemplate.queryForObject("SELECT COUNT(*) FROM t_" + name, Integer.class);
    }

    public Object job(String beanName) {
        return context.getBean(beanName);
    }
}
