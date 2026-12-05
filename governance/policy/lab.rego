package main

import rego.v1

required := {
    "program": "ECEL",
    "lab_id": "aws-001",
    "environment": "lab",
    "data_classification": "synthetic",
    "region": "us-east-1",
    "budget_usd": 1,
}

deny contains sprintf("Valor divergente para %s", [key]) if {
    some key, expected in required
    object.get(input, key, null) != expected
}

deny contains "Cost center obrigatório" if {
    not is_string(input.cost_center)
}

deny contains "Cost center vazio" if {
    trim_space(input.cost_center) == ""
}
