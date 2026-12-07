import json
import re
from pathlib import Path

import pytest
from test_handlers import MemoryTable, record

import handlers

ROOT = Path(__file__).parents[1]
CONTRACTS = ROOT / "contracts"
CASES = json.loads((CONTRACTS / "collections-v1/cases.json").read_text())
ROUTES = {
    "history": "GET /shipments/{shipment_id}/events",
    "list": "GET /shipments",
}


def attribute(value):
    if isinstance(value, list):
        return {"L": [attribute(item) for item in value]}
    if isinstance(value, dict):
        return {"M": {key: attribute(item) for key, item in value.items()}}
    return {"N": str(value)} if isinstance(value, int) else {"S": value}


class CollectionTable(MemoryTable):
    """GetItem da projeção e Query no índice, com páginas internas menores que o Limit. Scan não existe aqui."""

    def __init__(self, stored=None, failure=None, internal_page=40):
        super().__init__()
        self.stored, self.failure, self.internal_page = stored, failure, internal_page
        self.reads = []

    def get_item(self, **request):
        if request["Key"]["sk"] != {"S": "projection"}:
            return super().get_item(**request)
        self.reads.append("get_item")
        if self.failure:
            raise RuntimeError("private detail: " + self.failure)
        assert request["ConsistentRead"]
        assert request["ProjectionExpression"] == "#seq, #status, #events"
        if self.stored is not None:
            return {"Item": attribute(self.stored)["M"]}
        shipment = request["Key"]["pk"]["S"]
        if shipment not in self.projections:
            return {}
        sequence, status = self.projections[shipment]
        events = {"L": self.histories[shipment]}
        return {
            "Item": attribute({"sequence": sequence, "status": status})["M"]
            | {"events": events}
        }

    def query(self, **request):
        self.reads.append("query")
        if self.failure:
            raise RuntimeError("private detail: " + self.failure)
        assert request["TableName"] == "shipments"
        assert request["IndexName"] == "shipments-by-id"
        assert request["ProjectionExpression"] == "pk, #seq, #status"
        assert "FilterExpression" not in request and "ConsistentRead" not in request
        values = dict(request["ExpressionAttributeValues"])
        assert values.pop(":list") == {"S": "shipments"}
        condition, after = "list_pk = :list", ""
        if values:
            condition += " AND pk > :after"
            after = values[":after"]["S"]
        assert request["KeyConditionExpression"] == condition
        if "ExclusiveStartKey" in request:
            after = max(after, request["ExclusiveStartKey"]["pk"]["S"])
        size = min(request["Limit"], self.internal_page)
        found = sorted(item for item in self.index if item > after)[:size]
        items = [
            attribute(
                dict(
                    zip(
                        ("pk", "sequence", "status"),
                        (item, *self.projections[item]),
                        strict=True,
                    )
                )
            )["M"]
            for item in found
        ]
        # Como no serviço: a chave volta sempre que a página enche, mesmo sem mais itens.
        last = (
            {
                "LastEvaluatedKey": {
                    "pk": {"S": found[-1]},
                    "sk": {"S": "projection"},
                    "list_pk": {"S": "shipments"},
                }
            }
            if len(found) == size
            else {}
        )
        return {"Items": items} | last


def deliver(db, items, monkeypatch):
    monkeypatch.setattr(handlers, "client", lambda _: db)
    for item in items:
        name, changes = (
            (item, {}) if isinstance(item, str) else (item["event"], item["with"])
        )
        event = json.loads((CONTRACTS / "v1" / name).read_text()) | changes
        handlers.consume({"Records": [record(name, event)]}, None)


