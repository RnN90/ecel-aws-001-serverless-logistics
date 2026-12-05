output "arn" {
  description = "ARN da fila de trabalho para targets e event source mappings."
  value       = aws_sqs_queue.work.arn
}
output "url" {
  description = "URL da fila de trabalho para policies de recurso."
  value       = aws_sqs_queue.work.id
}
output "dlq_arn" {
  description = "ARN da DLQ de processamento para inventário e redrive."
  value       = aws_sqs_queue.dlq.arn
}
output "dlq_name" {
  description = "Nome da DLQ de processamento para métricas SQS."
  value       = aws_sqs_queue.dlq.name
}
