package com.example.legacy.common;

import java.util.List;
import java.util.Map;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

@Mapper
public interface SummaryMapper {
    List<Map<String, Object>> monthlySales();

    List<Map<String, Object>> dump(@Param("table") String table);
}
