# AWS-001 — Enterprise Serverless Logistics Platform

Primeiro LAB do Enterprise Cloud Engineering Labs: projetar, construir, operar e investigar uma plataforma serverless de eventos logísticos na AWS.

![Licença: Apache 2.0](https://img.shields.io/badge/licen%C3%A7a-Apache%202.0-blue)

> **Estado atual.** Golden Path AWS homologado: Deploy (run 47336159564) e Cleanup com reconciliação (run 47337073647), registrados no histórico anterior a este baseline.

## Contexto

Uma operação logística recebe eventos de diversas origens ao longo do ciclo de vida das remessas. Esses eventos precisam ser processados de forma assíncrona e confiável, o estado de cada remessa precisa permanecer consistente e qualquer falha de processamento precisa ser rastreável e recuperável.

O LAB usa esse problema para exercitar decisões reais de arquitetura serverless: como desacoplar produtores e consumidores, como lidar com duplicidade e falhas parciais, como observar o fluxo de ponta a ponta e quanto custa operá-lo. O cenário é educacional e usa somente dados sintéticos. O contrato v1 especifica identidade, ordem e recuperação. O volume de exercício e o objetivo de latência orientam a validação futura.

## Objetivos de aprendizagem

Objetivos propostos. Ao concluir o LAB, o participante deverá ser capaz de:

- projetar uma arquitetura orientada a eventos e justificar suas decisões em ADRs;
- implementar processamento assíncrono resiliente, com Idempotency, Retry, Timeout e Dead Letter Queue;
- aplicar Least Privilege e criptografia aos recursos do fluxo;
- investigar incidentes com Logging, Tracing e Monitoring;
- estimar, acompanhar e reduzir o custo da solução e executar um cleanup verificável.

O documento de arquitetura propõe critérios mensuráveis para revisão com os desafios.

## Arquitetura conceitual

O fluxo aprovado mantém a projeção de cada remessa na consumidora. A regra do EventBridge e a fila de processamento usam DLQs independentes.

```mermaid
flowchart LR
    API[HTTP API com IAM] --> ING[Lambda de ingestão]
    ING --> BUS[EventBridge]
    BUS --> Q[SQS]
    BUS -. falha de entrega .-> D1[DLQ de entrega]
    Q --> C[Lambda consumidora]
    Q -. retry esgotado .-> D2[DLQ de processamento]
    C --> DB[(DynamoDB)]
    API --> QRY[Lambda de consulta]
    QRY -->|GetItem e Query no índice| DB
```

A consulta `GET /shipments/{shipment_id}` lê essa projeção com identidade própria, somente leitura ([contrato de consulta](contracts/query-v1/README.md)). `GET /shipments/{shipment_id}/events` devolve o histórico, e `GET /shipments`, a listagem paginada ([contrato de coleções](contracts/collections-v1/README.md)).

Veja o [contrato v1](contracts/v1/README.md), o [exemplo sintético](contracts/v1/example.json) e a [decisão do núcleo](docs/decisions/001-nucleo-serverless.md). Step Functions, SNS e Bedrock ficam como extensões futuras.

## Competências e cobertura preliminar

| Competência | Evidência planejada |
| --- | --- |
| Event-Driven Architecture | Contratos de eventos, ADRs e cenários de processamento |
| Resiliência e recuperação | Falhas controladas, Retry, DLQ e recuperação observada |
| Segurança | Políticas de Least Privilege e análise de permissões |
| Observability | Rastreamento de ponta a ponta e investigação de incidentes |
| FinOps | Estimativa regional, limites de uso e auditoria de resíduos |

As certificações-alvo ainda não foram definidas. Esta tabela não afirma cobertura de exame; a visão do programa está na [cobertura preliminar de certificações](https://github.com/RnN90/ecel/blob/main/docs/PROGRAM.md#cobertura-preliminar-de-certificações).

## Exercício local

Com a toolchain ECEL fixada em `local/quality`, use os alvos abaixo. Para reutilizar uma instalação portável verificada em outro diretório, informe `TOOLCHAIN=/caminho/para/quality` ao make.

```sh
make verify-toolchain repository-check quality-python
make terraform-modules   # única etapa com rede: módulos Git fixados por SHA
make terraform-offline PROVIDER_MIRROR="$MIRROR_AWS_LOCAL"
make quality-iac RS001_RECORD="$REGISTRO_LOCAL_APROVADO" QUALITY_EVIDENCE="$DIRETORIO_NOVO"
```

Fila, tabela, roteamento EventBridge, funções, HTTP API e alarmes vêm do catálogo [ecel-modules](https://github.com/RnN90/ecel-modules) v0.2.0 (a tabela, do v0.3.0), fixados pelo SHA completo do commit do release. `make terraform-modules` os adquire com `terraform get`. As etapas seguintes conferem cada chamada `module` do HCL contra o manifest, o SHA do clone e o conteúdo de cada cópia, e não acessam a rede. O mirror offline deve conter o pacote linux_amd64 de hashicorp/aws 6.73.0 correspondente ao lock. O último comando valida a policy, documentação, segurança e lint no root e em cada módulo adquirido. Verifique os resultados brutos de cada gate, inclusive os bloqueados. O lock da aplicação não contém distribuições externas. O gate de advisories registra a ausência de cobertura do SDK gerenciado. O SDK boto3 é fornecido pelo runtime Lambda gerenciado; nos testes as chamadas passam por doubles. O pacote reprodutível em `local/handlers.zip` contém apenas código. O root aponta para a key remota do LAB, mas o executor local inicia com backend desativado, ambiente sem credenciais e dados temporários.

## CI/CD

O LAB segue o modelo Pipeline-Driven Infrastructure Deployment ([ADR-002](docs/decisions/002-pipeline-driven-deployment.md)): plan, apply e destroy oficiais acontecem somente no GitHub Actions.

| Workflow | Gatilho | Credenciais |
| --- | --- | --- |
| `ci.yml` (CI) | Pull Requests e push na `main` | Nenhuma: só Quality Gates (`quality-gates.yml`) |
| `deploy.yml` (Deploy) | `workflow_dispatch` na `main` | Plan (`lab-plan`) → aprovação → apply do saved plan (`lab-deploy`) → aceite (`lab-plan`) |
| `cleanup.yml` (Cleanup) | `workflow_dispatch` na `main`, com confirmação | Destroy plan (`lab-plan`) → aprovação → destroy (`lab-cleanup`) → reconciliação (`lab-plan`) |
| `platform-acceptance.yml` (Platform Acceptance) | `workflow_dispatch` na `main` | Leitura e sondas de isolamento em `lab-plan` e `lab-deploy`, com aprovação para `lab-deploy` |

Os jobs autenticados usam OIDC, com `id-token: write` só no job, credenciais STS de 1 h e `sub` exato por environment. Saved plans ficam num bucket privado com SSE-KMS e vida de 1 dia, nunca em artifacts. Os logs públicos mostram só o resumo de endereços e ações, mais a trust policy e a permissions boundary das roles IAM criadas ou alteradas, com o ID da conta mascarado.

No runner, TFLint e Trivy dependem do aceite temporário DECISION-06 (`governance/remote-scanner-acceptance.json`, `scripts/remote_scanner_guard.py`):
- somente o job `quality` deste repositório, sem credenciais cloud nem `id-token`;
- Pull Requests de fork mantêm os scanners BLOCKED;
- validade até 28/12/2026, sem renovação automática; release oficial nova registrada bloqueia até reavaliação;
- revisão upstream com mais de 24 h gera WARNING no runner (não renova o aceite nem libera versão fora do escopo). O aceite local RS-001 mantém o bloqueio por idade: o registro instalado é imutável e não registra releases novas.

Fora dessas condições, os scanners ficam BLOCKED e nunca contam como PASS. O gate de secrets fica DEFERRED (ECEL-FND-013).

## Operação do LAB

O owner dispara Deploy na `main` e revisa o plano antes da aprovação de `lab-deploy`. Use o endpoint do ciclo corrente no exercício autenticado e solicite Cleanup ao terminar. O orçamento da conta é USD 25/mês, o envelope aprovado é USD 1 por exercício e a retenção de logs é de 7 dias. A estimativa incremental de até USD 0,12 depende das premissas da [arquitetura](docs/ARCHITECTURE.md).

### Teste funcional autenticado

Com o LAB provisionado e a concessão temporária do exercício ativa (GET incluído), use os endpoints do ciclo corrente:

```sh
for event in example in-transit delivered; do
  ecel-aws001-invoke "$API/shipment-events" "contracts/v1/$event.json"
  ecel-aws001-invoke GET "$API/shipments/shipment-001"   # repetir com backoff até a sequence esperada
done
ecel-aws001-invoke GET "$API/shipments/shipment-001/events"   # histórico
ecel-aws001-invoke GET "$API/shipments?limit=2"               # listagem; continuar com &next_token=<valor devolvido>
```

`$API` é a URL do stage (`https://<api-id>.execute-api.us-east-1.amazonaws.com/lab`). O aceite exige `CREATED`, `IN_TRANSIT` e `DELIVERED`, nesta ordem, 404 para uma remessa inexistente e 400 para um identificador inválido. Repita o ciclo só com um `shipment_id` novo ou depois do Cleanup: os recibos persistem durante o exercício.

Para homologar o cold start, o `POST` de `CREATED` deve ser a primeira requisição autenticada após o Deploy, sem aquecimento. Ele deve retornar 202, e a projeção deve aparecer sem `Status: timeout` nos logs da `consume`. Registre `Init Duration`, `Duration` e `Max Memory Used` das linhas `REPORT` de `ingest`, `consume` e `query`, além do tempo até a projeção.

## Ecossistema ECEL

| Repositório | Responsabilidade |
| --- | --- |
| [ecel](https://github.com/RnN90/ecel) | Governança, padrões de engenharia, roadmap e catálogo |
| [ecel-template](https://github.com/RnN90/ecel-template) | Golden Path para criar LABs e Quality Framework |
| [ecel-modules](https://github.com/RnN90/ecel-modules) | Catálogo incremental de módulos Terraform |
| **ecel-aws-001-serverless-logistics** (este repositório) | AWS-001: Enterprise Serverless Logistics Platform |

## Contribuição, segurança e licença

Veja [CONTRIBUTING.md](CONTRIBUTING.md) e [SECURITY.md](SECURITY.md). Licenciado sob [Apache License 2.0](LICENSE); consulte também [NOTICE](NOTICE).
