"""Roteia gates do Golden Path para o root e o módulo reais, somente offline."""

import argparse
import json
import os
import sys
import tomllib
from pathlib import Path

from portable_quality import PortableToolchain
from quality_gates import run
from remote_scanner_guard import check as remote_check
from rs001_guard import check

ROOT = Path(__file__).resolve().parents[1]
IAC = ROOT / "terraform/environments/lab"
MODULE = ROOT / "terraform/modules/work-queue"


class LabToolchain(PortableToolchain):  # type: ignore[misc]
    """No runner, a decisão de executar TFLint/Trivy é da DECISION-06 deste LAB, não do RB-002 do template.

    O hook é chamado pelo quality_gates.run depois da verificação do binário e antes de qualquer execução;
    uma recusa vira BLOCKED. Localmente, o comportamento herdado (RS-001) é preservado.
    """

    def require_local_risk_acceptance(self, *, trusted_inputs: bool = False) -> object:
        if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
            result = remote_check(
                self.receipt["tools"], self.environment(), dict(os.environ)
            )
            for warning in result["warnings"]:
                print("::warning title=DECISION-06::" + warning, file=sys.stderr)
            return result
        return super().require_local_risk_acceptance(trusted_inputs=trusted_inputs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--acceptance", type=Path)
    args = parser.parse_args()
    remote = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
    if not remote and args.acceptance is None:
        parser.error("Execução local exige o registro RS-001 (--acceptance).")
    args.evidence.mkdir(mode=0o700, parents=True, exist_ok=False)
    portable = LabToolchain(args.toolchain, ROOT / "local/cache")
    portable.verify()
    statuses = []
    for gate, project in [
        ("secrets", ROOT),
        ("policy", IAC),
        ("documentation", IAC),
        ("documentation", MODULE),
        ("terraform-lint", IAC),
        ("terraform-lint", MODULE),
        ("terraform-security", IAC),
        ("terraform-security", MODULE),
    ]:
        target = args.evidence / project.name / gate
        if gate in {"terraform-security", "terraform-lint"} and not remote:
            assert args.acceptance is not None
            try:
                check(
                    json.loads(args.acceptance.read_text()),
                    portable.receipt["tools"],
                    portable.environment(),
                    trusted_inputs=True,
                )
            except (OSError, ValueError, KeyError) as exc:
                statuses.append(
                    {
                        "gate": gate,
                        "target": project.name,
                        "status": "BLOCKED",
                        "reason": str(exc),
                    }
                )
                continue
        run(
            project,
            target,
            selected=gate,
            portable=portable,
            trusted_local_inputs=True,
            policy_input=ROOT / "governance/metadata.json",
            policy_directory=ROOT / "governance/policy",
        )
        for result in json.loads((target / "results.json").read_text()):
            statuses.append(result | {"target": project.name})
    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    dependencies = [item for item in packages if item["source"] != {"virtual": "."}]
    statuses.append(
        {
            "gate": "python-vulnerabilities",
            "target": "uv.lock",
            "status": "BLOCKED" if dependencies else "NOT EXECUTED",
            "reason": (
                "Dependências externas exigem auditoria com advisories verificados."
                if dependencies
                else "Nenhuma distribuição externa travada. O SDK do runtime Lambda depende de inventário da versão gerenciada."
            ),
        }
    )
    summary = json.dumps(statuses, indent=2)
    (args.evidence / "summary.json").write_text(summary + "\n")
    print(summary)
    if any(row["status"] == "FAIL" for row in statuses):
        return 1
    return 3 if any(row["status"] == "BLOCKED" for row in statuses) else 0


if __name__ == "__main__":
    raise SystemExit(main())
