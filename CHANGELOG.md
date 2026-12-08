# Changelog

## Unreleased

### Reconciliação com pools do Cognito excluídos

- **Correção.** O índice de tags da AWS pode listar um User Pool ou Identity Pool excluído por até 30 dias, e o Cleanup reprovava por isso. O registro é desconsiderado só quando o ARN é desta conta e região e o `Describe` do mesmo ID devolve `ResourceNotFoundException`. Ele fica em `listed_but_absent` no relatório.
- **Preservado.** State vazio, inventário por serviço, espera pelo índice nos demais tipos e falha em AccessDenied, throttling, timeout ou erro genérico. Sem mudança em Terraform, workflows ou permissões.

### Histórico e listagem de remessas (Phase 02.2.3)

- **Funcionalidade.** `GET /shipments/{shipment_id}/events` devolve os eventos aplicados, e `GET /shipments` lista as remessas com paginação. Contrato e casos de teste em `contracts/collections-v1`, idênticos aos do AZURE-001.
- **Dados.** A consumidora grava cada evento aplicado na projeção, na mesma transação do recibo. Recibos e hashes não mudam. Não há migração: o LAB está vazio.
- **Infraestrutura.** Índice esparso `shipments-by-id`, duas rotas e uma permissão de invocação: de 34 para 37 recursos. Só `module.table` passa ao ecel-modules v0.3.0.
- **Segurança.** A role da consulta ganha `dynamodb:Query` só no índice. A workload boundary precisa liberar a mesma ação antes do Deploy. O handler recusa rotas desconhecidas.
- **AWS001-QUERY-COLD-START.** `query` passa de 128 MB e 10 s para 256 MB e 15 s, com a mesma concorrência e os mesmos retries.
- **Pipeline.** O aceite exige exatamente quatro rotas, todas com `AWS_IAM`, e 403 sem assinatura em cada uma.
- **Preservado.** `contracts/v1`, `contracts/query-v1`, configuração de `ingest` e `consume`.

### Cold start da ingestão e da consumidora (AWS001-COLD-START)

- **Correção.** `ingest` e `consume` passam de 128 MB e 5 s para 256 MB e 15 s. A visibilidade da fila, derivada pelo módulo, passa de 60 s para 90 s.
- **Ingestão.** PutEvents com no máximo duas tentativas e timeouts curtos, para o 503 do contrato sair antes do timeout da função. Antes valiam os padrões do SDK: até cinco tentativas e 60 s por leitura.
- **Preservado.** `query`, concorrência, batch, DLQs, idempotência, permissões, 34 recursos e ecel-modules v0.2.0.

### Consulta de remessas (Phase 02.2.2)

- **Funcionalidade.** `GET /shipments/{shipment_id}` devolve a projeção persistida, com autenticação IAM. O contrato e os casos de teste estão em `contracts/query-v1`, idênticos aos do AZURE-001.
- **Infraestrutura.** Nova instância de `lambda-function` (`query`), mais integração, rota e permissão de invocação no root: de 27 para 34 recursos. O catálogo continua no v0.2.0.
- **Segurança.** Role dedicada só com `dynamodb:GetItem` na tabela do LAB, sob a boundary existente.
- **Pipeline.** O preflight P1 considera 6 execuções reservadas. O aceite verifica a função `query` e exige 403 sem assinatura nas duas rotas.
- **Preservado.** Contrato de eventos v1, ingestão e consumidora não mudam.
- **Backlog.** Histórico de eventos e listagem de remessas, com os pré-requisitos no contrato de consulta.

### Módulos consumidos do ecel-modules v0.2.0 (Phase 02.1.2)

- **Composição.** O root deixa de declarar recursos próprios, exceto o event source mapping, e consome do catálogo, pelo SHA completo do release: `dynamodb-table`, `eventbridge-sqs-route`, `lambda-function` (for_each por handler), `http-api-lambda` e `dlq-alarm`, além do `work-queue`.
- **Equivalência.** Comparação offline com a `main` anterior:
  - plan completo com state vazio: 27 recursos, com tipos, ações e atributos idênticos;
  - grafo de dependências idêntico depois do mapeamento.
  
  O `for_each` das funções itera só o ambiente, como antes: as permissões vêm de um mapa à parte, para que log groups e roles não passem a esperar a fila.
