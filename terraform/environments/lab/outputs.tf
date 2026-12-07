output "endpoint" {
  description = "URL da rota POST protegida por IAM."
  value       = module.api.route_url
}
output "query_endpoint" {
  description = "URL base da consulta GET protegida por IAM; acrescentar o shipment_id."
  value       = "${trimsuffix(module.api.route_url, "/shipment-events")}/shipments"
}
