import base64
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_contract import EXAMPLE

import handlers
from contract import ShipmentEvent


class Canceled(Exception):
    pass


class MemoryTable:
    """Modelo isolado das condições enviadas para a transação do DynamoDB."""

    exceptions = SimpleNamespace(TransactionCanceledException=Canceled)

    def __init__(self):
        self.receipts = {}
        self.projections = {}
        self.histories = {}
        self.index = set()

    def transact_write_items(self, *, TransactItems):
        put, update = TransactItems[0]["Put"], TransactItems[1]["Update"]
        item = put["Item"]
        shipment = item["pk"]["S"]
        key = shipment, item["sk"]["S"]
        assert put["ConditionExpression"] == "attribute_not_exists(pk)"
        assert update["Key"] == {"pk": item["pk"], "sk": {"S": "projection"}}
        assert update["ExpressionAttributeNames"] == {
            "#seq": "sequence",
            "#status": "status",
            "#events": "events",
        }
        values = update["ExpressionAttributeValues"]
        current = self.projections.get(shipment)
        if update["ConditionExpression"] == "attribute_not_exists(pk)":
            allowed = current is None
            assert update["UpdateExpression"] == (
                "SET #seq = :seq, #status = :status, #events = :event, list_pk = :list"
            )
            assert values[":list"] == {"S": "shipments"}
        else:
            assert update["UpdateExpression"] == (
                "SET #seq = :seq, #status = :status, "
                "#events = list_append(#events, :event)"
            )
            assert ":list" not in values
            assert (
                update["ConditionExpression"]
                == "#seq = :previous AND #status = :prior_status"
            )
            allowed = current == (
                int(values[":previous"]["N"]),
                values[":prior_status"]["S"],
            )
        if key in self.receipts or not allowed:
            raise Canceled
        assert item.keys() == {"pk", "sk", "digest"}  # Recibos fora do índice.
        self.receipts[key] = item
        self.index.add(shipment)
        self.histories.setdefault(shipment, []).extend(values[":event"]["L"])
        self.projections[shipment] = int(values[":seq"]["N"]), values[":status"]["S"]

    def get_item(self, *, TableName, Key, ConsistentRead):
        assert ConsistentRead
        return {"Item": self.receipts.get((Key["pk"]["S"], Key["sk"]["S"]), {})}


def record(mid, event):
    return {
        "messageId": mid,
        "body": json.dumps(
            {
                "source": "ecel.logistics",
                "detail-type": "shipment.status.updated",
                "detail": event,
            }
        ),
    }


def test_retry_order_and_atomicity(monkeypatch, capsys):
    db = MemoryTable()
    monkeypatch.setattr(handlers, "client", lambda _: db)
    monkeypatch.setenv("TABLE_NAME", "example")
    first = record("a", EXAMPLE)
    second = record(
        "b",
        EXAMPLE
        | {
            "sequence": 2,
            "status": "IN_TRANSIT",
            "event_id": "evt-2",
            "occurred_at": "2025-01-01T00:00:00Z",
        },
    )
    bad = {"messageId": "bad", "body": "malformed"}
    result = handlers.consume({"Records": [second, bad, first, first]}, None)
    assert result["batchItemFailures"] == [
        {"itemIdentifier": "b"},
        {"itemIdentifier": "bad"},
    ]
    assert len(db.receipts) == 1
    third = record(
        "c", EXAMPLE | {"sequence": 3, "status": "DELIVERED", "event_id": "evt-3"}
    )
    assert handlers.consume({"Records": [second, third, first]}, None) == {
        "batchItemFailures": []
    }
    assert db.projections == {"shipment-001": (3, "DELIVERED")}
    stale = record("stale", EXAMPLE | {"event_id": "new-id"})
    collision = record("conflict", EXAMPLE | {"correlation_id": "changed"})
    assert handlers.consume({"Records": [stale, collision]}, None)[
        "batchItemFailures"
    ] == [{"itemIdentifier": "stale"}, {"itemIdentifier": "conflict"}]
    assert len(db.receipts) == 3
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert any(
        line.get("correlation_id") == "exercise-001" and line["outcome"] == "duplicate"
        for line in logs
    )
    assert all("body" not in line for line in logs)


