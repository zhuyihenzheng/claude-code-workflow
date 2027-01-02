package com.example.legacy.order;

import java.time.LocalDate;

/** 注文検索の 1 行。 */
public class Order {
    private String orderId;
    private String customerId;
    private String customerName;
    private LocalDate orderDate;
    private String status;
    private long amount;

    public String getOrderId() { return orderId; }
    public void setOrderId(String orderId) { this.orderId = orderId; }
    public String getCustomerId() { return customerId; }
    public void setCustomerId(String customerId) { this.customerId = customerId; }
    public String getCustomerName() { return customerName; }
    public void setCustomerName(String customerName) { this.customerName = customerName; }
    public LocalDate getOrderDate() { return orderDate; }
    public void setOrderDate(LocalDate orderDate) { this.orderDate = orderDate; }
    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }
    public long getAmount() { return amount; }
    public void setAmount(long amount) { this.amount = amount; }
}
