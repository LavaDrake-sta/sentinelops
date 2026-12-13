variable "region" {
  description = "AWS region. il-central-1 (Tel Aviv) must be enabled in the account first."
  type        = string
  default     = "il-central-1"
}

variable "project" {
  description = "Name prefix for every resource."
  type        = string
  default     = "sentinelops"
}

variable "admin_cidr" {
  description = <<-EOT
    The only network allowed to open the dashboard and the management API, e.g. your
    home IP as "203.0.113.7/32". Until Phase 8 adds login, the management API has no
    authentication, so it must never be open to the whole internet.
  EOT
  type        = string

  validation {
    condition     = can(cidrhost(var.admin_cidr, 0)) && var.admin_cidr != "0.0.0.0/0"
    error_message = "admin_cidr must be a valid CIDR and must not be 0.0.0.0/0."
  }
}

variable "alert_email" {
  description = "Where AWS Budgets sends cost alerts."
  type        = string
}

variable "admin_email" {
  description = "Sign-in email of the first dashboard admin (defaults to alert_email)."
  type        = string
  default     = null
}

variable "monthly_budget_usd" {
  description = "Monthly cost alert threshold in USD."
  type        = number
  default     = 15
}

variable "web_server_count" {
  description = "Number of monitored web servers (agents enroll into one group)."
  type        = number
  default     = 2

  validation {
    condition     = var.web_server_count >= 1 && var.web_server_count <= 5
    error_message = "web_server_count must be between 1 and 5."
  }
}

variable "control_plane_instance_type" {
  description = "Runs PostgreSQL, the API, the dashboard and Caddy. 2 GB RAM is the practical minimum."
  type        = string
  default     = "t3.small"
}

variable "web_instance_type" {
  description = "Monitored servers: nginx + the agent."
  type        = string
  default     = "t3.micro"
}

variable "git_ref" {
  description = "Branch or tag of the repository to deploy."
  type        = string
  default     = "main"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}
