package com.example.legacy.common;

import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Service;

@Service
public class SummaryService {
    private final SummaryMapper summaryMapper;

    public SummaryService(SummaryMapper summaryMapper) {
        this.summaryMapper = summaryMapper;
    }

    public List<Map<String, Object>> monthlySales() {
        return summaryMapper.monthlySales();
    }
}
