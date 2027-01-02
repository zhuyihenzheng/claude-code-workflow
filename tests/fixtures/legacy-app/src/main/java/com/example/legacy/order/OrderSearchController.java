package com.example.legacy.order;

import jakarta.validation.Valid;

import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.validation.BindingResult;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.RequestMapping;

@Controller
@RequestMapping("/orders")
public class OrderSearchController {
    private static final String VIEW = "order/search";

    private final OrderSearchService orderSearchService;

    public OrderSearchController(OrderSearchService orderSearchService) {
        this.orderSearchService = orderSearchService;
    }

    @GetMapping
    public String search(@Valid @ModelAttribute("form") OrderSearchForm form, BindingResult result, Model model) {
        if (result.hasErrors()) {
            return VIEW;
        }
        model.addAttribute("orders", orderSearchService.search(form));
        model.addAttribute("count", orderSearchService.count(form));
        return VIEW;
    }
}
