# Arquitetura do AWS-001

O owner aprovou a arquitetura do núcleo e a implementação local em 30/11/2026. O LAB usa dados sintéticos, Terraform, Python e GitHub Actions como destino de CI/CD. A implementação atual possui apenas validação local. O nível L3 Advanced continua proposto. Os desafios admitem intervenção humana explícita e usam assessment read-only.

A proposta original indicava sa-east-1, escrita DynamoDB na ingestão e serviços adicionais a avaliar. A ADR-018 fixa us-east-1; a decisão do LAB concentra as escritas na consumidora e separa entrega e processamento. [ADR do núcleo](decisions/001-nucleo-serverless.md)

## Núcleo aprovado

**Enterprise Serverless Logistics Platform.** O participante constrói, opera e investiga o percurso de uma atualização sintética de remessa, da entrada à recuperação de uma falha. O primeiro exercício concentra as competências L3 propostas em um fluxo completo. Os limites do exercício orientam o próximo aceite operacional.

### Fluxo e contrato

```mermaid
flowchart LR
    A[Operador com sessão temporária] -->|POST assinado| B[API Gateway HTTP API]
    B --> C[Lambda de ingestão]
    C -->|PutEvents| D[EventBridge]
    D --> E[SQS standard]
    D -. falha de entrega .-> F[DLQ do target]
    E --> G[Lambda consumidora]
    E -. tentativas esgotadas .-> H[DLQ de processamento]
    G -->|TransactWriteItems| I[(DynamoDB on-demand)]
```

O produtor chama `POST /shipment-events` com IAM/SigV4. O [contrato v1](../contracts/v1/README.md) define os oito campos, o limite de 4 KiB, as transições e as respostas. A ingestão retorna 202 após conferir o resultado individual de PutEvents. Uma falha transitória gera 503 e o cliente repete o mesmo ID com backoff limitado. A confirmação de entrada antecede o processamento.

A proposta transfere a escrita DynamoDB da ingestão para a consumidora. Assim o aceite não depende de duas escritas independentes. Uma transação insere o recibo do evento com condição de ausência e atualiza a projeção da remessa com condição sobre a sequência e o estado anterior. A partição identifica a remessa e a sort key distingue a projeção dos recibos. Guardar hash do conteúdo normalizado no recibo. Após conflito, leitura consistente distingue duplicata idêntica (ack), mesmo ID com outro conteúdo (falha observável) e lacuna de sequência (retry). Eventos terminais inválidos seguem à DLQ após tentativas limitadas. A retenção dos recibos cobre toda a janela de replay do exercício.

Começar com batch de 5, resposta parcial por mensagem, timeout da consumidora de 15 s, visibilidade de 90 s (6 vezes o timeout), sem batching window e maxReceiveCount de 5. SQS standard pode repetir ou reordenar entregas. Configurar também retry limitado no target EventBridge e DLQ própria para falhas antes da fila principal. Restringir SendMessage das regras por SourceArn. Retenção proposta de 1 dia na fila e 4 dias nas DLQs, sujeita ao teardown em 24 h. Registrar event_id, shipment_id sintético, sequência e resultado nos limites assíncronos. Usar métricas de erros, throttling, idade da fila e mensagens nas DLQs, alarmes e traces amostrados. Correlacionar por event_id mesmo onde o trace não se propagar. CloudTrail existente cobre ações administrativas conforme cobertura verificada. O exercício dispensa um novo trail. Step Functions/SNS dependem de um fluxo de exceção que justifique orquestração e notificação. Bedrock depende de objetivo, modelo e verba próprios. Essas extensões ficam fora do custo e do aceite da primeira fatia.

### Orçamento de tempo das funções

Com 128 MB e 5 s, o primeiro cold start das duas funções estourou o timeout na homologação de 07/12/2026. A ingestão devolveu 500, fora do contrato, e a projeção só apareceu no retry do SQS. A `query`, também com 128 MB, levou 6,1 s na primeira chamada. A memória usada ficou entre 80 e 90 MB, e a fase de init, em 0,13 s: o SDK é carregado dentro do handler, com a CPU proporcional à memória.

