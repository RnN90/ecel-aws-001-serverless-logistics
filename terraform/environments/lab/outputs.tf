output "endpoint" {
  description = "URL da rota POST protegida por IAM."
  value       = module.api.route_url
}
output "query_endpoint" {
  description = "URL da listagem e base das consultas GET protegidas por IAM."
  value       = "${trimsuffix(module.api.route_url, "/shipment-events")}/shipments"
}
output "web_url" {
  description = "URL do frontend do LAB."
  value       = local.web_origin
}
output "web_config" {
  description = "config.json público do frontend, conferido no Acceptance."
  value       = local.web_config
}
