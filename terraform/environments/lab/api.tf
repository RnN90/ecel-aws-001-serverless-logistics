module "api" {
  source                  = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/http-api-lambda?ref=ee8d6bc121f4ff81bff6e86c6298bbb4242509b4"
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
}
module "dlq_alarm" {
  source     = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/dlq-alarm?ref=ee8d6bc121f4ff81bff6e86c6298bbb4242509b4"
  for_each   = { processing = module.queue.dlq_name, delivery = module.events.dead_letter_queue_name }
  alarm_name = "${local.prefix}-${each.key}-dlq"
  queue_name = each.value
}
