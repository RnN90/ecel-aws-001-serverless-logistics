locals {
  handlers = {
    ingest  = { EVENT_BUS = aws_cloudwatch_event_bus.shipments.name }
    consume = { TABLE_NAME = aws_dynamodb_table.shipments.name }
  }
}
resource "aws_cloudwatch_log_group" "function" {
  for_each          = local.handlers
  name              = "/aws/lambda/${local.prefix}-${each.key}"
  retention_in_days = 7
}
resource "aws_iam_role" "function" {
  for_each             = local.handlers
  name                 = "${local.prefix}-${each.key}"
  path                 = "/ecel/aws-001/"
  permissions_boundary = var.boundary_arn
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}
resource "aws_iam_role_policy" "function" {
  for_each = local.handlers
  name     = "runtime"
  role     = aws_iam_role.function[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.function[each.key].arn}:*" },
      { Effect = "Allow", Action = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"], Resource = "*", Condition = { StringEquals = { "aws:RequestedRegion" = local.profile.region } } }
      ], each.key == "ingest" ? [
      { Effect = "Allow", Action = ["events:PutEvents"], Resource = aws_cloudwatch_event_bus.shipments.arn }
      ] : [
      { Effect = "Allow", Action = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], Resource = module.queue.arn },
      { Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:GetItem"], Resource = aws_dynamodb_table.shipments.arn }
    ])
  })
}
resource "aws_lambda_function" "handler" {
  for_each                       = local.handlers
  function_name                  = "${local.prefix}-${each.key}"
  role                           = aws_iam_role.function[each.key].arn
  runtime                        = "python3.13"
  handler                        = "handlers.${each.key}"
  filename                       = var.package_path
  source_code_hash               = filebase64sha256(var.package_path)
  timeout                        = local.timeout
  memory_size                    = 128
  reserved_concurrent_executions = 2
  tracing_config {
    mode = "Active"
  }
  environment {
    variables = each.value
  }
  depends_on = [aws_iam_role_policy.function]
}
resource "aws_lambda_event_source_mapping" "work" {
  event_source_arn        = module.queue.arn
  function_name           = aws_lambda_function.handler["consume"].arn
  batch_size              = 5
  function_response_types = ["ReportBatchItemFailures"]
  scaling_config {
    maximum_concurrency = 2
  }
}
