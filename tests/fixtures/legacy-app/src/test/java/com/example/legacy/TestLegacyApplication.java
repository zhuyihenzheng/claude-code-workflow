package com.example.legacy;

import javax.sql.DataSource;

import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;

/** 画面確認用の起動クラス（./mvnw spring-boot:test-run）。合成データを入れたテスト用データベースで起動する。 */
public class TestLegacyApplication {
    public static void main(String[] args) {
        SpringApplication.from(LegacyApplication::main).with(TestDatabase.class, SampleData.class).run(args);
    }

    @TestConfiguration(proxyBeanMethods = false)
    static class SampleData {
        @Bean
        ApplicationRunner loadSampleData(DataSource dataSource) {
            return args -> new ResourceDatabasePopulator(new ClassPathResource("test-data.sql")).execute(dataSource);
        }
    }
}
