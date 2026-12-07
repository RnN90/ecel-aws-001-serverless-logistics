"""Contrato de consulta de remessas v1, independente do SDK (contracts/query-v1)."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from contract import IDENTIFIER, STATUSES

PROJECTION = "projection"
HEADERS = {"Content-Type": "application/json", "Cache-Control": "no-store"}
Read = Callable[[str], Mapping[str, Any] | None]


@dataclass(frozen=True)
class Reply:
    status: int
    body: str
    log: str


def reply(status: int, body: dict[str, Any], **fields: str) -> Reply:
    return Reply(
        status,
        json.dumps(body, separators=(",", ":")),
        json.dumps(fields, separators=(",", ":")),
    )


def view(shipment_id: str, projection: Mapping[str, Any]) -> dict[str, Any]:
    """Somente os campos do contrato. Projeção fora das transições v1 é falha, não resposta."""
    sequence, status = projection.get("sequence"), projection.get("status")
    if (
        type(sequence) is not int
        or sequence not in range(1, 4)
        or status != STATUSES[sequence - 1]
    ):
        raise ValueError("projection")
    return {
        "schema_version": 1,
        "shipment_id": shipment_id,
        "status": status,
        "sequence": sequence,
    }


def respond(shipment_id: Any, read: Read) -> Reply:
    if not isinstance(shipment_id, str) or not IDENTIFIER.fullmatch(shipment_id):
        return reply(400, {"error": "invalid_shipment_id"}, outcome="query_invalid")
    try:
        projection = read(shipment_id)
        if projection is None:
            return reply(
                404,
                {"error": "shipment_not_found"},
                outcome="query_not_found",
                shipment_id=shipment_id,
            )
        body = view(shipment_id, projection)
    except Exception as error:  # noqa: BLE001 -- toda falha de leitura vira 503, sem detalhes ao cliente.
        return reply(
            503,
            {"error": "unavailable"},
            outcome="query_unavailable",
            shipment_id=shipment_id,
            error=type(error).__name__,
        )
    return reply(200, body, outcome="query_found", shipment_id=shipment_id)