- **Ingestão e consumidora:** 256 MB e 15 s. O limite comporta o maior cold start medido, mesmo sem ganho de CPU.
- **PutEvents:** no máximo duas tentativas, com 1 s de conexão e 2 s de leitura. O pior caso, 7 s com o backoff, deixa 8 s para o cold start e o 503 do contrato. O cliente repete o mesmo ID.
- **Consumidora:** timeouts e retries padrão do SDK. Uma função interrompida devolve o lote à fila, e os recibos tornam a repetição segura.
- **Consulta:** 256 MB e 15 s. Cada operação faz uma chamada ao DynamoDB, com no máximo duas tentativas de 1 s de conexão e 1 s de leitura: 5 s no pior caso, com o backoff. A listagem só inicia outra página interna nos primeiros 2 s. Sobram 8 s para o cold start, que chegou a 6,1 s com 128 MB.
- **Efeito da visibilidade de 90 s:** uma mensagem que sempre falha chega à DLQ em cerca de 7,5 min, e não mais em 5 min.

### Consulta de remessas

`GET /shipments/{shipment_id}` usa a mesma HTTP API, com IAM/SigV4, e uma função dedicada. O [contrato de consulta](../contracts/query-v1/README.md) é byte a byte o do AZURE-001. Comando e consulta se separam por função e identidade, sem outro gateway ou banco:

- a role `ecel-aws-001-lab-query` só tem `dynamodb:GetItem` na tabela do LAB e `dynamodb:Query` no índice da listagem, além de logs e X-Ray, sob a mesma boundary;
- na tabela, o handler lê apenas a chave `projection`, com `ConsistentRead`, e devolve só os campos do contrato. O IAM não separa projeção e recibos da mesma partição, então essa restrição é do código e dos testes;
- a concorrência reservada é 2, e o total do LAB passa de 4 para 6.

Integração, rota e permissão de invocação ficam no root, porque o módulo `http-api-lambda` v0.2.0 declara uma rota. 
### Histórico e listagem

As duas operações usam a mesma HTTP API e a mesma função de consulta. O [contrato de coleções](../contracts/collections-v1/README.md) é byte a byte o do AZURE-001.

- **Histórico.** A consumidora grava `event_id`, `sequence`, `status` e `occurred_at` de cada evento aplicado na projeção, na mesma transação do recibo. A consulta é um `GetItem`. O desenho atende ao limite atual de três eventos por remessa e não é um modelo genérico de Event Sourcing.
- **Listagem.** `Query` no índice esparso `shipments-by-id`, com `list_pk` como partition key e o `shipment_id` como sort key. Só as projeções têm `list_pk`. O índice projeta `status` e `sequence`, sem histórico, recibos ou hashes. Não há Scan.
- **Partição única do índice.** Uma partição comporta 1.000 unidades de escrita e 3.000 de leitura por segundo, e a API aceita 5 requisições por segundo. Distribuir o índice em várias partition keys passa a ser necessário se as escritas sustentadas se aproximarem de 500 por segundo, ou se aparecer throttling de escrita no índice, que também recusa escritas na tabela. O cursor não depende do número de partições, então o contrato não muda.
- **Ordem.** A função recusa com 503 uma página fora da ordem ASCII, em vez de pular remessas.
- **Rotas.** O HTTP API tem exatamente quatro rotas, todas com `AWS_IAM`, sem `$default` nem rota greedy ou proxy. A concessão do exercício depende disso, e o aceite confere o inventário.

### Repositório, módulos e backend

O repositório dedicado já existe. A decisão está em `docs/decisions/`. O snapshot local do Golden Path está identificado no inventário. O root `terraform/environments/lab/` fixa versões, provider, lockfile e backend parcial, compõe recursos e documenta entradas e saídas. Os componentes reutilizáveis vêm do catálogo `ecel-modules` v0.2.0 (ADR-015), fixados pelo SHA completo do commit do release: `queue` (`work-queue`), `table` (`dynamodb-table`, no v0.3.0 por causa do índice), `events` (`eventbridge-sqs-route`, com a DLQ de entrega), `function` (`lambda-function`, uma instância por handler, com role, boundary, política mínima e log group), `api` (`http-api-lambda`) e `dlq_alarm` (`dlq-alarm`). O catálogo valida e testa o contrato de cada módulo com provider mock. O LAB mantém a composição: nomes, permissões entre componentes, o event source mapping e os testes de composição. `moved.tf` registra a correspondência com os endereços anteriores. A aquisição (`terraform get`) é separada da validação offline, que confere HCL, manifest, SHA e conteúdo de cada módulo. `src/` contém handlers Python; `tests/` cobre contrato, concorrência, ordem, duplicata e falha parcial. Acrescentar desafios, assessment e cleanup quando verificáveis.

