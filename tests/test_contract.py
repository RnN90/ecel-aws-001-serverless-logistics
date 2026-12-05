import json
from pathlib import Path

import pytest

from contract import ShipmentEvent

EXAMPLE = json.loads(
    (Path(__file__).parents[1] / "contracts/v1/example.json").read_text()
)


@pytest.mark.parametrize(
    "change",
    [
        {"sequence": True},
        {"sequence": 4},
        {"status": "DELIVERED"},
        {"event_id": " has spaces"},
        {"correlation_id": ""},
        {"schema_version": True},
        {"schema_version": 2},
        {"occurred_at": "2026-02-30T10:00:00Z"},
        {"event_type": "other"},
        {"unexpected": 0},
        {"shipment_id": "a" * 65},
    ],
)
def test_invalid(change):
    with pytest.raises(ValueError):
        ShipmentEvent.validate(EXAMPLE | change)


def test_example_and_key_order():
    event = ShipmentEvent.validate(EXAMPLE)
    assert (
        event.digest()
        == ShipmentEvent.validate(dict(reversed(EXAMPLE.items()))).digest()
    )
    with pytest.raises(ValueError):
        ShipmentEvent.validate({"status": "CREATED"})
