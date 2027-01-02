package com.example.legacy.order;

import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/** 注文検索の検索条件。 */
public class OrderSearchForm {
    @Size(max = 40, message = "{E101}")
    private String customerName;

    @Pattern(regexp = "|NEW|SHIPPED|CANCELLED", message = "{E102}")
    private String status;

    public String getCustomerName() { return customerName; }
    public void setCustomerName(String customerName) { this.customerName = customerName; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
}
