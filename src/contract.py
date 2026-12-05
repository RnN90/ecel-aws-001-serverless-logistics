"""Contrato de eventos logísticos v1."""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

STATUSES = ("CREATED", "IN_TRANSIT", "DELIVERED")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
UTC_SECONDS = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate_key")
    return result


@dataclass(frozen=True)
class ShipmentEvent:
    schema_version: int
    event_type: str
    event_id: str
    shipment_id: str
    sequence: int
    status: str
    occurred_at: str
    correlation_id: str

    @classmethod
    def validate(cls, value: Any) -> "ShipmentEvent":
        if (
            not isinstance(value, dict)
            or value.keys() != cls.__dataclass_fields__.keys()
        ):
            raise ValueError("fields")
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise ValueError("version")
        if value["event_type"] != "shipment.status.updated":
            raise ValueError("type")
        for name in ("event_id", "shipment_id", "correlation_id"):
            if not isinstance(value[name], str) or not IDENTIFIER.fullmatch(
                value[name]
            ):
                raise ValueError("identifier")
        seq = value["sequence"]
        if (
            type(seq) is not int
            or seq not in range(1, 4)
            or value["status"] != STATUSES[seq - 1]
        ):
            raise ValueError("transition")
        stamp = value["occurred_at"]
        if not isinstance(stamp, str) or not UTC_SECONDS.fullmatch(stamp):
            raise ValueError("timestamp")
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        return cls(**value)

    def canonical(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()
