import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
from test_handlers import MemoryTable, record

import handlers

CONTRACTS = Path(__file__).parents[1] / "contracts"
ROUTE = "GET /shipments/{shipment_id}"
CASES = json.loads((CONTRACTS / "query-v1/cases.json").read_text())


class QueryTable(MemoryTable):
    """Acrescenta a leitura da projeção ao modelo usado pela consumidora. Scan e Query não existem aqui."""

    def __init__(self, stored=None, failure=None):
        super().__init__()
        self.stored, self.failure, self.reads = stored, failure, []

    def get_item(self, **request):
        if request["Key"]["sk"] != {"S": "projection"}:
            return super().get_item(**request)
        self.reads.append(request)
        if self.failure:
            raise RuntimeError("private detail: " + self.failure)
        if self.stored is not None:
            return {
                "Item": {
                    key: {"N": str(value)} if isinstance(value, int) else {"S": value}
                    for key, value in self.stored.items()
                }
            }
        current = self.projections.get(request["Key"]["pk"]["S"])
        if current is None:
            return {}
        return {
            "Item": {"sequence": {"N": str(current[0])}, "status": {"S": current[1]}}
        }


def deliver(db, names, monkeypatch):
    monkeypatch.setattr(handlers, "client", lambda _: db)
    for name in names:
        event = json.loads((CONTRACTS / "v1" / name).read_text())
        handlers.consume({"Records": [record(name, event)]}, None)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_shared_contract(case, monkeypatch, capsys):
    db = QueryTable(case.get("stored"), case.get("failure"))
    monkeypatch.setenv("TABLE_NAME", "shipments")
    deliver(db, case.get("deliver", []), monkeypatch)
    monkeypatch.setattr(handlers, "query_database", lambda: db)
    before = dict(db.receipts), dict(db.projections)
    capsys.readouterr()

    answer = handlers.query(
        {"routeKey": ROUTE, "pathParameters": {"shipment_id": case["shipment_id"]}},
        None,
    )

    assert answer["statusCode"] == case["expect"]["http"]
    assert json.loads(answer["body"]) == case["expect"]["body"]
    assert answer["headers"] == {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
    }
    assert (dict(db.receipts), dict(db.projections)) == before
    assert db.reads == (
        [
            {
                "TableName": "shipments",
                "Key": {"pk": {"S": case["shipment_id"]}, "sk": {"S": "projection"}},
                "ConsistentRead": True,
                "ProjectionExpression": "#seq, #status",
                "ExpressionAttributeNames": {"#seq": "sequence", "#status": "status"},
            }
        ]
        if case["database"]
        else []
    )
    log = capsys.readouterr().out
    assert json.loads(log)["outcome"].startswith("query_")
    assert "private detail" not in log + answer["body"]


def test_async_processing_is_visible_to_the_client(monkeypatch):
    """404 enquanto a fila não foi processada; depois cada estado, na ordem."""
    db = QueryTable()
    monkeypatch.setenv("TABLE_NAME", "shipments")
    monkeypatch.setattr(handlers, "query_database", lambda: db)
    request = {"routeKey": ROUTE, "pathParameters": {"shipment_id": "shipment-001"}}
    seen = [handlers.query(request, None)]
    for name in ("example.json", "in-transit.json", "delivered.json"):
        deliver(db, [name], monkeypatch)
        seen.append(handlers.query(request, None))
    assert [answer["statusCode"] for answer in seen] == [404, 200, 200, 200]
    assert [json.loads(answer["body"])["sequence"] for answer in seen[1:]] == [1, 2, 3]


@pytest.mark.parametrize("request_", [{}, {"pathParameters": None}])
def test_missing_path_parameter_is_invalid(request_, monkeypatch):
    monkeypatch.setattr(handlers, "query_database", pytest.fail)
    assert handlers.query({"routeKey": ROUTE} | request_, None)["statusCode"] == 400


# Acima do maior cold start medido a 128 MB (6,1 s, com a primeira chamada), em 07/12/2026.
COLD_START = 7


@pytest.mark.parametrize(
    ("factory", "service", "file", "setting", "timeout", "margin"),
    [
        (
            handlers.query_database,
            "dynamodb",
            "main.tf",
            "timeout = 15",
            15,
            COLD_START + handlers.PAGE_BUDGET,
        ),
        (handlers.event_publisher, "events", "main.tf", "timeout = 15", 15, COLD_START),
    ],
)
def test_sdk_budget_fits_the_function_timeout(
    factory, service, file, setting, timeout, margin, monkeypatch
):
    """O pior caso do SDK (tentativas, timeouts e backoff) deixa margem para o cold start e o 503."""
    seen = {}
    boto3, botocore, config = (
        ModuleType(name) for name in ("boto3", "botocore", "botocore.config")
    )
    config.Config = lambda **options: options
    boto3.client = lambda service, config: seen.update(config, service=service)
    for module in (boto3, botocore, config):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    factory.cache_clear()
    factory()
    factory.cache_clear()
    assert seen["service"] == service
    attempts = seen["retries"]["total_max_attempts"]
    worst = attempts * (seen["connect_timeout"] + seen["read_timeout"]) + attempts - 1
    lab = Path(__file__).parents[1] / "terraform/environments/lab"
    assert setting in (lab / file).read_text()
    assert worst + margin <= timeout
