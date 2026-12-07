variable "account_id" {
  type        = string
  description = "Conta do LAB conferida pelo Identity Guard."
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Conta esperada inválida."
  }
}
variable "owner" {
  description = "Responsável pelo LAB e pela solicitação de cleanup."
  type        = string
  validation {
    condition     = length(trimspace(var.owner)) > 0
    error_message = "Owner obrigatório."
  }
}
variable "boundary_arn" {
  type        = string
  description = "Boundary de workload existente aprovada pela plataforma, em /ecel/."
  validation {
    condition     = startswith(var.boundary_arn, "arn:aws:iam::${var.account_id}:policy/ecel/")
    error_message = "Boundary deve pertencer ao path ECEL da conta aprovada."
  }
}
variable "package_path" {
  type        = string
  description = "ZIP local reprodutível dos handlers."
}
variable "web_path" {
  type        = string
  description = "Diretório do build do frontend (web/dist), gerado sem credenciais cloud."
}