- **Endereços.** `moved.tf` registra os 23 endereços renomeados. Os 4 restantes não mudam: o ESM e os três recursos de `module.queue`.
- **Verificação genérica dos módulos remotos.** `terraform_offline.acquired_modules` confere cada chamada `module` do HCL:
  - fonte do catálogo com SHA completo;
  - entrada correspondente no manifest e diretório consumido;
  - clone no commit exato e sem alterações;
  - cópias com exatamente os arquivos não ocultos do commit, com o mesmo conteúdo (blob Git);
  - manifest sem keys duplicadas e com exatamente as chamadas do HCL;
  - `.terraform/modules` sem entradas extras.
  
  A única diferença tolerada é a da aquisição nativa: o `terraform get` copia o pacote para as demais keys sem as entradas ocultas. São recusados:
  - arquivos a mais, ocultos ou não, ou com conteúdo divergente;
  - symlinks, inclusive no commit do catálogo;
  - clone com arquivos ignorados ou em outro commit;
  - diretórios a mais ou caminhos divergentes.
  
  `tests/test_remote_modules.py` cobre esses casos com um repositório Git sintético, sem rede.
  
  `quality_lab.py` aplica documentation, lint e security a cada módulo verificado, sem referência fixa ao `queue`.
- **Testes de composição** preservados, agora pelos outputs dos módulos: rota IAM, conta de origem, retenção dos logs, DLQs distintas e retry limitado.
- **Revisão upstream dos scanners** atualizada em 05/12/2026 16:31Z: TFLint 0.66.0 e Trivy 0.77.0 continuam as mais recentes. O aceite não foi renovado: aprovação, validade e condições estão inalteradas.

### Work Queue consumido do ecel-modules (Phase 02.1.1)

- `module "queue"` passa a consumir `modules/aws/work-queue` do catálogo ecel-modules v0.1.0 (ADR-015), fixado pelo SHA completo do commit do release. Ficam inalterados: nome do bloco, endereços (`module.queue.aws_sqs_queue.{work,dlq}`, `module.queue.aws_sqs_queue_redrive_allow_policy.dlq`), inputs e configuração. O grafo do Terraform é idêntico ao da versão local.
- A aquisição fica separada da validação. `make terraform-modules`, ou o passo do CI, executa o `terraform get`, a única etapa com rede. `terraform_offline.py` confere manifest, fonte do catálogo, SHA do clone e ausência de alterações, e usa `init -get=false`. `quality_lab.py` aplica os gates de documentação, lint e segurança ao módulo adquirido. O Trivy do root resolve o módulo pelo `modules.json`.
- `terraform/modules/work-queue` foi removido depois da validação do consumo remoto no CI. Os runs `queue_*` saíram do LAB; asserts idênticos estão em `modules/aws/work-queue/tests/contract.tftest.hcl` no mesmo SHA. `local_contract` continua validando `module.queue` na composição.

### Reconcile — defasagem da Resource Groups Tagging API

- No cleanup 47245221448, o reconcile recusou o ARN do Event Source Mapping (`aws_lambda_event_source_mapping.work`) que o destroy já tinha excluído às 01:42:41Z: a Tagging API ainda o listava cerca de 3 min depois e deixou de listar em menos de 6 min, sem nenhuma escrita na conta nesse intervalo.
- `residuals` passa a usar `reconcile` (Evidence-Based Gating):
  - inventário vazio: PASS imediato, sem espera;
  - reconsulta limitada (backoff 15/30/60/120 s, prazo de 600 s) só da categoria afetada, e só quando todo resíduo é um ARN de Event Source Mapping em `tagged` que `lambda get-event-source-mapping` declara inexistente (`ResourceNotFoundException`);
  - recurso presente, AccessDenied, throttling, timeout, outra categoria, falha de consulta ou prazo excedido: FAIL;
  - nada é excluído automaticamente.
- Diagnóstico sanitizado (contas mascaradas, tentativas, tempo, categorias e resultado) no log e no Step Summary, inclusive quando o reconcile recusa.
- Sem mudança de IAM: a ci-plan já tem `lambda:GetEventSourceMapping` (`LabEventSourceMappingReadAfterDelete`).

