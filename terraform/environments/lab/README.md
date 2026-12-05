# Root do LAB

O deployment oficial acontece somente pelo GitHub Actions (`deploy.yml` e `cleanup.yml`, [ADR-002](../../../docs/decisions/002-pipeline-driven-deployment.md)), com o backend S3 da key fixa do LAB e o lock nativo. Não existe caminho local de apply ou destroy. O ZIP contém os dois módulos Python. O SDK boto3 é o fornecido pelo runtime Lambda; a compatibilidade do runtime gerenciado será verificada no primeiro deployment.

Os testes locais usam `init -backend=false` e provider mock. Não colocar arquivos de backend reais, tfvars privados, plans ou state neste repositório.

## Pré-condições do primeiro deployment

O provider mock não verifica limites nem permissões da conta. A pipeline aplica os controles abaixo antes do apply:

- **Concorrência da conta (P1):** as duas funções reservam 2 execuções cada. O job de plan consulta `lambda get-account-settings` e recusa a execução se a concorrência não reservada ficar abaixo de 100. Em contas novas com limite de 10, a reserva não cabe. A remoção de `reserved_concurrent_executions` exige decisão registrada no LAB e nunca acontece por retry após um apply parcial; os limites continuam no throttling da API (5 rps, burst 10) e no `maximum_concurrency = 2` do event source mapping. Nenhum aumento de quota é solicitado automaticamente.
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
| <a name="module_queue"></a> [queue](#module\_queue) | git::https://github.com/RnN90/ecel-modules.git//modules/aws/work-queue | 7ad87b612f9339cb8982bfd55ee4365d6b957fce |

## Resources

| Name | Type |
| ---- | ---- |
| [aws_apigatewayv2_api.api](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/apigatewayv2_api) | resource |
| [aws_apigatewayv2_integration.ingest](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/apigatewayv2_integration) | resource |
| [aws_apigatewayv2_route.ingest](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/apigatewayv2_route) | resource |
| [aws_apigatewayv2_stage.lab](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/apigatewayv2_stage) | resource |
| [aws_cloudwatch_event_bus.shipments](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudwatch_event_bus) | resource |
| [aws_cloudwatch_event_rule.updates](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudwatch_event_rule) | resource |
| [aws_cloudwatch_event_target.work](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudwatch_event_target) | resource |
| [aws_cloudwatch_log_group.access](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudwatch_log_group) | resource |
| [aws_cloudwatch_log_group.function](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudwatch_log_group) | resource |
| [aws_cloudwatch_metric_alarm.dlq](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/cloudwatch_metric_alarm) | resource |
| [aws_dynamodb_table.shipments](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/dynamodb_table) | resource |
| [aws_iam_role.function](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/iam_role) | resource |
| [aws_iam_role_policy.function](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/iam_role_policy) | resource |
| [aws_lambda_event_source_mapping.work](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/lambda_event_source_mapping) | resource |
| [aws_lambda_function.handler](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/lambda_function) | resource |
| [aws_lambda_permission.ingest](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/lambda_permission) | resource |
| [aws_sqs_queue.delivery_dlq](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/sqs_queue) | resource |
| [aws_sqs_queue_policy.delivery](https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/sqs_queue_policy) | resource |

## Inputs

| Name | Description | Type | Default | Required |
| ---- | ----------- | ---- | ------- | :------: |
| <a name="input_account_id"></a> [account\_id](#input\_account\_id) | Conta do LAB conferida pelo Identity Guard. | `string` | n/a | yes |
| <a name="input_boundary_arn"></a> [boundary\_arn](#input\_boundary\_arn) | Boundary de workload existente aprovada pela plataforma, em /ecel/. | `string` | n/a | yes |
| <a name="input_owner"></a> [owner](#input\_owner) | Responsável pelo LAB e pela solicitação de cleanup. | `string` | n/a | yes |
| <a name="input_package_path"></a> [package\_path](#input\_package\_path) | ZIP local reprodutível dos handlers. | `string` | n/a | yes |

## Outputs

| Name | Description |
| ---- | ----------- |
| <a name="output_endpoint"></a> [endpoint](#output\_endpoint) | URL da rota POST protegida por IAM. |
<!-- END_TF_DOCS -->