# Consulta de remessa v1

`GET /shipments/{shipment_id}` devolve a projeção persistida pela consumidora. Este diretório é byte a byte igual no AWS-001 e no AZURE-001. O [contrato de eventos v1](../v1/README.md) não muda.

| HTTP | Situação | Corpo |
| --- | --- | --- |
| 200 | Projeção encontrada | [Schema](response.schema.json) com exatamente `schema_version`, `shipment_id`, `status` e `sequence` |
| 400 | Identificador fora da regra do contrato v1 (1 a 64 caracteres ASCII), recusado sem acesso ao banco | `{"error":"invalid_shipment_id"}` |
| 401 ou 403 | Chamada sem autenticação ou sem autorização para a operação | Definido pelo gateway |
| 404 | Remessa inexistente ou ainda não processada | `{"error":"shipment_not_found"}` |
| 429 | Throttling do gateway, quando aplicado | Definido pelo gateway |
| 503 | Banco indisponível ou projeção inválida | `{"error":"unavailable"}` |

As respostas da função usam `Content-Type: application/json` e `Cache-Control: no-store`. Cada chamada consulta uma remessa, por chave e sem paginação. Recibos, hashes e metadados do banco nunca aparecem. Outros 5xx emitidos pelo gateway também significam indisponibilidade.

## Consistência

O 202 da ingestão antecede o processamento, então a consulta é eventual. O cliente repete a consulta com backoff (1, 2, 4 e 8 s, até cerca de 30 s) e mantém a maior `sequence` já vista, porque uma leitura pode devolver um estado anterior. Uma remessa parada numa sequência pode indicar lacuna ou mensagem na DLQ.

## Casos compartilhados

Os testes dos dois LABs executam [cases.json](cases.json) contra o handler real, com o banco substituído por um double em memória:

- `deliver`: eventos de `contracts/v1` entregues à consumidora nesta ordem, uma tentativa por item. Falhas de ordenação ficam para a próxima entrega;
- `stored`: projeção gravada diretamente, para simular dado inválido;
- `failure`: falha do banco na leitura;
- `database`: se o handler pode acessar o banco.

Estes casos não são evidência de integração cloud. A homologação usa eventos sintéticos reais e a consulta autenticada.

## Backlog da aplicação

| Funcionalidade | Pré-requisito |
| --- | --- |
| Histórico: `GET /shipments/{shipment_id}/events` | A consumidora precisa persistir os dados de cada evento. Os recibos atuais guardam só o hash. |
| Listagem: `GET /shipments` | Índice de consulta, paginação e limite por página, sem Scan. |
