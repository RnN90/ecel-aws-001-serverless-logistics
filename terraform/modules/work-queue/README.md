# Fila de processamento e DLQ

Módulo candidato local para SQS standard com SSE gerenciado, redrive de cinco tentativas e isolamento da DLQ à fila de origem. A visibilidade é pelo menos seis vezes o timeout da Lambda (batching window zero). A fila retém por um dia e a DLQ por quatro. O root testa o contrato com provider mock. A promoção ao catálogo requer revisão de interface e versão.

<!-- BEGIN_TF_DOCS -->
## Requirements

| Name | Version |
| ---- | ------- |
| <a name="requirement_terraform"></a> [terraform](#requirement\_terraform) | >= 1.15.8, < 2.0 |
| <a name="requirement_aws"></a> [aws](#requirement\_aws) | >= 6.73.0, < 7.0 |

## Providers

| Name | Version |
| ---- | ------- |
| <a name="provider_aws"></a> [aws](#provider\_aws) | >= 6.73.0, < 7.0 |

## Modules

No modules.

## Resources

| Name | Type |
| ---- | ---- |
| [aws_sqs_queue.dlq](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/sqs_queue) | resource |
| [aws_sqs_queue.work](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/sqs_queue) | resource |
| [aws_sqs_queue_redrive_allow_policy.dlq](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/sqs_queue_redrive_allow_policy) | resource |

## Inputs

| Name | Description | Type | Default | Required |
| ---- | ----------- | ---- | ------- | :------: |
| <a name="input_consumer_timeout_seconds"></a> [consumer\_timeout\_seconds](#input\_consumer\_timeout\_seconds) | Timeout da função consumidora em segundos, com batching window zero. | `number` | `5` | no |
| <a name="input_name"></a> [name](#input\_name) | Nome da fila standard, com espaço para o sufixo da DLQ. | `string` | n/a | yes |
| <a name="input_tags"></a> [tags](#input\_tags) | Tags do ambiente consumidor. | `map(string)` | n/a | yes |

## Outputs

| Name | Description |
| ---- | ----------- |
| <a name="output_arn"></a> [arn](#output\_arn) | ARN da fila de trabalho para targets e event source mappings. |
| <a name="output_dlq_arn"></a> [dlq\_arn](#output\_dlq\_arn) | ARN da DLQ de processamento para inventário e redrive. |
| <a name="output_dlq_name"></a> [dlq\_name](#output\_dlq\_name) | Nome da DLQ de processamento para métricas SQS. |
| <a name="output_url"></a> [url](#output\_url) | URL da fila de trabalho para policies de recurso. |
<!-- END_TF_DOCS -->