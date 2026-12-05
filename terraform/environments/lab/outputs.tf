output "endpoint" {
  description = "URL da rota POST protegida por IAM."
  value       = "${aws_apigatewayv2_api.api.api_endpoint}/lab/shipment-events"
}
