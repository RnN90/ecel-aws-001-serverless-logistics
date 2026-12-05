variable "name" {
  nullable    = false
  type        = string
  description = "Nome da fila standard, com espaço para o sufixo da DLQ."
  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{1,76}$", var.name))
    error_message = "Nome inválido para o par fila e DLQ."
  }
}

variable "consumer_timeout_seconds" {
  nullable    = false
  description = "Timeout da função consumidora em segundos, com batching window zero."
  type        = number
  default     = 5
  validation {
    condition     = var.consumer_timeout_seconds >= 1 && var.consumer_timeout_seconds <= 900 && floor(var.consumer_timeout_seconds) == var.consumer_timeout_seconds
    error_message = "Informe segundos inteiros de 1 a 900."
  }
}

variable "tags" {
  nullable    = false
  type        = map(string)
  description = "Tags do ambiente consumidor."
}
