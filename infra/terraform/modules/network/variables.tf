variable "prefix" {
  type = string
}

variable "region" {
  type = string
}

variable "vpc_cidr" {
  type = string
}

variable "private_subnet_cidr" {
  type = string
}

variable "availability_zone" {
  type    = string
  default = null
}

variable "enable_test_network" {
  type = bool
}

variable "interface_endpoint_services" {
  type = list(string)
}
