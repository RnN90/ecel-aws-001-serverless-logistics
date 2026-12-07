# Root do LAB

O deployment oficial acontece somente pelo GitHub Actions (`deploy.yml` e `cleanup.yml`, [ADR-002](../../../docs/decisions/002-pipeline-driven-deployment.md)), com o backend S3 da key fixa do LAB e o lock nativo. Não existe caminho local de apply ou destroy. O ZIP contém os quatro módulos Python. O SDK boto3 é o fornecido pelo runtime Lambda; a compatibilidade do runtime gerenciado será verificada no primeiro deployment.

Os testes locais usam `init -backend=false` e provider mock. Não colocar arquivos de backend reais, tfvars privados, plans ou state neste repositório.

## Pré-condições do primeiro deployment

O provider mock não verifica limites nem permissões da conta. A pipeline aplica os controles abaixo antes do apply:

- **Concorrência da conta (P1):** as três funções reservam 2 execuções cada, 6 no total. O job de plan consulta `lambda get-account-settings` e recusa a execução se a concorrência não reservada ficar abaixo de 100. Em contas novas com limite de 10, a reserva não cabe. A remoção de `reserved_concurrent_executions` exige decisão registrada no LAB e nunca acontece por retry após um apply parcial; os limites continuam no throttling da API (5 rps, burst 10) e no `maximum_concurrency = 2` do event source mapping. Nenhum aumento de quota é solicitado automaticamente.
- **Access logs do HTTP API:** a Deployment Role inclui as permissões de log delivery do CloudWatch Logs. A reconciliação do cleanup reporta log groups e resíduos por prefixo e por tag.
- **Boundary:** `/ecel/ecel-aws-001-workload-boundary` é criada pelo root administrativo de federação, nunca pela identidade de deploy. O tfvars gerado na pipeline deriva o ARN da conta.
- **State:** a key `labs/aws-001/lab/terraform.tfstate` nasce no S3, sem migração a partir de state local (ECEL-FND-019).

<!-- BEGIN_TF_DOCS -->
## Requirements

| Name | Version |
| ---- | ------- |
| <a name="requirement_terraform"></a> [terraform](#requirement\_terraform) | = 1.15.8 |
| <a name="requirement_aws"></a> [aws](#requirement\_aws) | = 6.73.0 |

## Providers

| Name | Version |
| ---- | ------- |
| <a name="provider_aws"></a> [aws](#provider\_aws) | 6.73.0 |

## Modules

| Name | Source | Version |
| ---- | ------ | ------- |
| <a name="module_api"></a> [api](#module\_api) | git::https://github.com/RnN90/ecel-modules.git//modules/aws/http-api-lambda | 4b0f76fe04b553159ad07ea8b9641024464ac761 |
| <a name="module_dlq_alarm"></a> [dlq\_alarm](#module\_dlq\_alarm) | git::https://github.com/RnN90/ecel-modules.git//modules/aws/dlq-alarm | 0b0aebb9c283b6ab96e11555a110efe64e91b83f |
| <a name="module_events"></a> [events](#module\_events) | git::https://github.com/RnN90/ecel-modules.git//modules/aws/eventbridge-sqs-route | 0b0aebb9c283b6ab96e11555a110efe64e91b83f |
| <a name="module_function"></a> [function](#module\_function) | git::https://github.com/RnN90/ecel-modules.git//modules/aws/lambda-function | 0b0aebb9c283b6ab96e11555a110efe64e91b83f |
| <a name="module_queue"></a> [queue](#module\_queue) | git::https://github.com/RnN90/ecel-modules.git//modules/aws/work-queue | 0b0aebb9c283b6ab96e11555a110efe64e91b83f |
| <a name="module_table"></a> [table](#module\_table) | git::https://github.com/RnN90/ecel-modules.git//modules/aws/dynamodb-table | a08183dee5b5ad29df8cf7bc056509d625e9e8b3 |

## Resources

| Name | Type |
| ---- | ---- |
| [aws_apigatewayv2_integration.query](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/apigatewayv2_integration) | resource |
| [aws_apigatewayv2_route.collection](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/apigatewayv2_route) | resource |
| [aws_apigatewayv2_route.query](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/apigatewayv2_route) | resource |
| [aws_cloudfront_distribution.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudfront_distribution) | resource |
| [aws_cloudfront_origin_access_control.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudfront_origin_access_control) | resource |
| [aws_cloudfront_response_headers_policy.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudfront_response_headers_policy) | resource |
| [aws_cognito_identity_pool.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cognito_identity_pool) | resource |
| [aws_cognito_identity_pool_roles_attachment.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cognito_identity_pool_roles_attachment) | resource |
| [aws_cognito_user_pool.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cognito_user_pool) | resource |
| [aws_cognito_user_pool_client.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cognito_user_pool_client) | resource |
| [aws_cognito_user_pool_domain.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cognito_user_pool_domain) | resource |
| [aws_iam_role.web_user](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/iam_role) | resource |
| [aws_iam_role_policy.web_user](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/iam_role_policy) | resource |
| [aws_lambda_event_source_mapping.work](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/lambda_event_source_mapping) | resource |
| [aws_lambda_permission.list](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/lambda_permission) | resource |
| [aws_lambda_permission.query](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/lambda_permission) | resource |
| [aws_s3_bucket.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/s3_bucket) | resource |
| [aws_s3_bucket_policy.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/s3_bucket_policy) | resource |
| [aws_s3_bucket_public_access_block.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/s3_bucket_public_access_block) | resource |
| [aws_s3_object.config](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/s3_object) | resource |
| [aws_s3_object.index](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/s3_object) | resource |
| [aws_s3_object.web](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/s3_object) | resource |

## Inputs

| Name | Description | Type | Default | Required |
| ---- | ----------- | ---- | ------- | :------: |
| <a name="input_account_id"></a> [account\_id](#input\_account\_id) | Conta do LAB conferida pelo Identity Guard. | `string` | n/a | yes |
| <a name="input_boundary_arn"></a> [boundary\_arn](#input\_boundary\_arn) | Boundary de workload existente aprovada pela plataforma, em /ecel/. | `string` | n/a | yes |
| <a name="input_owner"></a> [owner](#input\_owner) | Responsável pelo LAB e pela solicitação de cleanup. | `string` | n/a | yes |
| <a name="input_package_path"></a> [package\_path](#input\_package\_path) | ZIP local reprodutível dos handlers. | `string` | n/a | yes |
| <a name="input_web_path"></a> [web\_path](#input\_web\_path) | Diretório do build do frontend (web/dist), gerado sem credenciais cloud. | `string` | n/a | yes |

## Outputs

| Name | Description |
| ---- | ----------- |
| <a name="output_endpoint"></a> [endpoint](#output\_endpoint) | URL da rota POST protegida por IAM. |
| <a name="output_query_endpoint"></a> [query\_endpoint](#output\_query\_endpoint) | URL da listagem e base das consultas GET protegidas por IAM. |
| <a name="output_web_config"></a> [web\_config](#output\_web\_config) | config.json público do frontend, conferido no Acceptance. |
| <a name="output_web_url"></a> [web\_url](#output\_web\_url) | URL do frontend do LAB. |
<!-- END_TF_DOCS -->