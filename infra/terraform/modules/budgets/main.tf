# Cost guardrail (hard rule 7, D-9): $40/month by default. Alerts by email at
# 50% and 80% of ACTUAL spend, and when the FORECAST reaches 100%.
# The first two budgets of an account carry no charge.

locals {
  notifications = {
    actual_50    = { type = "ACTUAL", threshold = 50 }
    actual_80    = { type = "ACTUAL", threshold = 80 }
    forecast_100 = { type = "FORECASTED", threshold = 100 }
  }
}

resource "aws_budgets_budget" "monthly" {
  name         = "${var.prefix}-monthly"
  budget_type  = "COST"
  limit_amount = format("%.2f", var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = local.notifications
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value.threshold
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value.type
      subscriber_email_addresses = var.alert_emails
    }
  }
}
