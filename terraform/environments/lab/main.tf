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
  source                   = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/work-queue?ref=ee8d6bc121f4ff81bff6e86c6298bbb4242509b4"
  name                     = "${local.prefix}-work"
  consumer_timeout_seconds = local.timeout
  tags                     = local.tags
}
module "table" {
  source    = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/dynamodb-table?ref=ee8d6bc121f4ff81bff6e86c6298bbb4242509b4"
  name      = "${local.prefix}-shipments"
  hash_key  = { name = "pk", type = "S" }
  range_key = { name = "sk", type = "S" }
}
module "events" {
  source                 = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/eventbridge-sqs-route?ref=ee8d6bc121f4ff81bff6e86c6298bbb4242509b4"
  bus_name               = "${local.prefix}-events"
  rule_name              = "${local.prefix}-updates"
  event_sources          = ["ecel.logistics"]
  detail_types           = ["shipment.status.updated"]
  dead_letter_queue_name = "${local.prefix}-delivery-dlq"
  target_queue           = { url = module.queue.url, arn = module.queue.arn }
}
