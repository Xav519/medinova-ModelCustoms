variable "prefix" {
  type = string
}

variable "monthly_budget_usd" {
  type = number
}

variable "alert_emails" {
  type = list(string)
}
