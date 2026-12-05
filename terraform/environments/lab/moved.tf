# Correspondência entre os endereços anteriores (recursos no root) e os módulos do ecel-modules v0.2.0.
# Com o LAB destruído a cada ciclo, o state parte vazio e estes blocos não alteram o plan; eles migram
# nativamente um state ainda provisionado, sem manipulação manual.
moved {
  from = aws_dynamodb_table.shipments
  to   = module.table.aws_dynamodb_table.this
}
moved {
  from = aws_cloudwatch_event_bus.shipments
  to   = module.events.aws_cloudwatch_event_bus.this
}
moved {
  from = aws_cloudwatch_event_rule.updates
  to   = module.events.aws_cloudwatch_event_rule.this
}
moved {
  from = aws_sqs_queue.delivery_dlq
  to   = module.events.aws_sqs_queue.dead_letter
}
moved {
  from = aws_sqs_queue_policy.delivery["work"]
  to   = module.events.aws_sqs_queue_policy.this["target"]
}
moved {
  from = aws_sqs_queue_policy.delivery["delivery"]
  to   = module.events.aws_sqs_queue_policy.this["dead_letter"]
}
moved {
  from = aws_cloudwatch_event_target.work
  to   = module.events.aws_cloudwatch_event_target.this
}
moved {
  from = aws_apigatewayv2_api.api
  to   = module.api.aws_apigatewayv2_api.this
}
moved {
  from = aws_apigatewayv2_integration.ingest
  to   = module.api.aws_apigatewayv2_integration.this
}
moved {
  from = aws_apigatewayv2_route.ingest
  to   = module.api.aws_apigatewayv2_route.this
}
moved {
  from = aws_apigatewayv2_stage.lab
  to   = module.api.aws_apigatewayv2_stage.this
}
moved {
  from = aws_lambda_permission.ingest
  to   = module.api.aws_lambda_permission.this
}
moved {
  from = aws_cloudwatch_log_group.access
  to   = module.api.aws_cloudwatch_log_group.this
}
moved {
  from = aws_cloudwatch_metric_alarm.dlq["processing"]
  to   = module.dlq_alarm["processing"].aws_cloudwatch_metric_alarm.this
}
moved {
  from = aws_cloudwatch_metric_alarm.dlq["delivery"]
  to   = module.dlq_alarm["delivery"].aws_cloudwatch_metric_alarm.this
}
moved {
  from = aws_cloudwatch_log_group.function["ingest"]
  to   = module.function["ingest"].aws_cloudwatch_log_group.this
}
moved {
  from = aws_iam_role.function["ingest"]
  to   = module.function["ingest"].aws_iam_role.this
}
moved {
  from = aws_iam_role_policy.function["ingest"]
  to   = module.function["ingest"].aws_iam_role_policy.this
}
moved {
  from = aws_lambda_function.handler["ingest"]
  to   = module.function["ingest"].aws_lambda_function.this
}
moved {
  from = aws_cloudwatch_log_group.function["consume"]
  to   = module.function["consume"].aws_cloudwatch_log_group.this
}
moved {
  from = aws_iam_role.function["consume"]
  to   = module.function["consume"].aws_iam_role.this
}
moved {
  from = aws_iam_role_policy.function["consume"]
  to   = module.function["consume"].aws_iam_role_policy.this
}
moved {
  from = aws_lambda_function.handler["consume"]
  to   = module.function["consume"].aws_lambda_function.this
}
