package com.example.legacy.customer;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.ModelAndView;

@Controller
public class CustomerController {
    private final CustomerService customerService;

    public CustomerController(CustomerService customerService) {
        this.customerService = customerService;
    }

    @GetMapping("/customers/{customerId}")
    public ModelAndView detail(@PathVariable("customerId") String customerId) {
        Customer customer = customerService.findCustomer(customerId);
        if (customer == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        ModelAndView view = new ModelAndView("customer/detail");
        view.addObject("customer", customer);
        view.addObject("lastOrderDate", customerService.lastOrderDate(customerId));
        view.addObject("orders", customerService.orders(customerId));
        return view;
    }

    @GetMapping("/customers/{customerId}/name")
    public ModelAndView name(@PathVariable("customerId") String customerId) {
        return new ModelAndView("customer/name", "customer", customerService.findCustomer(customerId));
    }
}