@pytest.fixture
def call(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "shipments")

    def run(db, operation, shipment_id=None, query=""):
        monkeypatch.setattr(handlers, "query_database", lambda: db)
        request = {"routeKey": ROUTES[operation], "rawQueryString": query}
        if shipment_id is not None:
            request["pathParameters"] = {"shipment_id": shipment_id}
        return handlers.query(request, None)

    return run


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_shared_contract(case, call, monkeypatch, capsys):
    db = CollectionTable(case.get("stored"), case.get("failure"))
    deliver(db, case.get("deliver", []), monkeypatch)
    capsys.readouterr()

    answer = call(db, case["operation"], case.get("shipment_id"), case.get("query", ""))

    assert answer["statusCode"] == case["expect"]["http"]
    assert json.loads(answer["body"]) == case["expect"]["body"]
    assert answer["headers"] == {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
    }
    expected = {"history": "get_item", "list": "query"}[case["operation"]]
    assert set(db.reads) == ({expected} if case["database"] else set())
    log = capsys.readouterr().out
    assert json.loads(log)["outcome"].startswith(case["operation"] + "_")
    assert "private detail" not in log + answer["body"]
    for internal in ("digest", "list_pk", "event#", "projection"):
        assert internal not in answer["body"]


@pytest.mark.parametrize("internal_page", [1, 2, 3, 100])
@pytest.mark.parametrize("limit", [1, 2, 7, 100])
def test_pages_cover_every_shipment_once(call, monkeypatch, limit, internal_page):
    db = CollectionTable(internal_page=internal_page)
    ids = ["b-1", "B_1", "b1", "a", "Z", "0", "a_b"]
    deliver(
        db,
        [{"event": "example.json", "with": {"shipment_id": item}} for item in ids],
        monkeypatch,
    )
    seen, query = [], f"limit={limit}"
    for _ in ids:
        body = json.loads(call(db, "list", query=query)["body"])
        seen += [item["shipment_id"] for item in body["shipments"]]
        if body["next_token"] is None:
            break
        query = f"limit={limit}&next_token={body['next_token']}"
    assert body["next_token"] is None
    assert seen == sorted(ids)


def test_internal_pagination_stops_at_the_budget(call, monkeypatch):
    db = CollectionTable(internal_page=1)
    deliver(
        db,
        [{"event": "example.json", "with": {"shipment_id": item}} for item in "abc"],
        monkeypatch,
    )
    clock = iter([0.0, 1.0, 2.5])
    monkeypatch.setattr(handlers, "monotonic", lambda: next(clock))
    answer = call(db, "list")
    assert answer["statusCode"] == 503
    assert db.reads == ["query", "query"]


def test_unexpected_database_order_is_a_failure(call, monkeypatch):
    """Um banco com outra ordenação faria o cursor pular remessas em silêncio."""

    class Unordered(CollectionTable):
        def query(self, **request):
            answer = super().query(**request)
            return {"Items": answer["Items"][::-1]}

    db = Unordered()
    deliver(
        db,
        [{"event": "example.json", "with": {"shipment_id": item}} for item in "ab"],
        monkeypatch,
    )
    assert call(db, "list")["statusCode"] == 503


@pytest.mark.parametrize(
    "route", [None, "$default", "GET /shipments/{shipment_id}/other", "POST /shipments"]
)
def test_unknown_operation_is_refused(route, monkeypatch):
    monkeypatch.setattr(handlers, "query_database", pytest.fail)
    request = {"routeKey": route, "pathParameters": {"shipment_id": "shipment-001"}}
    assert handlers.query(request, None) == {"statusCode": 403}


def test_lab_declares_exactly_four_routes():
    lab = ROOT / "terraform/environments/lab"
    text = "".join(path.read_text() for path in sorted(lab.glob("*.tf")))
    keys = re.findall(r'"((?:[A-Z]+ /|\$default)[^"]*)"', text)
    assert sorted(keys) == [
        "GET /shipments",
        "GET /shipments/{shipment_id}",
        "GET /shipments/{shipment_id}/events",
        "POST /shipment-events",
    ]
    assert text.count('resource "aws_apigatewayv2_route"') == 2
    assert "+}" not in text
