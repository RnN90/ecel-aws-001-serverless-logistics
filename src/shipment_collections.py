"""Histórico e listagem de remessas v1, independentes do SDK (contracts/collections-v1)."""

import base64
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import parse_qsl

from contract import IDENTIFIER, STATUSES, UTC_SECONDS, ShipmentEvent
from query import Read, Reply, reply, view

DEFAULT_LIMIT, MAX_LIMIT = 20, 100
MAX_QUERY, MAX_TOKEN = 512, 128
LIMIT = re.compile(r"[1-9][0-9]{0,2}")
CURSOR = "list:1:"
# Até `count` projeções com shipment_id maior que `after`, em ordem ASCII crescente.
ReadPage = Callable[[str | None, int], Sequence[Mapping[str, Any]]]


class Invalid(ValueError):
    """Entrada recusada antes do banco; o texto é o código de erro do contrato."""


def entry(event: ShipmentEvent) -> dict[str, Any]:
    """Item do histórico, gravado na projeção junto com o avanço do estado."""
    return {
        "event_id": event.event_id,
        "sequence": event.sequence,
        "status": event.status,
        "occurred_at": event.occurred_at,
    }


def parameters(raw: str, allowed: frozenset[str]) -> dict[str, str]:
    """Query string bruta: os gateways unem ou descartam parâmetros repetidos de formas diferentes."""
    if len(raw) > MAX_QUERY:
        raise Invalid("invalid_parameter")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, errors="strict")
    except ValueError:
        raise Invalid("invalid_parameter") from None
    values = dict(pairs)
    if len(values) != len(pairs) or not values.keys() <= allowed:
        raise Invalid("invalid_parameter")
    return values


def encode_token(shipment_id: str) -> str:
    return (
        base64.urlsafe_b64encode((CURSOR + shipment_id).encode()).decode().rstrip("=")
    )


def decode_token(token: str) -> str:
    """Só a codificação exata emitida por encode_token é aceita."""
    try:
        if len(token) > MAX_TOKEN:
            raise ValueError("size")
        padded = token + "=" * (-len(token) % 4)
        text = base64.b64decode(padded, altchars=b"-_", validate=True).decode("ascii")
        shipment_id = text.removeprefix(CURSOR)
        if not IDENTIFIER.fullmatch(shipment_id) or encode_token(shipment_id) != token:
            raise ValueError("cursor")
    except ValueError:
        raise Invalid("invalid_token") from None
    return shipment_id


def history(shipment_id: str, projection: Mapping[str, Any]) -> dict[str, Any]:
    """Um evento por sequência aplicada. Qualquer divergência da projeção é falha, não resposta."""
    current, events = view(shipment_id, projection), projection.get("events")
    if not isinstance(events, list) or len(events) != current["sequence"]:
        raise ValueError("history")
    for number, event in enumerate(events, 1):
        if (
            type(event["sequence"]) is not int
            or event["sequence"] != number
            or event["status"] != STATUSES[number - 1]
            or not IDENTIFIER.fullmatch(event["event_id"])
            or not UTC_SECONDS.fullmatch(event["occurred_at"])
        ):
            raise ValueError("history")
    return {
        "schema_version": 1,
        "shipment_id": shipment_id,
        "events": [
            {
                key: event[key]
                for key in ("event_id", "sequence", "status", "occurred_at")
            }
            for event in events
        ],
    }


def page(
    rows: Sequence[Mapping[str, Any]], after: str | None, limit: int
) -> dict[str, Any]:
    """Confere a ordem devolvida pelo banco: outra ordenação faria o cursor pular remessas em silêncio."""
    if len(rows) > limit + 1:
        raise ValueError("page")
    shipments, previous = [], after or ""
    for row in rows:
        shipment_id = row["shipment_id"]
        if not IDENTIFIER.fullmatch(shipment_id) or shipment_id <= previous:
            raise ValueError("order")
        current = view(shipment_id, row)
        shipments.append(
            {key: current[key] for key in ("shipment_id", "status", "sequence")}
        )
        previous = shipment_id
    more = len(shipments) > limit
    shipments = shipments[:limit]
    return {
        "schema_version": 1,
        "shipments": shipments,
        "next_token": encode_token(shipments[-1]["shipment_id"]) if more else None,
    }


def respond_history(shipment_id: Any, raw_query: str, read: Read) -> Reply:
    if not isinstance(shipment_id, str) or not IDENTIFIER.fullmatch(shipment_id):
        return reply(400, {"error": "invalid_shipment_id"}, outcome="history_invalid")
    try:
        parameters(raw_query, frozenset())
    except Invalid as error:
        return reply(400, {"error": str(error)}, outcome="history_invalid")
    try:
        projection = read(shipment_id)
        if projection is None:
            return reply(
                404,
                {"error": "shipment_not_found"},
                outcome="history_not_found",
                shipment_id=shipment_id,
            )
        body = history(shipment_id, projection)
    except Exception as error:  # noqa: BLE001 -- toda falha de leitura vira 503, sem detalhes ao cliente.
        return reply(
            503,
            {"error": "unavailable"},
            outcome="history_unavailable",
            shipment_id=shipment_id,
            error=type(error).__name__,
        )
    return reply(200, body, outcome="history_found", shipment_id=shipment_id)


def respond_list(raw_query: str, read: ReadPage) -> Reply:
    try:
        values = parameters(raw_query, frozenset({"limit", "next_token"}))
        size = values.get("limit", str(DEFAULT_LIMIT))
        if not LIMIT.fullmatch(size) or int(size) > MAX_LIMIT:
            raise Invalid("invalid_limit")
        limit = int(size)
        after = decode_token(values["next_token"]) if "next_token" in values else None
    except Invalid as error:
        return reply(400, {"error": str(error)}, outcome="list_invalid")
    try:
        # Um item além do limite revela se existe outra página.
        body = page(read(after, limit + 1), after, limit)
    except Exception as error:  # noqa: BLE001 -- toda falha de leitura vira 503, sem detalhes ao cliente.
        return reply(
            503,
            {"error": "unavailable"},
            outcome="list_unavailable",
            error=type(error).__name__,
        )
    return reply(200, body, outcome="list_found", count=str(len(body["shipments"])))
