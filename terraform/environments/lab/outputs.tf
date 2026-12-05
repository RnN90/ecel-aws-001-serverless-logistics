output "endpoint" {
  description = "URL da rota POST protegida por IAM."
  value       = module.api.route_url
}
