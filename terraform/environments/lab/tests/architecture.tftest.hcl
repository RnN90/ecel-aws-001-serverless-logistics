mock_provider "aws" {
  mock_resource "aws_cloudfront_distribution" {
    override_during = plan
    defaults = {
      arn         = "arn:aws:cloudfront::000000000000:distribution/E1"
      domain_name = "d111111abcdef8.cloudfront.net"
    }
  }
  mock_resource "aws_s3_bucket" {
    override_during = plan
    defaults        = { id = "web", arn = "arn:aws:s3:::web", bucket_regional_domain_name = "web.s3.us-east-1.amazonaws.com" }
  }
  mock_resource "aws_cognito_user_pool" {
    override_during = plan
    defaults        = { id = "us-east-1_example", endpoint = "cognito-idp.us-east-1.amazonaws.com/us-east-1_example" }
  }
  mock_resource "aws_cognito_user_pool_client" {
    override_during = plan
    defaults        = { id = "client" }
  }
  mock_resource "aws_cognito_identity_pool" {
    override_during = plan
    defaults        = { id = "us-east-1:pool" }
  }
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
  web_path     = "tests/web"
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
run "web_site" {
  command = plan
  assert {
    condition     = alltrue([aws_s3_bucket_public_access_block.web.block_public_acls, aws_s3_bucket_public_access_block.web.block_public_policy, aws_s3_bucket_public_access_block.web.ignore_public_acls, aws_s3_bucket_public_access_block.web.restrict_public_buckets])
    error_message = "Bucket do site sem nenhum acesso público."
  }
  assert {
    condition     = jsondecode(aws_s3_bucket_policy.web.policy).Statement[0].Condition.StringEquals["aws:SourceArn"] == "arn:aws:cloudfront::000000000000:distribution/E1" && length(jsondecode(aws_s3_bucket_policy.web.policy).Statement) == 1
    error_message = "Só esta distribuição lê o bucket."
  }
  assert {
    condition     = keys(aws_s3_object.web) == ["assets/app.js"] && strcontains(aws_s3_object.web["assets/app.js"].cache_control, "immutable") && aws_s3_object.index.cache_control == "no-cache"
    error_message = "Cache longo só nos arquivos com hash."
  }
  assert {
    condition     = strcontains(aws_s3_object.index.content, "connect-src 'self' https://a1b2c3.execute-api.us-east-1.amazonaws.com https://ecel-lab001-")
    error_message = "A CSP do HTML precisa liberar só os endpoints deste LAB."
  }
  assert {
    condition     = jsondecode(aws_s3_object.config.content).api_url == "https://a1b2c3.execute-api.us-east-1.amazonaws.com/lab" && jsondecode(aws_s3_object.config.content).lab_id == "aws-001"
    error_message = "config.json aponta para a API deste LAB."
  }
}
run "web_identity" {
  command = plan
  assert {
    condition     = !aws_cognito_identity_pool.web.allow_unauthenticated_identities && !aws_cognito_identity_pool.web.allow_classic_flow && aws_cognito_user_pool.web.admin_create_user_config[0].allow_admin_create_user_only
    error_message = "Sem identidade anônima e sem autocadastro."
  }
  assert {
    condition     = !aws_cognito_user_pool_client.web.generate_secret && aws_cognito_user_pool_client.web.allowed_oauth_flows == toset(["code"]) && aws_cognito_user_pool_client.web.callback_urls == toset(["https://d111111abcdef8.cloudfront.net/"]) && aws_cognito_user_pool_client.web.explicit_auth_flows == toset(["ALLOW_REFRESH_TOKEN_AUTH"])
    error_message = "App client público, só com Authorization Code e callback exato."
  }
  assert {
    condition     = jsondecode(aws_iam_role.web_user.assume_role_policy).Statement[0].Condition == { StringEquals = { "cognito-identity.amazonaws.com:aud" = "us-east-1:pool" }, "ForAnyValue:StringLike" = { "cognito-identity.amazonaws.com:amr" = "authenticated" } }
    error_message = "Trust restrita a este identity pool e a usuários autenticados."
  }
  assert {
    condition     = aws_iam_role.web_user.permissions_boundary == "arn:aws:iam::000000000000:policy/ecel/ecel-aws-001-web-boundary" && alltrue([for s in jsondecode(aws_iam_role_policy.web_user.policy).Statement : s.Action == "execute-api:Invoke"])
    error_message = "O usuário só invoca a API, sob a boundary própria."
  }
  assert {
    condition     = join(",", jsondecode(aws_iam_role_policy.web_user.policy).Statement[0].Resource) == join(",", [for r in ["POST/shipment-events", "GET/shipments", "GET/shipments/*"] : "arn:aws:execute-api:us-east-1:000000000000:a1b2c3/lab/${r}"])
    error_message = "API, stage e operações exatos."
  }
}
