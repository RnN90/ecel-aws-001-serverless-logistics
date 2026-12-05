mock_provider "aws" {
  mock_resource "aws_cloudwatch_event_bus" {
    defaults = { arn = "arn:aws:events:us-east-1:000000000000:event-bus/example" }
  }
  mock_resource "aws_cloudwatch_event_rule" {
    defaults = { arn = "arn:aws:events:us-east-1:000000000000:rule/example/update" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::000000000000:role/ecel/example" }
  }
  mock_resource "aws_sqs_queue" {
    override_during = plan
    defaults        = { arn = "arn:aws:sqs:us-east-1:000000000000:example" }
  }
  mock_resource "aws_lambda_function" {
    defaults = { arn = "arn:aws:lambda:us-east-1:000000000000:function:example" }
  }
}
variables {
  account_id   = "000000000000"
  owner        = "exercise-owner"
  boundary_arn = "arn:aws:iam::000000000000:policy/ecel/example"
  package_path = "../../../local/handlers.zip"
}
run "local_contract" {
  command = plan
  assert {
    condition     = aws_apigatewayv2_route.ingest.authorization_type == "AWS_IAM" && aws_lambda_permission.ingest.source_account == var.account_id
    error_message = "A rota exige IAM e escopo da conta."
  }
  assert {
    condition     = contains(aws_lambda_event_source_mapping.work.function_response_types, "ReportBatchItemFailures") && aws_lambda_event_source_mapping.work.batch_size == 5
    error_message = "Retry precisa respeitar falhas por mensagem."
  }
  assert {
    condition     = length(local.tags) == 6 && !contains(keys(local.tags), "expires_at") && alltrue([for g in aws_cloudwatch_log_group.function : g.retention_in_days == 7])
    error_message = "Conferir tags (sem expiração) e retenção."
  }
  assert {
    condition     = module.queue.dlq_name != aws_sqs_queue.delivery_dlq.name && aws_cloudwatch_event_target.work.retry_policy[0].maximum_retry_attempts == 5
    error_message = "DLQs distintas e retry limitado."
  }
}
run "reject_boundary" {
  command = plan
  variables {
    boundary_arn = "arn:aws:iam::000000000000:policy/unrestricted"
  }
  expect_failures = [var.boundary_arn]
}
run "queue_contract" {
  command = plan
  module {
    source = "../../modules/work-queue"
  }
  variables {
    name                     = "queue-contract"
    consumer_timeout_seconds = 20
    tags                     = { program = "ECEL" }
  }
  assert {
    condition     = aws_sqs_queue.work.visibility_timeout_seconds == 120 && aws_sqs_queue.dlq.message_retention_seconds > aws_sqs_queue.work.message_retention_seconds && aws_sqs_queue.work.sqs_managed_sse_enabled && aws_sqs_queue.dlq.sqs_managed_sse_enabled
    error_message = "Falha no contrato da fila de trabalho e DLQ."
  }
  assert {
    condition     = jsondecode(aws_sqs_queue.work.redrive_policy).maxReceiveCount == 5 && jsondecode(aws_sqs_queue_redrive_allow_policy.dlq.redrive_allow_policy).redrivePermission == "byQueue"
    error_message = "Redrive exige limite de tentativas e fila de origem limitada."
  }
}

run "queue_reject_bad_name" {
  command = plan
  module {
    source = "../../modules/work-queue"
  }
  variables {
    name = "fila/inválida"
    tags = {}
  }
  expect_failures = [var.name]
}

run "queue_reject_bad_timeout" {
  command = plan
  module {
    source = "../../modules/work-queue"
  }
  variables {
    name                     = "timeout-test"
    consumer_timeout_seconds = 0
    tags                     = {}
  }
  expect_failures = [var.consumer_timeout_seconds]
}
