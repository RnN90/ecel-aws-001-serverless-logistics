# Atualização de remessa v1

O produtor envia um objeto JSON UTF-8 de até 4 KiB para `POST /shipment-events`. Os oito campos do [exemplo](example.json) são obrigatórios. Rejeitar campos extras e chaves repetidas. O tipo literal é `shipment.status.updated`. A versão é o inteiro 1. Os três identificadores aceitam de 1 a 64 caracteres ASCII, iniciando por letra ou dígito e depois letras, dígitos, hífen ou sublinhado. O produtor preserva event_id e correlation_id nas repetições. occurred_at usa segundos em UTC no formato YYYY-MM-DDTHH:MM:SSZ e uma data válida.

| sequence (inteiro) | status | Anterior exigido |
| --- | --- | --- |
| 1 | CREATED | Ausência da projeção |
| 2 | IN_TRANSIT | CREATED, sequência 1 |
| 3 | DELIVERED | IN_TRANSIT, sequência 2 |

A sequência governa a ordem. Um evento atrasado pelo relógio continua elegível se representar a próxima transição. A entrega é pelo menos uma vez. O recibo é único pelo par (shipment_id, event_id) e contém o SHA-256 dos oito campos em JSON canônico. Uma transação cria o recibo e avança a projeção sob condição. Uma repetição idêntica recebe ack mesmo após o avanço da projeção. Reuso do ID com outro conteúdo, sequência já ocupada por outro ID ou lacuna gera falha por mensagem. A lacuna pode se resolver em retry; conflitos permanentes esgotam as tentativas e chegam à DLQ de processamento. Os recibos duram todo o exercício e o redrive ocorre antes do teardown.

Entrada inválida recebe 400. PutEvents com falha total, parcial ou resposta ambígua recebe 503, permitindo repetição do mesmo evento. O 202 indica aceitação pelo bus. Falha na entrega do target tem DLQ própria; falha na consumidora usa redrive da fila de trabalho. O correlation_id acompanha logs estruturados e o envelope; nenhum payload bruto é registrado.

## Exercício de ordenação offline

Os exemplos [criação](example.json), [em trânsito](in-transit.json) e [entrega](delivered.json) formam uma remessa completa. O teste abaixo entrega os arquivos na ordem 3, 2, 1, repete as mensagens pendentes e registra os resultados de cada tentativa. O resultado esperado é uma única projeção DELIVERED, três recibos e nenhuma falha após a última repetição.

```sh
local/quality/bin/pytest -q -s tests/test_handlers.py -k fixture_replay
```
