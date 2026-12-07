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
  mock_resource "aws_dynamodb_table" {
    override_during = plan
    defaults        = { arn = "arn:aws:dynamodb:us-east-1:000000000000:table/example" }
  }
  mock_resource "aws_apigatewayv2_api" {
    override_during = plan
    defaults = {
      id            = "a1b2c3"
      execution_arn = "arn:aws:execute-api:us-east-1:000000000000:a1b2c3"
      api_endpoint  = "https://a1b2c3.execute-api.us-east-1.amazonaws.com"
    }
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
    condition     = module.api.route_authorization_type == "AWS_IAM" && module.api.permission_source_account == var.account_id
    error_message = "A rota exige IAM e escopo da conta."
  }
  assert {
    condition     = contains(aws_lambda_event_source_mapping.work.function_response_types, "ReportBatchItemFailures") && aws_lambda_event_source_mapping.work.batch_size == 5
    error_message = "Retry precisa respeitar falhas por mensagem."
  }
  assert {
    condition     = length(local.tags) == 6 && !contains(keys(local.tags), "expires_at") && alltrue([for f in module.function : f.log_retention_days == 7])
    error_message = "Conferir tags (sem expiração) e retenção."
  }
  assert {
    condition     = module.queue.dlq_name != module.events.dead_letter_queue_name && module.events.maximum_retry_attempts == 5
    error_message = "DLQs distintas e retry limitado."
  }
  assert {
    condition     = local.timeout == 15 && local.memory == 256
    error_message = "As três funções precisam de margem para o cold start."
  }
}
run "query_route" {
  command = plan
  assert {
    condition     = aws_apigatewayv2_route.query.authorization_type == "AWS_IAM" && aws_apigatewayv2_route.query.route_key == "GET /shipments/{shipment_id}" && aws_apigatewayv2_route.query.api_id == module.api.api_id
    error_message = "A consulta exige IAM na HTTP API existente."
  }
  assert {
    condition     = aws_apigatewayv2_integration.query.api_id == module.api.api_id && aws_apigatewayv2_integration.query.integration_type == "AWS_PROXY" && aws_apigatewayv2_integration.query.payload_format_version == "2.0"
    error_message = "Integração proxy na HTTP API existente."
  }
  assert {
    condition     = aws_lambda_permission.query.function_name == "ecel-aws-001-lab-query" && aws_lambda_permission.query.principal == "apigateway.amazonaws.com" && aws_lambda_permission.query.source_account == var.account_id && aws_lambda_permission.query.source_arn == "arn:aws:execute-api:us-east-1:000000000000:a1b2c3/lab/GET/shipments/*"
    error_message = "Invocação restrita ao GET de remessas, ao stage e à conta."
  }
  assert {
    condition     = jsonencode(local.permissions.query) == jsonencode([{ actions = ["dynamodb:GetItem"], resource = module.table.arn }, { actions = ["dynamodb:Query"], resource = "${module.table.arn}/index/shipments-by-id" }]) && keys(local.handlers.query) == ["TABLE_NAME"]
    error_message = "A identidade de consulta só lê itens da tabela e consulta o índice da listagem."
  }
  assert {
    condition     = output.query_endpoint == "https://a1b2c3.execute-api.us-east-1.amazonaws.com/lab/shipments" && output.endpoint == "https://a1b2c3.execute-api.us-east-1.amazonaws.com/lab/shipment-events"
    error_message = "URLs das duas rotas."
  }
}
run "collection_routes" {
  command = plan
  assert {
    condition     = { for key, route in aws_apigatewayv2_route.collection : key => route.route_key } == { history = "GET /shipments/{shipment_id}/events", list = "GET /shipments" }
    error_message = "Somente histórico e listagem."
  }
  assert {
    condition     = alltrue([for route in aws_apigatewayv2_route.collection : route.authorization_type == "AWS_IAM" && route.api_id == module.api.api_id])
    error_message = "As rotas de coleção exigem IAM na HTTP API existente."
  }
  assert {
    condition     = aws_lambda_permission.list.function_name == "ecel-aws-001-lab-query" && aws_lambda_permission.list.principal == "apigateway.amazonaws.com" && aws_lambda_permission.list.source_account == var.account_id && aws_lambda_permission.list.source_arn == "arn:aws:execute-api:us-east-1:000000000000:a1b2c3/lab/GET/shipments"
    error_message = "Invocação da listagem restrita à rota exata, ao stage e à conta."
  }
  assert {
    condition     = module.table.name == "ecel-aws-001-lab-shipments" && keys(module.table.index_arns) == ["shipments-by-id"]
    error_message = "Tabela e índice precisam ter os nomes liberados na workload boundary."
  }
}
run "reject_boundary" {
  command = plan
  variables {
    boundary_arn = "arn:aws:iam::000000000000:policy/unrestricted"
  }
  expect_failures = [var.boundary_arn]
}