Iniciar diretamente no bucket versionado da Foundation, em `labs/aws-001/lab/terraform.tfstate`, com TLS, `encrypt=true` e `use_lockfile=true`. Fixar conta esperada no backend e no provider, região us-east-1 e workspace default. Abortar se houver state local prévio, objeto remoto inesperado, divergência de identidade ou writer concorrente. Em retomada autorizada, conferir a identidade do state existente. DynamoDB pertence à aplicação. O backend usa lock S3 nativo. A política do bucket preserva o state final e seu histórico após o teardown.

### Identidade e pipeline

A administração da plataforma controla Identity Center, provider OIDC e boundary. O operador entra por MFA, device code e no-browser no runtime isolado e mantém o acesso de leitura permanente. Para o exercício propor uma concessão temporária apenas para invocar a rota e executar o redrive aprovado entre as filas do LAB. Separar permissões de investigação das de intervenção, preservar os guards e os caches dedicados. As funções de ingestão e consumo têm roles próprias, respectivamente para o bus exato e para fila, tabela e telemetria necessárias.

AW-003 fase 2 foi adiada até existir um workflow cloud consumidor. Apresentar o workflow e a matriz de permissões juntos. Reusar o provider GitHub quando compatível, verificar o subject realmente emitido e exigir StringEquals em sub exato por environment e aud=sts.amazonaws.com. Somente main protegida, sessões de até 1 h, boundary em /ecel/, sem trust a fork/PR. Assessment lê os sinais do LAB; plan lê recursos/state e manipula apenas o lock; deploy grava o state e gerencia exclusivamente os recursos nominados, incluindo cleanup protegido. A escrita de segmentos e telemetria X-Ray exige Resource=* e recebe condição de região. PassRole fica limitado às roles de execução específicas e ao serviço Lambda. Distinguir ações que suportam condições de tag e região das exceções globais. Testar negação cruzada entre LABs, conta errada e tentativa de alterar IAM de plataforma. Revalidar subject e disponibilidade de reviewer antes de autorizar IAM. O Bootstrap da Foundation conserva seu escopo original.

1. Iniciar com workflow_dispatch, contents: read, actions por SHA e runner efêmero. Validar código localmente e homologar quality em separado antes de habilitar triggers.
2. Aplicar fmt, validate sem backend, TFLint, Trivy, terraform test, OPA sobre metadados, terraform-docs, Ruff, mypy, pytest, uv lock e pip-audit aos caminhos reais. Conferir compatibilidade do layout com o runner do template. Validar limites, schema, política e resultado parcial. Falha HIGH/CRITICAL sem exceção específica, alvo vazio ou ferramenta indisponível bloqueiam a etapa. G07 segue DEFERRED sob o controle compensatório aprovado para o escopo aplicável. Registrar revisão explícita de diff/staging e cobertura antes de publicar. O baseline de quality sozinho não homologa o LAB.
3. Após autorização, jobs cloud separados usam id-token: write somente no job consumidor. Plan com guard, lock e digest do plan, revisão de escopo/custo e aprovação no environment de deploy. Aplicar o mesmo plan vinculado ao commit e ambiente, invalidá-lo após drift. Serializar por ambiente. Guardar plans em local privado de acesso limitado.
4. Assessment apenas lê. Cleanup usa dispatch, novo plan de destruição revisado e aprovação humana. Mudanças intencionais do participante permanecem até o cleanup autorizado.

### FinOps e teardown

Budget mensal existente de USD 25 na member account. A configuração não filtra por serviço, tag, região ou LAB. Exclui créditos e reembolsos e alerta em 50/80/100% ACTUAL e 100% FORECASTED. O consumo do LAB participa do total da conta. O nome do budget identifica sua administração pela Foundation. O exercício prevê acompanhamento por inventário e tags de alocação quando ativas, verificação posterior de faturamento e envelope aprovado de USD 1 por exercício. O budget envia alertas, sem impor teto nem iniciar teardown.

Estimativa de engenharia em us-east-1 para até 1.000 eventos de 4 KiB em 24 h, duas funções de 256 MiB por 200 ms por evento, até 20% de entregas adicionais, 10 MB totais de logs, traces sob hipótese de amostragem de 5% (o reservatório pode elevar a fração em baixo volume), dois alarmes standard e tráfego de resposta pequeno. Sem Free Tier ou créditos. Ordens de grandeza para revisão antes do deployment:

| Componente | Modelo para uma execução | Estimativa USD |
| --- | --- | ---: |
| HTTP API, Lambda, EventBridge | 1.000 requests, até 2.400 invocações e 120 GB-s, até 1.200 eventos customizados | < 0,01 |
| SQS e DynamoDB | Incluir polling durante 24 h, retry e escritas transacionais de recibo e projeção | < 0,05 |
| Logs, alarmes, traces | Ingestão, consultas limitadas, retenção de 7 dias e alarmes proporcionais à janela | < 0,05 |
| S3 e transferência | State pequeno, versões, locks e respostas curtas | < 0,01 |

Estimativa incremental inferior a USD 0,12 sob essas premissas. A camada de consulta acrescenta menos de USD 0,01 por 1.000 consultas (HTTP API a USD 1 por milhão, Lambda de 256 MiB, uma leitura por chamada e logs). O índice acrescenta uma unidade de escrita por evento, e uma página de 100 remessas lê cerca de 12 KB, ou 1,5 unidade de leitura eventual. Em repouso permanecem polling, alarmes, armazenamento e retenções, estimados abaixo de USD 0,05 por 24 h no mesmo perfil. Recalcular se houver aumento de concorrência, consultas extensas, novos trails, métricas customizadas ou retries contínuos. Reservar concorrência e limitar taxa na API. O custo efetivo requer reconciliação posterior à disponibilização da fatura. Referências de cálculo: [API Gateway](https://aws.amazon.com/api-gateway/pricing/), [Lambda](https://aws.amazon.com/lambda/pricing/), [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/).

Aplicar program=ECEL, lab_id, environment, owner, cost_center, data_classification=synthetic em todos os recursos compatíveis. Lifecycle sob demanda (On-Demand Infrastructure Lifecycle Management): o LAB fica provisionado até o owner solicitar o cleanup, sem destruição automática. Antes do teardown, interromper entrada, verificar backlog e DLQs e guardar evidência sanitizada. Conferir o destroy plan contra inventário, conta e prefixo. Após execução autorizada, reconciliar state, APIs por serviço e tags, incluindo recursos sem tag, event source mappings, regras e targets, filas, APIs, funções, versões, tabela, roles e logs. Distinguir retenções intencionais (logs até 7 dias, evidência e histórico de state) e registrar owner e prazo. Grupos de logs retidos precisam de remoção aprovada após a retenção dos eventos. Conferir também componentes globais e gastos tardios.

### Exercício, aceite e publicação

1. Registrar baseline, versão e timestamp. Enviar 100 eventos válidos e medir tempo até a projeção. Meta proposta: pelo menos 95% em 30 s sem falha induzida.
2. Reenviar o mesmo evento três vezes e entregar sequências fora de ordem. Conferir uma única transição por evento e projeção final coerente. Identidade sem permissão recebe acesso negado.
3. Introduzir uma falha controlada exclusiva da fixture. Localizar a mensagem pelo ID, distinguir falha de entrega de falha do consumidor, corrigir a condição e executar redrive limitado da DLQ de processamento. Para falha anterior à fila, validar a regra e republicar pelo produtor com o mesmo event_id. Conferir recibo único, drenagem e continuidade do fluxo.
4. O assessment registra esperado/observado, versão, duração, correlação, inventário e custo estimado. Aprovação exige todos os controles críticos de segurança, evidência de idempotência, recuperação, objetivo de latência e teardown verificado. Evidência insuficiente mantém o item pendente.

O ciclo editorial segue o [programa ECEL](https://github.com/RnN90/ecel/blob/main/docs/PROGRAM.md). No site pessoal, usar o template editorial e um Markdown em content/blog/aws/ para renanortega.com.br. Estrutura: problema logístico, diagrama, alternativas e escolha, evidência de duplicidade e recuperação, custos previstos/observados, teardown, limitações e link para o repositório. O passo a passo permanece no LAB. Revisar anonimização, contrato de conteúdo, build e aprovação editorial antes da publicação.

Contrato, handlers, módulo, root e workflow local compõem o checkpoint atual. O próximo checkpoint trata findings de quality e valida o executor de plan antes da homologação do workflow cloud. AWS-R01, revisão RS-005, identidade do consumidor, envelope FinOps, região documentada e aprovação de deployment precedem o primeiro provisionamento. ECEL-FND-019 exige procedimento homologado para futuras migrações. O desenho e o caminho de criação direta do state podem avançar independentemente dessa investigação.