### On-Demand Infrastructure Lifecycle Management

- Remove a Approved Execution Window: input `starts_at`, subcomando `window`, TTL de 24 h, variável `starts_at` e tag `expires_at`. O manifest do saved plan passa ao schema 2, sem `starts_at`. Continuam iguais a validade de 4 h do plan, os vínculos de integridade, a aprovação humana e as tags de ownership.

### DECISION-06 — separação dos controles dos scanners remotos

- Revisão upstream atrasada (> `maximum_age_hours`) passa a gerar WARNING no runner, sem renovar o aceite. Continuam bloqueando: aceite expirado, suspenso ou com stop_flags; versão fora do escopo (verificada por SHA-256 antes do guard); release oficial nova registrada; revisão com data futura; contexto de runner ou credenciais fora do escopo. Findings e exit codes dos scanners não mudam.
- Revisão upstream de 04/12/2026: TFLint 0.66.0 e Trivy 0.77.0 continuam as releases mais recentes; hashes fixados iguais aos checksums oficiais.

### Golden Path de CI/CD (Pipeline-Driven Infrastructure Deployment)

- ADR-002: plan, apply e destroy oficiais somente no GitHub Actions, com OIDC, Quality Gates, state remoto exclusivo e aprovação humana.
- `ci.yml`, `deploy.yml`, `cleanup.yml` e `quality-gates.yml` (reusable, referência local no mesmo commit), mais a composite action `lab-session` (Terraform verificado, OIDC, Identity Guard e backend).
- `scripts/pipeline.py`: identidade, preflight P1, tfvars, manifest e verificação do saved plan, resumo sanitizado, inventário e resíduos; testes em `tests/test_pipeline.py`.
- `quality_lab.py` admite execução no runner: TFLint e Trivy ficam BLOCKED, sem executar, enquanto não houver aceite remoto vigente. `repository_checks.py` vem do ecel-template (`feat/job-scoped-oidc-check`) e aceita `id-token: write` só no nível de job dos workflows autenticados.

### Aprovação do Golden Path

- DECISION-06: guard `remote_scanner_guard.py` e registro `governance/remote-scanner-acceptance.json` (modelo RB-002 + revisão upstream da RS-001). A revisão de 01/12/2026 encontrou o Trivy v0.77.0, e os scanners ficam BLOCKED até a reavaliação.
- O resumo do plan inclui trust policies e permissions boundaries das roles IAM, com o ID da conta mascarado, e recusa role sem a workload boundary do LAB.

- Reavaliação da DECISION-06: o Trivy 0.77.0 (release corrigida do CVE-2026-128085) substitui o 0.76.2 no lock, sincronizado com o ecel-template. O TFLint 0.66.0 continua sob a exceção, sem versão corrigida. Validade e condições inalteradas.
- CI: `AZURE_EXTENSION_DIR` da imagem não é credencial; o mirror do provider instala o módulo local antes e aceita o layout empacotado.

### Implementação local do AWS-001

- Contrato v1 de eventos sintéticos, processamento transacional e falhas parciais por mensagem.
- Root Terraform em us-east-1 e módulo local de fila e DLQ com validação por provider mock.
- Snapshot do Quality Framework identificado em `governance/repository.json` e `template-inventory.json`.

### Revisão final de engenharia

- Repositório reduzido ao estágio real de Architecture Design: README, arquitetura conceitual, licença e arquivos de colaboração.
- Adiados até a Infrastructure Engineering: Quality Framework, fixture sintética, `Makefile`, `src/`, `terraform/`, `policy/`, `metadata.json`, pins Python e placeholders de desafios, assessment, FinOps e ADRs. A adoção seguirá o Golden Path.

### Histórico anterior

- Bootstrap inicial e política de documentação preservados no histórico.
- Localização integral da prosa e preservação da terminologia técnica.
- Consolidação de cenário, implementação futura e desafios do AWS-001, com referências às fontes oficiais.
- Framework, pins, locks, licenças e fixtures técnicas preservados. Sem release, Deployment ou ativação de Workflow.
