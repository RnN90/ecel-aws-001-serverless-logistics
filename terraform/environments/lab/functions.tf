locals {
  # O for_each do módulo usa só o ambiente de cada função, como antes da extração: as permissões vêm de um
  # mapa à parte, para que log group e role não passem a esperar a fila de trabalho.
  handlers = {
    ingest  = { EVENT_BUS = module.events.bus_name }
    consume = { TABLE_NAME = module.table.name }
    query   = { TABLE_NAME = module.table.name }
  }
  # A consulta precisa de margem sobre os timeouts e o retry do SDK para devolver o 503 do contrato.
  timeouts = { query = 10 }
  # A CPU da Lambda é proporcional à memória, e a carga do SDK no cold start é limitada por CPU.
  memory = { ingest = 256, consume = 256, query = 128 }
  permissions = {
    ingest = [{ actions = ["events:PutEvents"], resource = module.events.bus_arn }]
    consume = [
      { actions = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], resource = module.queue.arn },
      { actions = ["dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:GetItem"], resource = module.table.arn },
    ]
    query = [{ actions = ["dynamodb:GetItem"], resource = module.table.arn }]
  }
}
module "function" {
  source                         = "git::https://github.com/RnN90/ecel-modules.git//modules/aws/lambda-function?ref=0b0aebb9c283b6ab96e11555a110efe64e91b83f"
  for_each                       = local.handlers
  name                           = "${local.prefix}-${each.key}"
  role_path                      = "/ecel/aws-001/"
  permissions_boundary_arn       = var.boundary_arn
  region                         = local.profile.region
  handler                        = "handlers.${each.key}"
  package_path                   = var.package_path
  timeout_seconds                = lookup(local.timeouts, each.key, local.timeout)
  memory_size                    = local.memory[each.key]
  reserved_concurrent_executions = 2
  environment_variables          = each.value
  policy_statements              = local.permissions[each.key]
}
resource "aws_lambda_event_source_mapping" "work" {
  event_source_arn        = module.queue.arn
  function_name           = module.function["consume"].arn
  batch_size              = 5
  function_response_types = ["ReportBatchItemFailures"]
  scaling_config {
    maximum_concurrency = 2
  }
}
