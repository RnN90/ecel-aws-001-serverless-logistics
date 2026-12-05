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
