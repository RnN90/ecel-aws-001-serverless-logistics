locals {
  prefix = "ecel-aws-001-lab"
  # Ingestão e consumidora. A fila deriva dele a visibilidade: 6 x 15 = 90 s, sem batching window.
  timeout = 15
  profile = jsondecode(file("${path.module}/../../../governance/metadata.json"))
  tags = merge({
    for key in ["program", "environment", "data_classification", "cost_center", "lab_id"] :
    key => local.profile[key]
    }, {
    owner = var.owner
  })
}
module "queue" {
  source                   = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/work-queue?ref=0b0aebb9c283b6ab96e11555a110efe64e91b83f"
  name                     = "${local.prefix}-work"
  consumer_timeout_seconds = local.timeout
  tags                     = local.tags
}
module "table" {
  source    = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/dynamodb-table?ref=0b0aebb9c283b6ab96e11555a110efe64e91b83f"
  name      = "${local.prefix}-shipments"
  hash_key  = { name = "pk", type = "S" }
  range_key = { name = "sk", type = "S" }
}
module "events" {
  source                 = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/eventbridge-sqs-route?ref=0b0aebb9c283b6ab96e11555a110efe64e91b83f"
  bus_name               = "${local.prefix}-events"
  rule_name              = "${local.prefix}-updates"
  event_sources          = ["ecel.logistics"]
  detail_types           = ["shipment.status.updated"]
  dead_letter_queue_name = "${local.prefix}-delivery-dlq"
  target_queue           = { url = module.queue.url, arn = module.queue.arn }
}