@pytest.mark.parametrize(
    "payload",
    [
        "{}",
        "x" * 4097,
        '{"a":1,"a":2}',
        "{" * 2000,
        json.dumps(EXAMPLE).replace('"sequence": 1', '"sequence": 1,"sequence": 1'),
    ],
)
def test_ingest_rejects_before_sdk(payload, monkeypatch):
    sdk = Mock()
    monkeypatch.setattr(handlers, "event_publisher", sdk)
    assert handlers.ingest({"body": payload}, None)["statusCode"] == 400
    sdk.assert_not_called()


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        ({"FailedEntryCount": 0, "Entries": [{"EventId": "accepted"}]}, 202),
        ({"FailedEntryCount": 1, "Entries": [{"ErrorCode": "failure"}]}, 503),
        ({"FailedEntryCount": 0, "Entries": []}, 503),
        (TimeoutError(), 503),
    ],
)
def test_publish_confirmation(reply, status, monkeypatch):
    bus = Mock()
    if isinstance(reply, Exception):
        bus.put_events.side_effect = reply
    else:
        bus.put_events.return_value = reply
    monkeypatch.setenv("EVENT_BUS", "lab-bus")
    monkeypatch.setattr(handlers, "event_publisher", lambda: bus)
    request = {
        "isBase64Encoded": True,
        "body": base64.b64encode(json.dumps(EXAMPLE).encode()).decode(),
    }
    assert handlers.ingest(request, None)["statusCode"] == status
    (entry,) = bus.put_events.call_args.kwargs["Entries"]
    assert entry == {
        "Source": "ecel.logistics",
        "DetailType": EXAMPLE["event_type"],
        "Detail": ShipmentEvent.validate(EXAMPLE).canonical(),
        "EventBusName": "lab-bus",
    }


def test_uncertain_commit_retries_to_one_projection(monkeypatch):
    class TimeoutAfterCommit(MemoryTable):
        def transact_write_items(self, **request):
            super().transact_write_items(**request)
            raise TimeoutError

    db = TimeoutAfterCommit()
    monkeypatch.setattr(handlers, "client", lambda _: db)
    monkeypatch.setenv("TABLE_NAME", "example")
    batch = {"Records": [record("retry", EXAMPLE)]}
    assert handlers.consume(batch, None)["batchItemFailures"] == [
        {"itemIdentifier": "retry"}
    ]
    assert handlers.consume(batch, None)["batchItemFailures"] == []
    assert len(db.receipts) == 1
    assert db.projections == {"shipment-001": (1, "CREATED")}


@pytest.mark.parametrize("body", ["**", "é", "////"])
def test_bad_base64_or_utf8_is_rejected(body):
    assert (
        handlers.ingest({"body": body, "isBase64Encoded": True}, None)["statusCode"]
        == 400
    )


def test_wrong_source_does_not_write(monkeypatch):
    sdk = Mock()
    monkeypatch.setattr(handlers, "client", sdk)
    packet = record("wrong", EXAMPLE)
    body = json.loads(packet["body"])
    body["source"] = "other"
    packet["body"] = json.dumps(body)
    assert handlers.consume({"Records": [packet]}, None)["batchItemFailures"] == [
        {"itemIdentifier": "wrong"}
    ]
    sdk.assert_not_called()


def test_event_id_is_scoped_to_the_shipment(monkeypatch):
    db = MemoryTable()
    monkeypatch.setattr(handlers, "client", lambda _: db)
    monkeypatch.setenv("TABLE_NAME", "example")
    other = EXAMPLE | {"shipment_id": "shipment-002"}
    assert handlers.consume(
        {"Records": [record("a", EXAMPLE), record("b", other)]}, None
    ) == {"batchItemFailures": []}
    assert len(db.projections) == len(db.receipts) == 2


def test_fixture_replay(monkeypatch):
    db = MemoryTable()
    monkeypatch.setattr(handlers, "client", lambda _: db)
    monkeypatch.setenv("TABLE_NAME", "exercise-table")
    fixtures = Path(__file__).parents[1] / "contracts/v1"
    pending = [
        record(name, json.loads((fixtures / name).read_text()))
        for name in ("delivered.json", "in-transit.json", "example.json")
    ]
    for expected in (2, 1, 0):
        result = handlers.consume({"Records": pending}, None)
        retry = {item["itemIdentifier"] for item in result["batchItemFailures"]}
        assert len(retry) == expected
        pending = [item for item in pending if item["messageId"] in retry]
    assert db.projections == {"shipment-001": (3, "DELIVERED")}
    assert len(db.receipts) == 3
