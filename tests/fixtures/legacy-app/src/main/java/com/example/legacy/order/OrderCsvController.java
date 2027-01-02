package com.example.legacy.order;

import java.util.stream.Collectors;

import jakarta.validation.Valid;

import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.RestController;

/** 注文検索と同じ条件の CSV 出力。 */
@RestController
public class OrderCsvController {
    private final OrderSearchService service;

    public OrderCsvController(OrderSearchService service) {
        this.service = service;
    }

    @GetMapping("/orders/csv")
    public ResponseEntity<String> download(@Valid @ModelAttribute OrderSearchForm form) {
        String body = service.search(form).stream()
                .map(o -> String.join(",", o.getOrderId(), o.getOrderDate().toString(), o.getStatus(), String.valueOf(o.getAmount())))
                .collect(Collectors.joining("\r\n"));
        return ResponseEntity.ok().contentType(MediaType.parseMediaType("text/csv; charset=UTF-8"))
                .body("注文番号,注文日,状態,金額\r\n" + body);
    }
}
