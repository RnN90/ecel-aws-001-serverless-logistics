resource "aws_apigatewayv2_api" "api" {
  name          = "${local.prefix}-api"
  protocol_type = "HTTP"
}
resource "aws_apigatewayv2_integration" "ingest" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.handler["ingest"].invoke_arn
  payload_format_version = "2.0"
}
resource "aws_apigatewayv2_route" "ingest" {
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = "POST /shipment-events"
  authorization_type = "AWS_IAM"
  target             = "integrations/${aws_apigatewayv2_integration.ingest.id}"
}
resource "aws_apigatewayv2_stage" "lab" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "lab"
  auto_deploy = true
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.access.arn
    format = jsonencode({
      requestId = "$context.requestId"
      status    = "$context.status"
      route     = "$context.routeKey"
    })
  }
  default_route_settings {
    throttling_rate_limit  = 5
    throttling_burst_limit = 10
  }
}
resource "aws_lambda_permission" "ingest" {
  statement_id   = "ApiShipmentPost"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.handler["ingest"].function_name
  principal      = "apigateway.amazonaws.com"
  source_arn     = "${aws_apigatewayv2_api.api.execution_arn}/lab/POST/shipment-events"
  source_account = var.account_id
}
resource "aws_cloudwatch_metric_alarm" "dlq" {
  for_each            = { processing = module.queue.dlq_name, delivery = aws_sqs_queue.delivery_dlq.name }
  alarm_name          = "${local.prefix}-${each.key}-dlq"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { QueueName = each.value }
}

resource "aws_cloudwatch_log_group" "access" {
  name              = "/aws/apigateway/${local.prefix}"
  retention_in_days = 7
}
