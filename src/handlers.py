"""Adaptadores HTTP API, EventBridge, SQS e DynamoDB."""

import base64
import json
import os
from functools import lru_cache
from typing import Any

from contract import STATUSES, ShipmentEvent, unique_fields
from query import HEADERS, PROJECTION, respond


@lru_cache
def client(service: str) -> Any:
    import boto3  # SDK fornecido pelo runtime AWS Lambda.

    return boto3.client(service)


@lru_cache
def event_publisher() -> Any:
    """Duas tentativas de até 3 s, mais o backoff, cabem no timeout de 15 s e deixam margem para o 503."""
    import boto3
    from botocore.config import Config

    return boto3.client(
        "events",
        config=Config(
            connect_timeout=1,
            read_timeout=2,
            retries={"mode": "standard", "total_max_attempts": 2},
        ),
    )


def log(outcome: str, event: ShipmentEvent | None = None) -> None:
    fields = {"outcome": outcome}
    if event:
        fields.update(
            event_id=event.event_id,
            shipment_id=event.shipment_id,
            correlation_id=event.correlation_id,
        )
    print(json.dumps(fields, separators=(",", ":")))


def ingest(request: dict[str, Any], context: Any) -> dict[str, Any]:
    try:
        body = request["body"]
        if not isinstance(body, str) or len(body) > 5464:
            raise ValueError("size")
        raw = (
            base64.b64decode(body, validate=True)
            if request.get("isBase64Encoded")
            else body.encode()
        )
        if len(raw) > 4096:
            raise ValueError("size")
        event = ShipmentEvent.validate(
            json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
        )
    except (KeyError, ValueError, RecursionError):
        log("invalid")
        return {"statusCode": 400}
    try:
        result = event_publisher().put_events(
            Entries=[
                {
                    "Source": "ecel.logistics",
                    "DetailType": event.event_type,
                    "Detail": event.canonical(),
                    "EventBusName": os.environ["EVENT_BUS"],
                }
            ]
        )
        entries = result.get("Entries", [])
        if (
            result.get("FailedEntryCount") != 0
            or len(entries) != 1
            or not entries[0].get("EventId")
        ):
            raise RuntimeError("unconfirmed")
    except Exception:  # noqa: BLE001 -- falha ambígua no SDK exige repetição do mesmo ID.
        log("publish_unconfirmed", event)
        return {"statusCode": 503}
    log("accepted", event)
    return {"statusCode": 202}


class ReceiptConflict(ValueError):
    """O mesmo ID já identifica outro conteúdo na remessa."""


def persist(db: Any, table: str, event: ShipmentEvent) -> str:
    pk = {"S": event.shipment_id}
    receipt = {"pk": pk, "sk": {"S": "event#" + event.event_id}}
    digest = {"S": event.digest()}
    values = {":seq": {"N": str(event.sequence)}, ":status": {"S": event.status}}
    condition = "attribute_not_exists(pk)"
    if event.sequence > 1:
        condition = "#seq = :previous AND #status = :prior_status"
        values[":previous"] = {"N": str(event.sequence - 1)}
        values[":prior_status"] = {"S": STATUSES[event.sequence - 2]}
    try:
        db.transact_write_items(
            TransactItems=[
                {
                    "Put": {
                        "TableName": table,
                        "Item": receipt | {"digest": digest},
                        "ConditionExpression": "attribute_not_exists(pk)",
                    }
                },
                {
                    "Update": {
                        "TableName": table,
                        "Key": {"pk": pk, "sk": {"S": "projection"}},
                        "UpdateExpression": "SET #seq = :seq, #status = :status",
                        "ConditionExpression": condition,
                        "ExpressionAttributeNames": {
                            "#seq": "sequence",
                            "#status": "status",
                        },
                        "ExpressionAttributeValues": values,
                    }
                },
            ]
        )
    except db.exceptions.TransactionCanceledException:
        record = db.get_item(TableName=table, Key=receipt, ConsistentRead=True).get(
            "Item", {}
        )
        if record.get("digest") == digest:
            return "duplicate"
        if record:
            raise ReceiptConflict("event_id_reused") from None
        raise
    return "applied"


def consume(batch: dict[str, Any], context: Any) -> dict[str, Any]:
    failures = []
    for record in batch["Records"]:
        event = None
        try:
            envelope = json.loads(record["body"], object_pairs_hook=unique_fields)
            event = ShipmentEvent.validate(envelope["detail"])
            if (
                envelope["source"] != "ecel.logistics"
                or envelope["detail-type"] != event.event_type
            ):
                raise ValueError("envelope")
            log(persist(client("dynamodb"), os.environ["TABLE_NAME"], event), event)
        except ReceiptConflict:
            log("event_id_conflict", event)
            failures.append({"itemIdentifier": record["messageId"]})
        except Exception:  # noqa: BLE001 -- isolar toda falha de um item do batch.
            log("record_failed", event)
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


@lru_cache
def query_database() -> Any:
    """Duas tentativas de até 2 s, mais o backoff, cabem no timeout de 10 s e deixam margem para o 503."""
    import boto3
    from botocore.config import Config

    return boto3.client(
        "dynamodb",
        config=Config(
            connect_timeout=1,
            read_timeout=1,
            retries={"mode": "standard", "total_max_attempts": 2},
        ),
    )


def read_projection(shipment_id: str) -> dict[str, Any] | None:
    item = (
        query_database()
        .get_item(
            TableName=os.environ["TABLE_NAME"],
            Key={"pk": {"S": shipment_id}, "sk": {"S": PROJECTION}},
            ConsistentRead=True,
            ProjectionExpression="#seq, #status",
            ExpressionAttributeNames={"#seq": "sequence", "#status": "status"},
        )
        .get("Item")
    )
    if item is None:
        return None
    return {"sequence": int(item["sequence"]["N"]), "status": item["status"]["S"]}


def query(request: dict[str, Any], context: Any) -> dict[str, Any]:
    answer = respond(
        (request.get("pathParameters") or {}).get("shipment_id"), read_projection
    )
    print(answer.log)
    return {"statusCode": answer.status, "headers": HEADERS, "body": answer.body}
