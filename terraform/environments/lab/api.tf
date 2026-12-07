module "api" {
  source                  = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/http-api-lambda?ref=4b0f76fe04b553159ad07ea8b9641024464ac761"
  name                    = "${local.prefix}-api"
  access_log_group_name   = "/aws/apigateway/${local.prefix}"
  stage_name              = "lab"
  route_key               = "POST /shipment-events"
  function_name           = module.function["ingest"].function_name
  function_invoke_arn     = module.function["ingest"].invoke_arn
  permission_statement_id = "ApiShipmentPost"
  source_account          = var.account_id
  throttling_rate_limit   = 5
  throttling_burst_limit  = 10
  cors = {
    allow_origins = [local.web_origin]
    allow_methods = ["GET", "POST"]
    allow_headers = ["authorization", "content-type", "x-amz-date", "x-amz-security-token"]
  }
}
# Rotas de consulta da mesma HTTP API, compostas no root. Mesmo stage, throttling e access log do módulo.
resource "aws_apigatewayv2_integration" "query" {
  api_id                 = module.api.api_id
  integration_type       = "AWS_PROXY"
  integration_uri        = module.function["query"].invoke_arn
  payload_format_version = "2.0"
}
resource "aws_apigatewayv2_route" "query" {
  api_id             = module.api.api_id
  route_key          = "GET /shipments/{shipment_id}"
  authorization_type = "AWS_IAM"
  target             = "integrations/${aws_apigatewayv2_integration.query.id}"
}
resource "aws_apigatewayv2_route" "collection" {
  for_each = {
    history = "GET /shipments/{shipment_id}/events"
    list    = "GET /shipments"
  }
  api_id             = module.api.api_id
  route_key          = each.value
  authorization_type = "AWS_IAM"
  target             = "integrations/${aws_apigatewayv2_integration.query.id}"
}
# Cobre a consulta individual e o histórico: o curinga do source_arn também casa com a barra.
resource "aws_lambda_permission" "query" {
  statement_id   = "ApiShipmentGet"
  action         = "lambda:InvokeFunction"
  function_name  = module.function["query"].function_name
  principal      = "apigateway.amazonaws.com"
  source_arn     = "${module.api.execution_arn}/lab/GET/shipments/*"
  source_account = var.account_id
}
resource "aws_lambda_permission" "list" {
  statement_id   = "ApiShipmentList"
  action         = "lambda:InvokeFunction"
  function_name  = module.function["query"].function_name
  principal      = "apigateway.amazonaws.com"
  source_arn     = "${module.api.execution_arn}/lab/GET/shipments"
  source_account = var.account_id
}
module "dlq_alarm" {
  source     = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/dlq-alarm?ref=0b0aebb9c283b6ab96e11555a110efe64e91b83f"
  for_each   = { processing = module.queue.dlq_name, delivery = module.events.dead_letter_queue_name }
  alarm_name = "${local.prefix}-${each.key}-dlq"
  queue_name = each.value
}
