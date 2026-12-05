locals {
  prefix  = "ecel-aws-001-lab"
  timeout = 5
  profile = jsondecode(file("${path.module}/../../../governance/metadata.json"))
  tags = merge({
    for key in ["program", "environment", "data_classification", "cost_center", "lab_id"] :
    key => local.profile[key]
    }, {
    owner = var.owner
  })
}
module "queue" {
  source                   = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/work-queue?ref=7ad87b612f9339cb8982bfd55ee4365d6b957fce"
  name                     = "${local.prefix}-work"
  consumer_timeout_seconds = local.timeout
  tags                     = local.tags
}
resource "aws_dynamodb_table" "shipments" {
  name         = "${local.prefix}-shipments"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"
  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
}
resource "aws_cloudwatch_event_bus" "shipments" {
  name = "${local.prefix}-events"
}
resource "aws_cloudwatch_event_rule" "updates" {
  name           = "${local.prefix}-updates"
  event_bus_name = aws_cloudwatch_event_bus.shipments.name
  event_pattern = jsonencode({
    source      = ["ecel.logistics"]
    detail-type = ["shipment.status.updated"]
  })
}
resource "aws_sqs_queue" "delivery_dlq" {
  name                      = "${local.prefix}-delivery-dlq"
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 345600
}
locals {
  destinations = {
    work     = { url = module.queue.url, arn = module.queue.arn }
    delivery = { url = aws_sqs_queue.delivery_dlq.id, arn = aws_sqs_queue.delivery_dlq.arn }
  }
}
resource "aws_sqs_queue_policy" "delivery" {
  for_each  = local.destinations
  queue_url = each.value.url
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = each.value.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.updates.arn } }
    }]
  })
}
resource "aws_cloudwatch_event_target" "work" {
  rule           = aws_cloudwatch_event_rule.updates.name
  event_bus_name = aws_cloudwatch_event_bus.shipments.name
  arn            = module.queue.arn
  retry_policy {
    maximum_event_age_in_seconds = 3600
    maximum_retry_attempts       = 5
  }
  dead_letter_config {
    arn = aws_sqs_queue.delivery_dlq.arn
  }
  depends_on = [aws_sqs_queue_policy.delivery]
}
