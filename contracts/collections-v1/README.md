# Histórico e listagem de remessas v1

Este diretório é byte a byte igual no AWS-001 e no AZURE-001. O [contrato de eventos v1](../v1/README.md) e a [consulta individual v1](../query-v1/README.md) não mudam. As duas operações abaixo atendem ao backlog registrado na consulta individual.

| Operação | Resposta 200 |
| --- | --- |
| `GET /shipments/{shipment_id}/events` | [Histórico](history.schema.json): `schema_version`, `shipment_id` e `events`, com `event_id`, `sequence`, `status` e `occurred_at` |
| `GET /shipments` | [Listagem](list.schema.json): `schema_version`, `shipments` (`shipment_id`, `status` e `sequence`) e `next_token` |

## Histórico

- Contém só os eventos aplicados, em ordem de `sequence`. Repetições, conflitos e eventos fora de ordem não entram. `occurred_at` é informativo e não ordena.
- Cada evento é gravado na projeção, na mesma transação do recibo e do avanço de estado. Recibos e hashes não mudam e nunca aparecem na resposta.
- O desenho atende ao contrato atual, de no máximo três eventos por remessa. Não é um modelo genérico de Event Sourcing: um contrato com histórico longo exige itens separados e paginação.

## Listagem

- **Ordem:** `shipment_id` crescente em ASCII: hífen, dígitos, maiúsculas, sublinhado e minúsculas. Não há filtro por status nem ordem por data.
- **`limit`:** de 1 a 100, padrão 20, sem sinal nem zero à esquerda.
- **`next_token`:** valor opaco de até 128 caracteres, devolvido sem alteração na chamada seguinte. `null` indica a última página. Lista vazia é 200 com `next_token` nulo.
- **Validação:** o token é entrada não confiável, sem assinatura. A função confere tamanho, codificação, operação, versão e identificador. Um token forjado só muda o ponto de partida em dados que o cliente já pode listar, e não concede acesso.
- **Sem snapshot entre páginas:** uma remessa não se repete numa varredura, mas pode mudar de estado durante ela. Uma remessa criada antes do cursor só aparece na próxima varredura.
- **Consistência eventual:** a listagem pode atrasar em relação à consulta individual. Para o estado de uma remessa, use a consulta individual.

## Erros

| HTTP | Corpo | Situação |
| --- | --- | --- |
| 400 | `{"error":"invalid_shipment_id"}` | Identificador fora do contrato v1 (histórico) |
| 400 | `{"error":"invalid_limit"}` | `limit` fora da regra |
| 400 | `{"error":"invalid_token"}` | `next_token` fora da regra |
| 400 | `{"error":"invalid_parameter"}` | Parâmetro desconhecido ou repetido, codificação inválida ou query string acima de 512 caracteres. O histórico não aceita parâmetros |
| 401 ou 403 | Definido pelo gateway | Sem autenticação ou sem autorização para a operação |
| 404 | `{"error":"shipment_not_found"}` | Remessa inexistente ou ainda não processada (histórico) |
| 429 | Definido pelo gateway | Throttling do gateway, quando aplicado |
| 503 | `{"error":"unavailable"}` | Banco indisponível ou limitado, prazo esgotado, dado inválido ou fora de ordem |

Todo 400 da função sai sem acesso ao banco. As respostas da função usam `Content-Type: application/json` e `Cache-Control: no-store`.

## Casos compartilhados

Os testes dos dois LABs executam [cases.json](cases.json) contra o handler real, com o banco substituído por um double em memória:

- `operation`, `shipment_id` e `query`: a chamada, com a query string bruta;
- `deliver`: eventos de `contracts/v1` entregues nesta ordem, uma tentativa por item. `with` substitui campos do evento;
- `stored`: projeção gravada diretamente, para simular dado inválido;
- `failure`: falha do banco na leitura;
- `database`: se o handler pode acessar o banco.

Estes casos não são evidência de integração cloud. A ordenação real de cada banco é verificada na homologação.
